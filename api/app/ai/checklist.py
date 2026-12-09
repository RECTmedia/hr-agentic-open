import logging
import re

from app.ai.llm import structured
from app.ai.schemas import Checklist, ChecklistItem, ExcludedLine

log = logging.getLogger(__name__)

UNFAIR_PATTERNS: dict[str, re.Pattern] = {
    k: re.compile(v, re.IGNORECASE)
    for k, v in {
        # "Maks. 30 tahun" alone is an age cap. Durations ("kontrak maksimal 2 tahun") use small
        # numbers or a duration word, so only an age-like number (17-69) with no such word counts.
        "age": r"\b(?:ber|se)?(?:usia|umur)(?:nya)?\b|\bage\b|years old"
        r"|^(?!.*(?:pengalaman|kontrak|masa kerja|garansi|ditempatkan|penempatan|periode|durasi))"
        r".*\b(?:maks\w*|max)\.?\s*(?:1[7-9]|[2-6]\d)\s*(?:tahun|thn|th)\b"
        # Birth dates, as in the personal-data block that opens most Indonesian CVs.
        r"|\blahir\b|\bkelahiran\b|\bttl\b|date of birth|\bborn\b|\bdob\b"
        # A bare age ("28 tahun", "25-35 tahun") opening a line or clause, unless it is experience.
        r"|(?:^|[,;]\s*)(?:1[7-9]|[2-6]\d)\s*(?:(?:-|–|sampai|s/d)\s*(?:1[7-9]|[2-6]\d)\s*)?(?:tahun|thn|th)\b"
        r"(?!\s+(?:pengalaman|di|sebagai|bekerja|memimpin|mengelola|experience)\b)",
        # Whole words only: names like "Supriadi" and "Apriani" contain "pria".
        "gender": r"\bpria\b|\bwanita\b|laki[- ]?laki|perempuan|jenis kelamin|gender|\bmale\b|female",
        "religion": r"agama|religion|muslim|kristen|katolik|hindu|buddha|hijab|jilbab"
        r"|\bislam\b|\bprotestan\b|\bkonghucu\b|\bbudha\b",
        # "single" only as a status ("Single", "Status: single"), so "single source of truth" stays.
        "marital": r"menikah|status pernikahan|married|lajang|berkeluarga|\bsingle\W*$|\bstatus\b.*\bsingle\b"
        r"|single parent|\bjanda\b|\bduda\b|\bkawin\b|perkawinan",
        # Heights need a number, so "perguruan tinggi minimal S1" stays.
        "appearance": r"berpenampilan|penampilan|appearance|good[- ]?looking|tinggi badan|berat badan"
        r"|\btinggi\s+(?:(?:min|maks)\w*\.?\s*)?1[4-9]\d\b|\b1[4-9]\d\s?cm\b",
    }.items()
}

# Phrases that contain a protected word but are not about the person. They are blanked out
# before that category's pattern runs: finance terms (useful life, receivables aging) and
# university names.
ALLOWED: dict[str, re.Pattern] = {
    "age": re.compile(r"\bumur\s+(?:ekonomis|manfaat|piutang|h?utang|persediaan|aset|aktiva)\b", re.IGNORECASE),
    "religion": re.compile(
        r"\b(?:universitas|univ\.?|institut|sekolah tinggi|politeknik|akademi|stie|stt)\s+(?:kristen|katolik|hindu|buddha|islam)\b"
        # Islamic finance is a skill, not a faith requirement.
        r"|\b(?:keuangan|perbankan|akuntansi|ekonomi|asuransi|bank)\s+(?:syariah|islam)\b",
        re.IGNORECASE,
    ),
}

_TAIL ="is about who the person is, not what they can do, so the AI leaves it out of scoring."
REASONS = {
    "age": f"Age {_TAIL}",
    "gender": f"Gender {_TAIL}",
    "religion": f"Religion {_TAIL}",
    "marital": f"Marital status {_TAIL}",
    "appearance": f"Appearance {_TAIL}",
}

SYSTEM_PROMPT = """You turn a job's qualification text and a persona note into a screening checklist.

Rules:
- Split the requirements into five kinds: "must" (hard requirements), "nice" (nice-to-haves), "flexible" (requirements that can be traded off or learned on the job, e.g. "S1 diutamakan, atau pengalaman setara"), "experience" (one item per line of the Persona note), and "interview" (traits a CV cannot prove, such as teamwork or attention to detail; each needs an interview_question).
- Give ids m1.., n1.., f1.., e1.., i1.. per kind.
- Set inferred=true on a "must" item when the text does not clearly mark it as required, or when you made it more precise than the text (for example a number you read into it). Otherwise inferred=false.
- Suggest the job's seniority from its title and qualifications: "junior", "mid", "senior" or "manager".
- Turn vague numbers like "4-5 tahun" into the lower number and put it in min_years.
- Any line about a protected attribute (age, gender, religion, marital status, appearance, height or weight) must NOT become an item. Put it in "excluded" with the original text.
- Write item text in the same language as the job description.
- Never invent requirements that are not in the input."""


class ChecklistError(Exception):
    pass


def _matches(category: str, text: str) -> bool:
    allowed = ALLOWED.get(category)
    return bool(UNFAIR_PATTERNS[category].search(allowed.sub(" ", text) if allowed else text))


def unfair_category(text: str) -> str | None:
    return next((k for k in UNFAIR_PATTERNS if _matches(k, text)), None)


def _category(i: ChecklistItem) -> str | None:
    # The interview question is shown to HR as an AI suggestion too, so it gets the same check.
    return next((c for t in (i.text, i.interview_question) if t and (c := unfair_category(t))), None)


def find_unfair(items: list[ChecklistItem]) -> list[str]:
    return [i.text for i in items if _category(i)]


def fairness_guard(checklist: Checklist) -> Checklist:
    kept: list[ChecklistItem] = []
    excluded = list(checklist.excluded)
    for i in checklist.items:
        cat = _category(i)
        if cat:
            excluded.append(ExcludedLine(text=i.text, reason=REASONS[cat]))
        else:
            kept.append(i)
    return Checklist(items=kept, excluded=excluded, seniority=checklist.seniority)


async def generate_checklist(kualifikasi: str, persona: str) -> Checklist:
    messages = [
        ("system", SYSTEM_PROMPT),
        ("human", f"Kualifikasi:\n{kualifikasi}\n\nPersona:\n{persona}"),
    ]
    last: Exception | None = None
    for _ in range(2):
        try:
            # Built per attempt: building the client raises OpenAIError when the API key is missing.
            chain = structured(Checklist)
            return fairness_guard(Checklist.model_validate(await chain.ainvoke(messages)))
        except Exception as e:  # client, network, parse or validation failure: retry once
            last = e
            log.warning("checklist generation failed: %s", e)
    raise ChecklistError(str(last)) from last
