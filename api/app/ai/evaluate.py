"""What code makes of the AI's part scores. The AI scores each part 1-5 or leaves it NOT_ASSESSED; code applies
the job's weights, so a weight change never needs the AI again. Pure functions over the stored (dict) form."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.ai.schemas import PARTS, Checklist, Part

LABELS: dict[Part, str] = {
    "competency": "Kompetensi", "experience": "Pengalaman relevan", "ownership": "Ownership & otonomi",
    "leadership": "Kepemimpinan", "strategic": "Dampak strategis/bisnis",
}
INFERRED_NOTE = "Syarat ini disimpulkan AI dari teks lowongan; mohon HR pastikan."


class Weights(BaseModel):
    competency: int = Field(ge=0, le=100)
    experience: int = Field(ge=0, le=100)
    ownership: int = Field(ge=0, le=100)
    leadership: int = Field(ge=0, le=100)
    strategic: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def _total_100(self):
        if sum(self.model_dump().values()) != 100:
            raise ValueError("weights must total 100")
        return self


def _w(*v: int) -> Weights:
    return Weights(**dict(zip(PARTS, v)))


DEFAULT_WEIGHTS: dict[str, Weights] = {
    "junior": _w(70, 10, 10, 0, 10), "mid": _w(60, 20, 15, 0, 5),
    "senior": _w(50, 25, 15, 10, 0), "manager": _w(35, 20, 15, 20, 10),
}


def weights_for(seniority: str | None, weights: dict | None) -> Weights:
    if weights:
        return Weights.model_validate(weights)
    return DEFAULT_WEIGHTS.get(seniority or "mid", DEFAULT_WEIGHTS["mid"])


def part_score(evaluation: dict | None, part: Part) -> int | None:
    return next((p.get("score") for p in (evaluation or {}).get("parts") or [] if p.get("part") == part), None)


def score(evaluation: dict | None, w: Weights) -> tuple[int | None, int]:
    """(overall 0-100 or None, coverage = percent of the job's weight that was assessed)."""
    weights = w.model_dump()
    assessed = [(weights[p], s) for p in PARTS if weights[p] > 0 and (s := part_score(evaluation, p)) is not None]
    coverage = sum(wt for wt, _ in assessed)
    if not coverage:
        return None, 0
    return round(sum(wt * s * 20 for wt, s in assessed) / coverage), coverage


def eligibility(checklist: Checklist, results: dict[str, str]) -> Literal["memenuhi", "perlu_dicek", "belum_memenuhi"]:
    """The Mandatory gate, apart from the weighted score. An AI-inferred must never makes a candidate ineligible."""
    musts = [i for i in checklist.items if i.kind == "must"]
    if any(not i.inferred and results.get(i.id) == "not_met" for i in musts):
        return "belum_memenuhi"
    if any(results.get(i.id, "unknown") != "met" for i in musts):
        return "perlu_dicek"
    return "memenuhi"


def qualification_gaps(checklist: Checklist, results: dict[str, str]) -> list[dict]:
    return [
        {"item_id": i.id, "text": i.text, "status": results.get(i.id, "unknown"), "inferred": i.inferred,
         "note": INFERRED_NOTE if i.inferred else ""}
        for i in checklist.items if i.kind == "must" and results.get(i.id, "unknown") != "met"
    ]


def hold_reason(overall: int | None, coverage: int, evaluation: dict | None, w: Weights, min_score: int,
                min_coverage: int) -> str | None:
    """Why the score gate holds a candidate for HR; None when both cut-offs pass."""
    if overall is None:
        return "Belum ada skor: bukti di CV belum cukup untuk dinilai"
    if overall >= min_score and coverage >= min_coverage:
        return None
    weights = w.model_dump()
    missing = [LABELS[p].lower() for p in PARTS if weights[p] > 0 and part_score(evaluation, p) is None]
    return f"Skor {overall} · bobot dinilai {coverage}%" + (f": tidak ada bukti untuk {', '.join(missing)}" if missing else "")
