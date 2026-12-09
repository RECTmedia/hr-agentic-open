# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp>=1.26,<2"]
# ///
from argparse import ArgumentParser
from collections import Counter
from datetime import date, timedelta
from hmac import compare_digest
from os import environ
from random import Random
from re import fullmatch
from typing import Annotated, Any, Literal

import uvicorn
from mcp.server.fastmcp import FastMCP
from pydantic import Field
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

Level = Literal["staff", "manager", "c_level"]
Quality = Literal["very_good", "good", "normal", "bad"]

# Each family defines target titles, relevant skills, and a measurable outcome.
FAMILIES = (
    ("Software Engineer", "Engineering Manager", "Chief Technology Officer",
     ("Python", "SQL", "CI/CD", "system design"), "deployment lead time"),
    ("Accountant", "Finance Manager", "Chief Financial Officer",
     ("financial reporting", "budgeting", "cash flow analysis", "internal controls"), "month-end close time"),
    ("HR Specialist", "HR Manager", "Chief Human Resources Officer",
     ("recruitment", "HRIS", "workforce planning", "people analytics"), "time to fill vacancies"),
    ("Sales Representative", "Sales Manager", "Chief Revenue Officer",
     ("CRM", "pipeline forecasting", "negotiation", "account planning"), "sales cycle length"),
    ("Marketing Specialist", "Marketing Manager", "Chief Marketing Officer",
     ("campaign planning", "SEO", "marketing analytics", "attribution"), "customer acquisition cost"),
    ("Operations Analyst", "Operations Manager", "Chief Operating Officer",
     ("process mapping", "capacity planning", "vendor management", "quality control"), "order fulfillment time"),
    ("Data Analyst", "Analytics Manager", "Chief Data Officer",
     ("SQL", "data visualization", "data modeling", "data governance"), "report preparation time"),
    ("Information Security Analyst", "Security Manager", "Chief Information Security Officer",
     ("incident response", "risk assessment", "access reviews", "security monitoring"), "incident response time"),
    ("Product Analyst", "Product Manager", "Chief Product Officer",
     ("user research", "product analytics", "roadmapping", "experimentation"), "customer onboarding time"),
    ("Compliance Analyst", "Compliance Manager", "Chief Compliance Officer",
     ("policy review", "audit preparation", "risk assessment", "regulatory reporting"), "audit remediation time"),
)
INDONESIAN_TITLES = (
    ("Staf Pengembangan Perangkat Lunak", "Manajer Teknik Perangkat Lunak"),
    ("Staf Akuntansi", "Manajer Keuangan"),
    ("Staf SDM", "Manajer SDM"),
    ("Staf Penjualan", "Manajer Penjualan"),
    ("Staf Pemasaran", "Manajer Pemasaran"),
    ("Analis Operasional", "Manajer Operasional"),
    ("Analis Data", "Manajer Analitik"),
    ("Analis Keamanan Informasi", "Manajer Keamanan Informasi"),
    ("Analis Produk", "Manajer Produk"),
    ("Analis Kepatuhan", "Manajer Kepatuhan"),
)
INDONESIAN_METRICS = (
    "waktu deployment", "durasi tutup buku bulanan", "waktu pengisian lowongan",
    "durasi siklus penjualan", "biaya akuisisi pelanggan", "waktu pemenuhan pesanan",
    "waktu penyusunan laporan", "waktu respons insiden", "waktu onboarding pelanggan",
    "waktu penyelesaian temuan audit",
)
ROLE_DETAILS = (
    ("Teknik Informatika", "Computer Science", "menjaga pipeline rilis dan meninjau kegagalan deployment", "maintained release pipelines and reviewed deployment failures"),
    ("Akuntansi", "Accounting", "menyiapkan rekonsiliasi akun dan menindaklanjuti selisih sebelum tutup buku", "prepared account reconciliations and resolved discrepancies before close"),
    ("Manajemen SDM", "Human Resource Management", "menyelaraskan kebutuhan rekrutmen dengan hiring manager dan memantau pipeline kandidat", "aligned hiring requirements with managers and tracked candidate pipelines"),
    ("Manajemen Bisnis", "Business Management", "memperbarui pipeline penjualan dan menindaklanjuti peluang di CRM", "maintained the sales pipeline and followed up on CRM opportunities"),
    ("Ilmu Komunikasi", "Communications", "meninjau performa kampanye dan menguji variasi materi iklan", "reviewed campaign performance and tested ad creative variants"),
    ("Teknik Industri", "Industrial Engineering", "memantau backlog pesanan dan meninjau penyebab keterlambatan pengiriman", "tracked order backlogs and investigated delivery delays"),
    ("Statistika", "Statistics", "memvalidasi hasil query dan menyiapkan dashboard untuk tim bisnis", "validated query results and built dashboards for business teams"),
    ("Sistem Informasi", "Information Systems", "menelaah alert keamanan dan mendokumentasikan eskalasi insiden", "triaged security alerts and documented incident escalations"),
    ("Sistem Informasi", "Information Systems", "menganalisis funnel pengguna dan merangkum hasil riset untuk tim produk", "analyzed user funnels and summarized research findings for the product team"),
    ("Ilmu Hukum", "Law", "memeriksa bukti pengendalian dan memantau penyelesaian temuan audit", "reviewed control evidence and tracked audit findings through remediation"),
)
FIRST_NAMES = "Aditya Alya Arif Ayu Bagas Bayu Citra Desi Dimas Dwi Fajar Farah Galih Hana Indah Intan Nanda Putri Raka Sari".split()
MIDDLE_NAMES = "Adi Andika Anindya Aulia Cahya Dian Eka Lestari Nur Rizki".split()
LAST_NAMES = "Ananda Kurnia Pratama Ramadhan Utami".split()
LOCATIONS = ("Jakarta Selatan", "Bandung", "Surabaya", "Tangerang", "Bekasi", "Yogyakarta", "Semarang")
EMPLOYERS = ("PT Nusa Arunika Karya", "PT Lentera Awan Cipta", "PT Reka Pijar Sentosa", "PT Sagara Aksara Madani")
LEVELS = ("staff", "manager", "c_level")
QUALITIES = ("very_good", "good", "normal", "bad")
# Columns follow the order of QUALITIES.
COUNTS = ((175, 175, 175, 175), (62, 62, 63, 63), (13, 13, 12, 12))


def _parse_dummy_email(raw: str | None) -> tuple[str, str] | None:
    """Split MCP_CV_EMAIL into (local, domain), or None when empty."""
    value = (raw or "").strip()
    if not value:
        return None
    local, sep, domain = value.partition("@")
    if not sep or not local or not domain or "@" in domain or any(c.isspace() for c in value) or "." not in domain:
        raise ValueError(f"MCP_CV_EMAIL must be a valid email address, got {value!r}")
    return local, domain


def _alias_email(base: tuple[str, str], tag: str) -> str:
    local, domain = base
    sep = "-" if "+" in local else "+"
    return f"{local}{sep}{tag}@{domain}"


def make_cvs(dummy_email: str | None = None) -> list[dict]:
    base = _parse_dummy_email(environ.get("MCP_CV_EMAIL") if dummy_email is None else dummy_email)
    rng = Random(42)
    cvs = []
    for level_index, (level, counts) in enumerate(zip(LEVELS, COUNTS)):
        for quality_index, (quality, count) in enumerate(zip(QUALITIES, counts)):
            for index in range(count):
                family_index = (index + quality_index * 3) % len(FAMILIES)
                family = FAMILIES[family_index]
                position, skills, metric = family[level_index], family[3], family[4]
                skill_count = 4 - quality_index
                years = max(0, (3, 8, 15)[level_index] - quality_index * 3 + rng.randrange(3))
                scope = ("a project", "a cross-functional team", "an organization-wide initiative")[level_index]
                if quality == "very_good":
                    improvement = rng.randint(18, 35)
                    evidence = f"Led {scope} and reduced {metric} by {improvement}%."
                elif quality == "good":
                    evidence = f"Coordinated {scope} to improve {metric}."
                elif quality == "normal":
                    evidence = f"Supported routine work using {skills[0]}."
                else:
                    evidence = f"Completed introductory training in {skills[0]}."
                language = ("id", "en")[(index // len(FAMILIES) + index + quality_index) % 2]
                display_position = position
                if language == "id":
                    if level != "c_level":
                        display_position = INDONESIAN_TITLES[family_index][level_index]
                    metric = INDONESIAN_METRICS[family_index]
                    scope = ("proyek", "tim lintas fungsi", "inisiatif lintas divisi")[level_index]
                    if quality == "very_good":
                        evidence = f"Memimpin {scope} dan menurunkan {metric} sebesar {improvement}%."
                    elif quality == "good":
                        evidence = f"Mengoordinasikan {scope} untuk memperbaiki {metric}."
                    elif quality == "normal":
                        evidence = f"Membantu pekerjaan rutin menggunakan {skills[0]}."
                    else:
                        evidence = f"Menyelesaikan pelatihan dasar tentang {skills[0]}."
                number = len(cvs)
                middle, last = divmod(number % 50, 5)
                name = f"{FIRST_NAMES[number // 50]} {MIDDLE_NAMES[middle]} {LAST_NAMES[last]}"
                email = _alias_email(base, f"cv-{number + 1:04d}") if base else f"candidate{number + 1:04d}@example.invalid"
                location = LOCATIONS[(number + index) % len(LOCATIONS)]
                cv_skills = list(skills[:skill_count])
                study_id, study_en, duty_id, duty_en = ROLE_DETAILS[family_index]
                is_id = language == "id"
                duty = duty_id if is_id else duty_en
                relevant_role = level_index if quality_index < 2 else max(0, level_index - 1)
                staff_title = INDONESIAN_TITLES[family_index][0] if is_id else family[0]
                latest_title = family[relevant_role]
                if is_id and relevant_role < 2:
                    latest_title = INDONESIAN_TITLES[family_index][relevant_role]
                start_year = 2025 - years
                progression = years >= 4 and quality != "bad"
                current_start = start_year + years // 2 if progression else start_year
                employer = EMPLOYERS[index % len(EMPLOYERS)]
                achievements = [evidence]
                if quality_index < 2:
                    responsibility = duty[0].upper() + duty[1:] + "."
                    if progression and relevant_role >= 1:
                        responsibility = (
                            f"Menetapkan prioritas tim dan meninjau hasil pekerjaan terkait {cv_skills[0]}."
                            if is_id
                            else f"Set team priorities and reviewed deliverables related to {cv_skills[0]}."
                        )
                    achievements.insert(0, responsibility)
                work_history = []
                if years:
                    work_history.append({
                        "title": latest_title, "company": employer,
                        "start_year": current_start, "end_year": 2025,
                        "highlights": achievements,
                    })
                    if progression:
                        previous_role = staff_title
                        if relevant_role == 2:
                            previous_role = INDONESIAN_TITLES[family_index][1] if is_id else family[1]
                        work_history.append({
                            "title": previous_role, "company": EMPLOYERS[(index + 1) % len(EMPLOYERS)],
                            "start_year": start_year, "end_year": current_start,
                            "highlights": [duty[0].upper() + duty[1:] + "."],
                        })
                focus = ", ".join(cv_skills)
                if is_id:
                    profile = (
                        f"Berpengalaman {years} tahun, terakhir sebagai {latest_title} di {employer}. "
                        f"Fokus pekerjaan mencakup {focus}. {evidence}"
                        if years else f"Memulai karier di bidang {study_id.lower()}. {evidence}"
                    )
                    headings = ("Posisi yang dilamar", "Profil", "Pengalaman Kerja", "Pendidikan", "Keahlian")
                    degree = f"S1 {study_id}"
                    school = "Institut Cakrawala Nusa"
                else:
                    profile = (
                        f"{years} years of experience, most recently as {latest_title} at {employer}. "
                        f"Areas of focus include {focus}. {evidence}"
                        if years else f"Early-career {study_en.lower()} graduate. {evidence}"
                    )
                    headings = ("Target position", "Profile", "Work Experience", "Education", "Skills")
                    degree = f"Bachelor's in {study_en}"
                    school = "Cakrawala Nusa Institute"
                education = {"degree": degree, "institution": school, "graduation_year": start_year}
                target, summary, experience, education_label, skills_label = headings
                history = "\n\n".join(
                    f"{role['title']} | {role['company']} | {role['start_year']}–{role['end_year']}\n"
                    + "\n".join(f"• {item}" for item in role["highlights"])
                    for role in work_history
                )
                sections = [f"{name}\n{location} | {email}\n{target}: {display_position}", f"{summary}\n{profile}"]
                if history:
                    sections.append(f"{experience}\n{history}")
                sections.extend([
                    f"{education_label}\n{degree} | {school} | {start_year}",
                    f"{skills_label}\n{focus}",
                ])
                cvs.append({
                    "id": f"CV-{number + 1:04d}",
                    "name": name,
                    "email": email,
                    "location": location,
                    "position": position,
                    "display_position": display_position,
                    "language": language,
                    "level": level,
                    "expected_quality": quality,
                    "years_relevant_experience": years,
                    "skills": cv_skills,
                    "experience_summary": profile,
                    "work_history": work_history,
                    "education": education,
                    "cv_text": "\n\n".join(sections),
                })
    rng.shuffle(cvs)
    return cvs


# Department, relevant education, and role-specific skills.
SAMPLE_ROLES = (
    ("Sales & Business Development", "Manajemen Bisnis", (
        ("Sales Staff", "prospecting, CRM, negosiasi"),
        ("Sales Admin", "sales order, Excel, rekonsiliasi penjualan"),
        ("Sales Executive", "B2B sales, CRM, negosiasi kontrak"),
        ("Account Manager", "account planning, retensi pelanggan, negosiasi"),
        ("Business Development Manager", "market sizing, kemitraan strategis, pipeline forecasting"),
    )),
    ("Marketing", "Ilmu Komunikasi", (
        ("Marketing Staff", "campaign planning, riset pasar, pelaporan kampanye"),
        ("Social Media Staff", "content calendar, copywriting, social analytics"),
        ("Digital Marketing Specialist", "SEO, Google Ads, conversion tracking"),
        ("Brand Manager", "brand positioning, riset konsumen, budgeting"),
        ("Marketing Manager", "marketing strategy, budgeting, marketing analytics"),
    )),
    ("Finance & Accounting", "Akuntansi", (
        ("Finance Staff", "cash flow, rekonsiliasi bank, Excel"),
        ("Accounting Staff", "jurnal umum, rekonsiliasi akun, tutup buku"),
        ("Tax Staff", "Coretax, PPh, PPN"),
        ("Accounts Payable/Receivable Staff", "invoice matching, aging schedule, rekonsiliasi vendor"),
        ("Accountant", "PSAK, financial reporting, rekonsiliasi akun"),
        ("Finance Manager", "budgeting, cash flow analysis, internal controls"),
    )),
    ("Human Resources", "Manajemen SDM", (
        ("HR Staff", "HRIS, administrasi personalia, absensi"),
        ("HR Admin", "arsip personalia, HRIS, administrasi kontrak"),
        ("Recruitment Staff", "sourcing, screening CV, penjadwalan wawancara"),
        ("Payroll Staff", "rekonsiliasi payroll, BPJS, PPh 21"),
        ("Talent Acquisition Specialist", "boolean sourcing, wawancara berbasis kompetensi, ATS"),
        ("HR Manager", "workforce planning, employee relations, HRIS"),
    )),
    ("Operations, Procurement & Administration", "Administrasi Bisnis", (
        ("Operations Staff", "SOP, pelaporan operasional, koordinasi vendor"),
        ("Operations Manager", "capacity planning, pengendalian mutu, KPI operasional"),
        ("Procurement Staff", "purchase order, evaluasi vendor, negosiasi"),
        ("Warehouse Staff", "stock opname, WMS, FIFO"),
        ("Admin Staff", "Excel, pengarsipan, administrasi dokumen"),
        ("General Affairs Staff", "pengelolaan fasilitas, administrasi aset, koordinasi vendor"),
        ("Office Administrator", "korespondensi, pengarsipan, Excel"),
        ("Receptionist", "layanan tamu, penjadwalan, korespondensi"),
    )),
    ("Customer Service", "Ilmu Komunikasi", (
        ("Customer Service Staff", "layanan pelanggan, complaint handling, CRM"),
        ("Customer Support Staff", "ticketing, troubleshooting, penulisan knowledge base"),
        ("Customer Success Manager", "onboarding pelanggan, retensi, customer health scoring"),
    )),
    ("Technology", "Teknik Informatika", (
        ("IT Support Staff", "troubleshooting perangkat, jaringan dasar, helpdesk"),
        ("Helpdesk Staff", "ticketing, remote support, dokumentasi insiden"),
        ("Junior Software Engineer", "Git, SQL, REST API"),
        ("Software Engineer", "Python, SQL, CI/CD"),
        ("Senior Software Engineer", "system design, code review, observability"),
        ("QA Staff", "test case design, bug reporting, API testing"),
        ("DevOps Engineer", "Linux, Docker, CI/CD"),
        ("Business Analyst", "requirements gathering, BPMN, UAT"),
        ("Product Manager", "product discovery, roadmapping, product analytics"),
    )),
    ("Data", "Statistika", (
        ("Data Entry Staff", "Excel, validasi data, pengarsipan"),
        ("Junior Data Analyst", "SQL, Excel, data visualization"),
        ("Data Analyst", "SQL, data visualization, analisis statistik"),
        ("Data Engineer", "Python, ETL, data warehouse"),
        ("Business Intelligence Analyst", "SQL, Power BI, data modeling"),
    )),
    ("Legal & Compliance", "Ilmu Hukum", (
        ("Legal Staff", "administrasi kontrak, riset hukum, dokumentasi"),
        ("Legal Officer", "legal drafting, perizinan usaha, contract review"),
        ("Compliance Staff", "monitoring regulasi, dokumentasi kontrol, audit preparation"),
        ("Compliance Manager", "risk assessment, audit coordination, regulatory reporting"),
    )),
    ("Management", "Manajemen Bisnis", (
        ("Department Head", "manajemen tim, KPI, pengendalian anggaran"),
        ("General Manager", "P&L, business planning, pengelolaan lintas fungsi"),
        ("Chief Financial Officer", "corporate finance, treasury, tata kelola"),
        ("Chief Technology Officer", "technology strategy, arsitektur sistem, tata kelola TI"),
    )),
)


def make_sample_cvs(existing: list[dict], dummy_email: str | None = None) -> list[dict]:
    base = _parse_dummy_email(environ.get("MCP_CV_EMAIL") if dummy_email is None else dummy_email)
    existing_positions = {cv["position"].strip().casefold() for cv in existing}
    roles = [
        (department, major, position, skills.split(", "))
        for department, major, positions in SAMPLE_ROLES
        for position, skills in positions
        if position.casefold() not in existing_positions
    ]
    if not roles:
        return []

    rng = Random(20261205)
    roster = roles + rng.choices(roles, k=1000 - len(roles))
    rng.shuffle(roster)
    cities = ("Jakarta", "Semarang", "Surabaya", "Bandung", "Yogyakarta", "Medan", "Makassar", "Denpasar")
    surnames = ("Ardana", "Kartadipa", "Naratama", "Pranajaya", "Wirananta")
    institutions = ("Institut Cakrawala Nusa", "Universitas Pijar Nusantara", "Politeknik Arunika Madani")
    occupied_ids = {cv["id"] for cv in existing}
    occupied_emails = {cv["email"].casefold() for cv in existing if cv.get("email")}
    occurrences = Counter()
    added = []
    sequence = 1001

    def sample_email(seq: int) -> str:
        return _alias_email(base, f"talent-pool-{seq}") if base else f"dani.desmonda+talent-pool-{seq}@gmail.com"

    for department, major, position, skills in roster:
        while (
            f"CV-{sequence:04d}" in occupied_ids
            or sample_email(sequence).casefold() in occupied_emails
        ):
            sequence += 1
        candidate_id = f"CV-{sequence:04d}"
        email = sample_email(sequence)
        sequence += 1
        number = len(added)
        middle, last = divmod(number % 50, 5)
        name = f"{FIRST_NAMES[number // 50]} {MIDDLE_NAMES[middle]} {surnames[last]}"
        city = rng.choice(cities)
        language = rng.choice(("id", "en"))
        is_id = language == "id"
        occurrences[position] += 1
        experience_band = (occurrences[position] - 1) % 3
        if position.startswith("Chief "):
            level, experience, salary = "c_level", ((12, 15), (16, 20), (21, 28)), (48, 115)
        elif "Manager" in position or position == "Department Head":
            level, experience, salary = "manager", ((5, 7), (8, 11), (12, 18)), (14, 35)
            if position in ("General Manager", "Department Head"):
                experience, salary = ((8, 10), (11, 15), (16, 23)), (24, 60)
        elif position.startswith("Senior "):
            level, experience, salary = "staff", ((5, 6), (7, 9), (10, 14)), (16, 35)
        elif position.startswith("Junior "):
            level, experience, salary = "staff", ((0, 0), (1, 2), (3, 4)), (5, 13)
        else:
            level, experience, salary = "staff", ((0, 1), (2, 5), (6, 12)), (4, 14)
            if position in ("DevOps Engineer", "Data Engineer", "Business Analyst"):
                salary = (7, 26)
        years = rng.randint(*experience[experience_band])
        salary_low, salary_high = salary
        salary_min = (salary_low + round((salary_high - salary_low) * (experience_band + rng.random()) / 4)) * 1_000_000
        salary_max = min(salary_high * 1_000_000, salary_min + max(2_000_000, salary_min // 5))
        entered_at = date(2026, 12, 5) - timedelta(days=rng.randrange(365))
        since = entered_at.year - years
        qualification = ("S1" if is_id else "Bachelor's") if level != "staff" or rng.random() < 0.75 else "D3"
        education = {"degree": f"{qualification} {major}", "institution": rng.choice(institutions), "graduation_year": since}
        company, previous_company = rng.sample(EMPLOYERS, 2)
        focus = ", ".join(skills)
        quality = rng.choice(QUALITIES)
        evidence = {
            "very_good": (
                f"Menggunakan {skills[0]} untuk menekan pekerjaan ulang sebesar {rng.randint(12, 28)}%.",
                f"Used {skills[0]} to reduce rework by {rng.randint(12, 28)}%.",
            ),
            "good": (f"Menggunakan {skills[0]} untuk memperbaiki alur kerja tim.", f"Used {skills[0]} to improve team workflows."),
            "normal": (f"Mengerjakan tugas rutin terkait {skills[0]}.", f"Handled routine assignments involving {skills[0]}."),
            "bad": (f"Mengenal dasar {skills[0]} melalui pelatihan.", f"Completed introductory training in {skills[0]}."),
        }[quality][0 if is_id else 1]
        if years == 0:
            profile = (
                f"Lulusan {major} dengan minat pada posisi {position}. Proyek akhir mencakup {skills[0]}."
                if is_id else f"Recent graduate in {major} seeking a {position} role. Final project covered {skills[0]}."
            )
        elif level in ("manager", "c_level"):
            profile = (
                f"Berpengalaman {years} tahun di bidang {department}, dengan tanggung jawab atas KPI tim dan anggaran. {evidence}"
                if is_id else f"{years} years in {department}, with responsibility for team KPIs and budgets. {evidence}"
            )
        else:
            profile = (
                f"Berpengalaman {years} tahun di bidang {department}. Bidang kerja utama mencakup {focus}. {evidence}"
                if is_id else f"{years} years in {department}, with hands-on work in {focus}. {evidence}"
            )
        history = []
        if years:
            promoted = years >= 5
            latest_start = since + years // 2 if promoted else since
            history.append({"title": position, "company": company, "start_year": latest_start,
                            "end_year": entered_at.year, "highlights": [evidence]})
            if promoted:
                previous_title = "Team Lead" if level in ("manager", "c_level") else f"{department} Associate"
                history.append({
                    "title": previous_title, "company": previous_company, "start_year": since,
                    "end_year": latest_start,
                    "highlights": [f"Menyiapkan laporan berkala terkait {skills[1]}."
                                   if is_id else f"Prepared recurring reports related to {skills[1]}."],
                })
        target, summary, experience_label, education_label, skills_label = (
            ("Posisi yang dilamar", "Profil", "Pengalaman Kerja", "Pendidikan", "Keahlian") if is_id
            else ("Target position", "Profile", "Work Experience", "Education", "Skills")
        )
        sections = [f"{name}\n{city} | {email}\n{target}: {position}", f"{summary}\n{profile}"]
        if history:
            jobs = "\n\n".join(
                f"{job['title']} | {job['company']} | {job['start_year']}–{job['end_year']}\n• {job['highlights'][0]}"
                for job in history
            )
            sections.append(f"{experience_label}\n{jobs}")
        sections.extend([
            f"{education_label}\n{education['degree']} | {education['institution']} | {since}",
            f"{skills_label}\n{focus}",
            (
                f"Ekspektasi gaji: IDR {salary_min:,}–{salary_max:,} per bulan\n"
                f"Tanggal masuk talent pool: {entered_at.isoformat()}"
                if is_id else
                f"Expected salary: IDR {salary_min:,}–{salary_max:,} per month\n"
                f"Talent pool entry date: {entered_at.isoformat()}"
            ),
        ])
        added.append({
            "id": candidate_id,
            "name": name,
            "email": email,
            "location": city,
            "position": position,
            "display_position": position,
            "department": department,
            "language": language,
            "level": level,
            "expected_quality": quality,
            "years_relevant_experience": years,
            "skills": skills,
            "experience_summary": profile,
            "work_history": history,
            "education": education,
            "expected_salary": {"min": salary_min, "max": salary_max, "currency": "IDR", "period": "monthly"},
            "joined_at": entered_at.isoformat(),
            "cv_text": "\n\n".join(sections),
        })
    return added


CVS = make_cvs()
CVS += make_sample_cvs(CVS)
mcp = FastMCP("Dummy CVs")


@mcp.tool()
def cv_catalog() -> dict[str, Any]:
    """List synthetic CV counts by level, expected quality, and target position."""
    return {
        "total": len(CVS),
        "levels": dict(Counter(cv["level"] for cv in CVS)),
        "languages": dict(Counter(cv["language"] for cv in CVS)),
        "qualities": dict(Counter(cv["expected_quality"] for cv in CVS)),
        "positions": dict(sorted(Counter(cv["position"] for cv in CVS).items())),
    }


@mcp.tool()
def list_cvs(
    level: Level | None = None,
    quality: Quality | None = None,
    position: str | None = None,
    language: Literal["id", "en"] | None = None,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=50)] = 20,
) -> dict[str, Any]:
    """Return a page of synthetic CVs. Position is an exact, case-insensitive catalog title."""
    title = position.strip().casefold() if position is not None else None
    matches = [
        cv for cv in CVS
        if (level is None or cv["level"] == level)
        and (quality is None or cv["expected_quality"] == quality)
        and (language is None or cv["language"] == language)
        and (title is None or cv["position"].casefold() == title)
    ]
    end = offset + limit
    return {
        "total": len(matches),
        "next_offset": end if end < len(matches) else None,
        "cvs": matches[offset:end],
    }


def protected_http_app(token: str, public_host: str | None) -> ASGIApp:
    if fullmatch(r"[A-Za-z0-9_-]{32,}", token) is None:
        raise ValueError("MCP_BEARER_TOKEN must contain at least 32 URL-safe characters.")

    mcp.settings.stateless_http = True
    mcp.settings.json_response = True
    security = mcp.settings.transport_security
    if public_host:
        security.allowed_hosts.append(public_host)
        security.allowed_origins.append(f"https://{public_host}")
    app = mcp.streamable_http_app()
    expected = token.encode("ascii")

    async def authenticate(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            authorization = Headers(scope=scope).getlist("authorization")
            if len(authorization) == 1:
                scheme, _, supplied = authorization[0].partition(" ")
                if scheme.lower() == "bearer" and compare_digest(supplied.encode("latin-1"), expected):
                    await app(scope, receive, send)
                    return
            response = JSONResponse(
                {"error": "Unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="dummy-cvs"'},
            )
            await response(scope, receive, send)
            return
        await app(scope, receive, send)

    return authenticate


if __name__ == "__main__":
    parser = ArgumentParser(description="Serve synthetic CVs over MCP.")
    parser.add_argument("--http", action="store_true", help="Serve Streamable HTTP on /mcp.")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--public-host", help="Public HTTPS hostname without scheme or path.")
    args = parser.parse_args()
    if args.http:
        try:
            app = protected_http_app(environ.get("MCP_BEARER_TOKEN", ""), args.public_host)
        except ValueError as exc:
            parser.error(str(exc))
        uvicorn.run(app, host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")
