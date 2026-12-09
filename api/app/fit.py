"""'Fit 100%': every condition met, checked by code. A fit candidate is approved and
invited without HR (graph.decide_after_answers); the interview slots, not a link, decide when the invite goes out."""

# What each missed condition is called on the HR card.
MISSED = {
    "lane": "CV bukan Rekomendasi kuat",
    "interest": "Minat belum dikonfirmasi",
    "salary_unclear": "Ekspektasi gaji belum berupa angka jelas",
    "salary_above_range": "Ekspektasi gaji di atas rentang lowongan",
    "conflicts": "Jawaban berbeda dari data lowongan",
    "wants_hr": "Minta bicara dengan HR",
    "job_salary": "Lowongan belum punya gaji tertinggi",
    "job_location": "Lowongan belum punya lokasi",
}


def missed(lane: str | None, answer: dict | None, job: dict) -> list[str]:
    """Keys of MISSED that stop this candidate from being fit; empty means fit 100%.
    answer: the confirmations row (interest, salary_min, salary_kind, conflicts, wants_hr), job: salary_max,
    location."""
    out = []
    if lane != "rekomendasi_kuat":
        out.append("lane")
    a = answer or {}
    if a.get("interest") is not True:
        out.append("interest")
    if a.get("salary_min") is None or a.get("salary_kind") not in ("exact", "range"):
        out.append("salary_unclear")
    elif job.get("salary_max") is not None and a["salary_min"] > job["salary_max"]:
        out.append("salary_above_range")
    if set(a.get("conflicts") or []) - {"salary_above_range"}:  # the salary is judged above, not twice
        out.append("conflicts")
    if a.get("wants_hr"):
        out.append("wants_hr")
    if job.get("salary_max") is None:
        out.append("job_salary")
    if not (job.get("location") or "").strip():
        out.append("job_location")
    return out
