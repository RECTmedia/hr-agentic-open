from typing import Literal

from pydantic import BaseModel, Field, model_validator

ItemKind = Literal["must", "nice", "flexible", "experience", "interview"]
Status = Literal["met", "partly", "not_met", "unknown"]
Seniority = Literal["junior", "mid", "senior", "manager"]
Part = Literal["competency", "experience", "ownership", "leadership", "strategic"]
PARTS: tuple[Part, ...] = ("competency", "experience", "ownership", "leadership", "strategic")
ExperienceState = Literal["relevant", "no_experience", "no_relevant_experience", "no_information", "insufficient_evidence"]


class ChecklistItem(BaseModel):
    id: str  # m1.. (must), n1.. (nice), f1.. (flexible), e1.. (experience), i1.. (interview)
    kind: ItemKind
    text: str
    inferred: bool = False  # on a must: the text does not clearly mark it required, or the AI made it more precise
    min_years: int | None = None
    interview_question: str | None = None

    @model_validator(mode="after")
    def _interview_needs_question(self):
        if self.kind == "interview" and not self.interview_question:
            raise ValueError("interview items require interview_question")
        return self


class ExcludedLine(BaseModel):
    text: str
    reason: str


class Checklist(BaseModel):
    items: list[ChecklistItem]
    excluded: list[ExcludedLine]
    seniority: Seniority | None = None  # the AI's suggestion; the job's own setting lives in jobs.seniority


class ItemResult(BaseModel):
    item_id: str
    status: Status
    evidence: str | None  # verbatim CV quote


class Contact(BaseModel):
    name: str | None
    email: str | None
    phone: str | None


class Profile(BaseModel):
    skills: list[str]
    years_experience: float | None
    roles: list[str]


class PartScore(BaseModel):
    part: Part
    score: int | None = Field(ge=1, le=5)  # None = NOT_ASSESSED: no evidence, never a low score
    evidence: list[str]  # verbatim CV quotes
    reason: str


class Evaluation(BaseModel):
    parts: list[PartScore]
    experience_state: ExperienceState
    strengths: list[str]
    development_areas: list[str]
    potential: Literal["high", "normal", "unclear"]
    potential_reason: str


class CvScreen(BaseModel):
    contact: Contact
    results: list[ItemResult]
    gaps: list[str]
    recommendation: Literal["shortlist", "maybe", "reject"]
    profile: Profile
    evaluation: Evaluation | None = None  # None only in legacy screens; check_screen requires it
    is_cv: bool = True  # false: the file is not a CV at all (a chat screenshot, an invoice, an ID card); 6 Dec 2026


class BriefQuestion(BaseModel):
    question: str
    checks: Literal["cv_claim", "gap", "trait"]
    about: str  # the claim, checklist gap or trait the question tests
    cv_quote: str | None  # verbatim CV quote for a cv_claim question
    good_answer: str
    weak_answer: str


class InterviewBrief(BaseModel):
    summary: str
    gaps: list[str]
    questions: list[BriefQuestion] = Field(min_length=3, max_length=6)


class PickReason(BaseModel):
    text: str
    evidence: str  # exact quote from the picked finalist's data


class HirePick(BaseModel):
    application_id: str
    reasons: list[PickReason] = Field(min_length=1, max_length=4)
    risks: list[str] = Field(max_length=3)
