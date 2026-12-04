from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from posting_fetch import public_url
from analysis_diagnostics import ValidationIssue


# Labels are shared with the editor so that a stored field is also a usable citation.
CATEGORIES = {
    "학력": ["학교명", "전공", "학위", "상태", "입학 연월", "졸업 연월", "비고"],
    "경력": ["회사명", "직무·담당 역할", "고용형태", "부서·직책", "재직 여부", "입사 연월", "퇴사 연월", "담당 업무와 성과", "성과", "비고"],
    "자격증": ["자격증명", "발급 기관", "취득일", "유효기간"],
    "기술스택": ["기술·도구명", "숙련도", "사용 기간", "숙련도·경험 설명"],
    "프로젝트": ["프로젝트명", "소속", "시작 연월", "종료 연월", "사용 기술", "역할과 기여", "성과", "링크"],
}
SAMPLE_PROFILE = [
    {"id": "7a9817ae-2b45-42c9-bdcf-824379a25cc8", "category": "기술스택",
     "fields": {"기술·도구명": "Java", "사용 기간": "2년", "숙련도·경험 설명": "Spring Boot로 채용 API를 개발했습니다."}},
    {"id": "ec436a91-9228-4c73-a962-087e4729d133", "category": "기술스택",
     "fields": {"기술·도구명": "Python", "숙련도·경험 설명": "초급"}},
]
SAMPLE_BODY = """백엔드 개발자 채용
주요 업무
Java 기반 서비스 API 개발
필수조건
Java 사용 경험
정보처리기사 보유
우대사항
Python 숙련도 상급"""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Item(Strict):
    id: UUID
    category: Literal["학력", "경력", "자격증", "기술스택", "프로젝트"]
    fields: dict[str, Annotated[str, StringConstraints(strip_whitespace=True, max_length=1200)]]

    @model_validator(mode="after")
    def known_fields(self):
        if self.fields.keys() - set(CATEGORIES[self.category]):
            raise ValueError("지원하지 않는 필드입니다.")
        self.fields = {k: v for k, v in self.fields.items() if v}
        if not self.fields:
            raise ValueError("각 항목에는 하나 이상의 값이 필요합니다.")
        return self


class Profile(Strict):
    items: list[Item] = Field(max_length=60)

    @model_validator(mode="after")
    def bounded(self):
        if len({i.id for i in self.items}) != len(self.items):
            raise ValueError("항목 식별자가 중복되었습니다.")
        if sum(len(v) for i in self.items for v in i.fields.values()) > 20000:
            raise ValueError("프로필은 총 20,000자까지 저장할 수 있습니다.")
        return self


class FetchRequest(Strict):
    url: Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class URLStart(FetchRequest):
    mode: Literal["example", "llm"] = "example"


class CatalogStart(Strict):
    mode: Literal["example", "llm"] = "example"
    role: str | None = Field(default=None, max_length=80)


class KoreanSyncStart(Strict):
    keyword: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""
    limit: int = Field(default=10, ge=1, le=10, strict=True)

    @field_validator("keyword")
    @classmethod
    def plain_keyword(cls, value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("검색어에는 제어 문자를 넣을 수 없습니다.")
        return value


class DocumentUpload(Strict):
    name: Annotated[str, StringConstraints(min_length=1, max_length=180)]
    content: Annotated[str, StringConstraints(min_length=1, max_length=11184812)]


class SourceUpdate(Strict):
    url: Annotated[str, StringConstraints(min_length=1, max_length=2048)] | None = None
    parent_id: UUID | None = None
    catalog_id: UUID | None = None
    preview_only: bool = False
    use_saved_draft: bool = False
    material_url: Annotated[str, StringConstraints(min_length=1, max_length=2048)] | None = None
    ocr_source_id: str | None = Field(default=None, max_length=100)
    documents: list[DocumentUpload] = Field(default_factory=list, max_length=2)
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20000)] | None = None
    role: str | None = Field(default=None, max_length=80)
    confirm_unverified: bool = False
    mode: Literal["example", "llm"] = "example"


class Posting(Strict):
    body: Annotated[str, StringConstraints(min_length=1, max_length=20000)]
    method: Literal["paste", "url", "url_edited"] = "paste"
    source_url: str | None = Field(default=None, max_length=2048)
    original_body: str | None = Field(default=None, max_length=20000)

    @model_validator(mode="after")
    def check_source(self):
        if self.method == "paste" and self.source_url is None:
            return self
        if self.method == "paste" or not self.source_url:
            raise ValueError("공고 출처를 확인하세요.")
        self.source_url = str(public_url(self.source_url))
        return self

    @field_validator("body")
    @classmethod
    def non_blank(cls, value):
        if not value.strip():
            raise ValueError("공고 원문을 입력하세요.")
        return value.strip()


class Start(Strict):
    posting_id: UUID
    mode: Literal["example", "llm"]


class Verdict(StrEnum):
    MET = "충족"
    NO = "미충족"
    UNKNOWN = "확인 필요"


class Citation(Strict):
    item_id: str
    field: str
    quote: str


class Finding(Strict):
    description: str
    kind: Literal["필수조건", "우대사항", "분류 확인 필요"]
    verdict: Verdict
    line: int
    quote: str
    evidence: list[Citation]
    reason: str
    follow_up: str


class Relevance(Strict):
    kind: Literal["연결 경험", "부분 연결", "확인할 역량", "명시적 경험 없음"]
    description: str
    line: int
    quote: str
    evidence: list[Citation]


class Draft(Strict):
    conditions: list[Finding]
    relevance: list[Relevance]


class GroundedNote(Strict):
    line: int
    evidence: list[Citation]


class WorkNote(Strict):
    line: int
    interpretation: str
    uncertainty: str
    connection_limit: str


class Highlight(GroundedNote):
    title: str
    why: str
    missing: str


class Priority(GroundedNote):
    kind: Literal["필수요건 확인", "경험 설명 보완", "경험 유무 확인", "명시적 경험 없음"]
    current: str
    missing: str
    next_step: str


class Interview(GroundedNote):
    question: str
    why: str
    preparation: str


class EmployerQuestion(Strict):
    line: int
    question: str
    why: str


class Insights(Strict):
    work_notes: list[WorkNote]
    highlights: list[Highlight]
    priorities: list[Priority]
    interview: list[Interview]
    employer: list[EmployerQuestion]


class DeepDraft(Draft):
    insights: Insights


def validate_result(draft, body, items):
    lines = body.splitlines()
    by_id = {i["id"]: i for i in items}
    rows = draft.conditions + draft.relevance
    if len(rows) > 100:
        raise ValueError("결과 크기 초과")
    for n, row in enumerate(rows):
        finding = isinstance(row, Finding)
        path = f"conditions[{n}]" if finding else f"relevance[{n-len(draft.conditions)}]"
        if not row.description.strip() or not row.quote.strip() or not 1 <= row.line <= len(lines):
            raise ValidationIssue("result", path, "empty_description_or_invalid_posting_line", row.line)
        if row.quote not in lines[row.line - 1]:
            raise ValidationIssue("result", path + ".quote", "posting_quote_mismatch", row.line)
        for j, ref in enumerate(row.evidence):
            value = by_id.get(ref.item_id, {}).get("fields", {}).get(ref.field, "")
            if not ref.quote.strip() or ref.quote not in value:
                raise ValidationIssue("result", f"{path}.evidence[{j}]", "profile_quote_mismatch", row.line)
        if finding:
            if not row.reason.strip() or (row.verdict == Verdict.UNKNOWN and not row.follow_up.strip()):
                raise ValidationIssue("result", path, "missing_reason_or_follow_up", row.line)
            needs_evidence = row.verdict != Verdict.UNKNOWN
        else:
            needs_evidence = row.kind != "확인할 역량"
        if needs_evidence and not row.evidence:
            raise ValidationIssue("result", path + ".evidence", "verdict_missing_evidence", row.line)
    result = draft.model_dump(mode="json")
    for n, row in enumerate(result["conditions"], 1):
        row["id"] = f"C{n:02}"
    required = [c.verdict for c in draft.conditions if c.kind == "필수조건"]
    if Verdict.NO in required:
        summary = "필수조건 중 미충족 존재"
    elif not required or any(c.kind == "분류 확인 필요" for c in draft.conditions):
        summary = "필수조건을 충분히 파악하지 못함"
    elif Verdict.UNKNOWN in required:
        summary = "확인 필요한 필수조건 존재"
    else:
        summary = "추출된 필수조건 모두 충족"
    result.update(summary=summary, counts={v.value: sum(c.verdict == v for c in draft.conditions) for v in Verdict})
    return result
