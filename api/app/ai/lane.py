"""Which review lane a screened CV goes in. Code decides, not the LLM: the same results always give the same lane."""
from typing import Literal

from app.ai.schemas import Checklist, CvScreen

Lane = Literal["rekomendasi_kuat", "perlu_dicek", "belum_memenuhi"]


def lane(screen: CvScreen | None, checklist: Checklist, ai_error: str | None) -> tuple[Lane, list[str]]:
    """(lane, ids of must items not met, in checklist order). Rules apply in order; the first match wins."""
    if ai_error or screen is None or not screen.is_cv:  # not a CV: HR looks at it, it is never contacted automatically
        return "perlu_dicek", []
    status = {r.item_id: r.status for r in screen.results}
    musts = [i.id for i in checklist.items if i.kind == "must"]
    # A must-have the AI inferred never blocks; when not met it goes to HR (Perlu dicek) like an unclear one
    failed = [i.id for i in checklist.items if i.kind == "must" and not i.inferred and status.get(i.id) == "not_met"]
    if failed:
        return "belum_memenuhi", failed
    if any(status.get(i, "unknown") != "met" for i in musts):
        return "perlu_dicek", []
    if any(status.get(i.id, "unknown") != "met" for i in checklist.items if i.kind == "experience"):
        return "perlu_dicek", []
    if screen.recommendation == "reject":  # the AI and the rules disagree
        return "perlu_dicek", []
    return "rekomendasi_kuat", []
