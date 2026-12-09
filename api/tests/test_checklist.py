import pytest

from app.ai.checklist import fairness_guard, find_unfair, unfair_category
from app.ai.schemas import Checklist, ChecklistItem, ExcludedLine


def item(kind, text, i):
    return ChecklistItem(id=f"{kind[0]}{i}", kind=kind, text=text)


def test_age_line_is_excluded():
    out = fairness_guard(Checklist(items=[item("must", "Usia maksimal 35 tahun", 1)], excluded=[]))
    assert out.items == [] and out.excluded[0].reason.startswith("Age is about who the person is")


def test_domicile_and_experience_years_kept():
    c = Checklist(items=[item("must", "Domisili Jakarta", 1), item("must", "Pengalaman minimal 4 tahun", 2)], excluded=[])
    assert len(fairness_guard(c).items) == 2


def test_gender_and_appearance_excluded():
    c = Checklist(items=[item("must", "Pria", 1), item("nice", "Berpenampilan menarik", 1)], excluded=[])
    assert fairness_guard(c).items == []


def test_religion_and_marital_excluded_with_own_reasons():
    c = Checklist(items=[item("must", "Beragama Islam (agama)", 1), item("nice", "Belum menikah", 1)], excluded=[])
    out = fairness_guard(c)
    assert out.items == []
    assert [e.reason.split(" is about")[0] for e in out.excluded] == ["Religion", "Marital status"]


def test_guard_is_idempotent_and_keeps_existing_excluded():
    prior = ExcludedLine(text="Wanita", reason="whatever the model said")
    once = fairness_guard(Checklist(items=[item("must", "Usia 25-30", 1), item("must", "Excel", 2)], excluded=[prior]))
    assert once.excluded[0] == prior and len(once.excluded) == 2
    assert fairness_guard(once) == once


def test_find_unfair_returns_matching_texts():
    items = [item("must", "Usia maksimal 35 tahun", 1), item("must", "Excel", 2), item("nice", "Single", 1)]
    assert find_unfair(items) == ["Usia maksimal 35 tahun", "Single"]


@pytest.mark.parametrize(
    "text, category",
    [
        ("Good looking", "Appearance"),
        ("Laki laki", "Gender"),
        ("Laki-laki", "Gender"),
        ("Lajang", "Marital status"),
        ("Sudah berkeluarga", "Marital status"),
        ("Berhijab", "Religion"),
        ("Berjilbab", "Religion"),
        ("Tinggi min. 165 cm", "Appearance"),
        ("Tinggi badan proporsional", "Appearance"),
        ("Berat badan ideal", "Appearance"),
        ("Maks. 30 tahun", "Age"),
        ("Not more than 30 years old", "Age"),
        ("Berusia 25-35 tahun", "Age"),
        ("Usianya tidak lebih dari 30 tahun", "Age"),
        ("Diutamakan seusia 25-30", "Age"),
        ("Max 35 tahun", "Age"),
        ("Single parent tidak diterima", "Marital status"),
        ("Bukan janda atau duda", "Marital status"),
        ("Status perkawinan: belum kawin", "Marital status"),
        ("Lahir 12 Mei 1996", "Age"),
        ("TTL: Jakarta, 12-05-1996", "Age"),
        ("Kelahiran 1995 ke atas", "Age"),
        ("28 tahun, lulusan S1 Akuntansi", "Age"),
        ("25-35 tahun", "Age"),
        ("Islam", "Religion"),
        ("Protestan atau Konghucu", "Religion"),
        ("Pria/Wanita", "Gender"),
        ("Diutamakan wanita", "Gender"),
    ],
)
def test_unfair_phrasings_are_excluded(text, category):
    out = fairness_guard(Checklist(items=[item("must", text, 1)], excluded=[]))
    assert out.items == [] and out.excluded[0].reason.startswith(f"{category} is about")


@pytest.mark.parametrize(
    "text",
    [
        "Pernah mengelola sumur bor",
        "Membangun single source of truth untuk laporan keuangan",
        "Lulusan perguruan tinggi minimal S1 Akuntansi",
        "Pengalaman maksimal 3 tahun",
        "Domisili Jakarta Selatan",
        # Finance terms that use "umur" (useful life, receivables aging) are not about a person's age.
        "Memahami penyusutan dan umur ekonomis aset tetap",
        "Menyusun analisis umur piutang dan umur utang",
        # Durations that are not ages.
        "Kontrak maksimal 2 tahun",
        "Masa kerja maks. 10 tahun",
        "Garansi maks 1 tahun",
        "Bersedia ditempatkan maksimal 1 tahun di luar kota",
        # University names are education, not religion.
        "Lulusan Universitas Kristen Petra atau Universitas Katolik Parahyangan",
        # Islamic finance is a skill, and university names are education.
        "Memahami akuntansi keuangan syariah dan perbankan Islam",
        "Lulusan Universitas Islam Indonesia",
        # Long experience is not an age.
        "20 tahun pengalaman di audit",
        "Selama 20 tahun di audit eksternal",
        "Pengalaman 25 tahun sebagai controller",
    ],
)
def test_fair_lines_are_kept(text):
    assert find_unfair([item("must", text, 1)]) == []


def test_unfair_interview_question_excludes_its_item():
    i = ChecklistItem(id="i1", kind="interview", text="Komitmen jangka panjang", interview_question="Apakah Anda sudah berkeluarga?")
    assert find_unfair([i]) == ["Komitmen jangka panjang"]
    out = fairness_guard(Checklist(items=[i], excluded=[]))
    assert out.items == [] and out.excluded[0].text == "Komitmen jangka panjang"
    assert out.excluded[0].reason.startswith("Marital status")


@pytest.mark.parametrize("text", ["Supriadi adalah akuntan senior", "Apriani, akuntan senior", "Swanita Dewi, staf pajak"])
def test_names_containing_gender_words_are_not_flagged(text):
    assert unfair_category(text) is None


def test_fairness_guard_keeps_seniority():
    from app.ai.checklist import fairness_guard
    from app.ai.schemas import Checklist, ChecklistItem
    c = Checklist(items=[ChecklistItem(id="m1", kind="must", text="Excel", inferred=True)], excluded=[], seniority="senior")
    out = fairness_guard(c)
    assert out.seniority == "senior" and out.items[0].inferred is True


def test_checklist_prompt_rules():
    from app.ai.checklist import SYSTEM_PROMPT
    for word in ('"flexible"', "inferred", "seniority", "Never invent requirements"):
        assert word in SYSTEM_PROMPT
