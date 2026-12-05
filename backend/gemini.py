"""Free-tier Gemini REST adapter. No paid provider fallback or automatic retry."""
import json
import hashlib
import os
import re

import httpx

from domain import DeepDraft
from analysis_diagnostics import ValidationIssue
from pydantic import ValidationError

DEFAULT_MODEL = "gemini-3.1-flash-lite"
FREE_MODELS = {DEFAULT_MODEL}
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/"
HIDDEN = "[제외된 개인 정보]"
PROFILE_FIELDS = {
    "학력": {"전공", "학위", "상태"},
    "경력": {"직무·담당 역할", "고용형태", "재직 여부", "담당 업무와 성과"},
    "프로젝트": {"사용 기술", "역할과 기여"},
    "기술스택": {"기술·도구명", "숙련도", "숙련도·경험 설명"},
    "자격증": {"자격증명"},
}
PRIVATE_TEXT = re.compile(
    r"https?://\S+|www\.\S+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"
    r"|(?<!\d)(?:\+82[- .]?)?(?:0\d{1,2}[- .]?)\d{3,4}[- .]?\d{4}(?!\d)"
    r"|\b\d{6}[- ]?[1-4]\d{6}\b"
    r"|(?:성명|연락처|전화번호|주소|자격번호)\s*[:：][^\n]+",
    re.I,
)


class GeminiError(Exception):
    pass


def configured_model():
    return os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip()


def configuration_error(model=None):
    if not os.getenv("GEMINI_API_KEY", "").strip():
        return "Gemini 설정 필요: GEMINI_API_KEY를 확인하세요."
    if configured_model() not in FREE_MODELS or model is not None and model != configured_model():
        return "현재 무료 사용을 지원하는 Gemini 모델만 실행할 수 있습니다."
    if os.getenv("GEMINI_FREE_TIER_CONFIRMED", "") != "true":
        return "Gemini 무료 프로젝트 확인 필요: 무료 구간과 결제 미연결 상태를 확인하세요."
    return ""


def minimized_data(data, career_months):
    aliases = {item["id"]: f"P{n:02}" for n, item in enumerate(data["profile"], 1)}
    private_names = {value for item in data["profile"] for field, value in item["fields"].items()
                     if field in {"학교명", "회사명", "프로젝트명"} and len(value) >= 3}
    names = re.compile("|".join(re.escape(name) for name in sorted(private_names, key=len, reverse=True)), re.I) if private_names else None

    def scrub(text):
        text = PRIVATE_TEXT.sub(HIDDEN, text)
        return names.sub(HIDDEN, text) if names else text

    profile = []
    for item in data["profile"]:
        fields = {key: max(scrub(value).split(HIDDEN), key=len).strip() for key, value in item["fields"].items()
                  if key in PROFILE_FIELDS.get(item["category"], set())}
        fields = {key: value for key, value in fields.items() if value}
        if fields:
            profile.append({"id": aliases[item["id"]], "category": item["category"], "fields": fields})
    if not profile:
        raise GeminiError("개인 식별 정보를 제외한 뒤 모델에 보낼 비교 근거가 없습니다.")
    included = {item["id"] for item in profile}
    targeting = {line for group in data["targets"].values() for line in group}
    lines = [(n, scrub(line)) for n, line in data["posting_lines"]]
    if any(HIDDEN in line for n, line in lines if n in targeting):
        raise GeminiError("판정할 공고 문구에 제거할 정보가 포함돼 외부 전송을 중단했습니다.")
    sent = {
        "as_of": data["as_of"], "role": scrub(data["role"]) if data["role"] else None,
        "profile": profile, "targets": data["targets"], "posting_lines": lines,
        "employment": {aliases[id]: months for id, months in career_months.items() if aliases[id] in included},
    }
    return sent, {alias: id for id, alias in aliases.items()}


def payload_for(system, data, limit):
    refs = {f"E{n:03}": (item["id"], field, quote)
            for n, (item, field, quote) in enumerate(
                ((item, field, quote) for item in data["profile"] for field, quote in sorted(item["fields"].items())), 1)}
    schema = DeepDraft.model_json_schema()
    schema["$defs"]["Citation"] = {
        "type": "object",
        "properties": {"evidence_id": {"type": "string"}},
        "required": ["evidence_id"], "additionalProperties": False,
    }
    quotes = dict(data["posting_lines"])
    items = {posting_item_id(section, quotes[line]): (section, line, quotes[line])
             for section, rows in data["targets"].items() for line in rows}
    for kind in ("Finding", "Relevance"):
        definition = schema["$defs"][kind]
        for field in ("quote", "line", *(("kind",) if kind == "Finding" else ())):
            del definition["properties"][field]
            definition["required"].remove(field)
        definition["properties"]["posting_item_id"] = {"type": "string"}
        definition["required"].append("posting_item_id")
    for name in ("WorkNote", "Highlight", "Priority", "Interview", "EmployerQuestion"):
        definition = schema["$defs"][name]
        del definition["properties"]["line"]
        definition["required"].remove("line")
        definition["properties"]["posting_item_id"] = {"type": "string"}
        definition["required"].append("posting_item_id")
    for field in ("conditions", "relevance"):
        del schema["properties"][field]
        schema["required"].remove(field)
    schema["properties"]["findings"] = {"type": "array", "minItems": len(items), "maxItems": len(items), "items": {"anyOf": [
        {"$ref": "#/$defs/Finding"}, {"$ref": "#/$defs/Relevance"}]}}
    schema["required"].append("findings")
    payload = {
        "systemInstruction": {"parts": [{"text": system + """
프로필 이름·기관·프로젝트 명칭·기간의 원본은 가렸다. 프로젝트 이름을 지어내지 말고 수행 내용으로 설명한다.
employment는 프로필 항목 ID별 계산된 회사 경력 만근 개월 수다. 날짜 대신 이 값을 참고하고, 근거는 프로필에 남은 실제 업무 또는 학력 상태 등의 문구를 인용한다.
공고 평가 findings는 배열이다. posting_items의 각 키를 posting_item_id로 정확히 한 번씩 넣는다. 주요업무는 연결 유형 kind를 사용하고, 지원조건은 verdict, reason, follow_up을 사용한다. 공고 문장이나 지원조건 분류는 쓰지 않는다. insights는 같은 posting_item_id를 참조한다. 프로필 근거는 evidence_index의 evidence_id만 선택한다. 원문은 서버가 연결한다.
posting_items에 나열된 순서로 모든 항목을 먼저 판정하고 그 다음 insights를 작성한다. 유사한 항목도 합치거나 건너뛰지 않는다. 판정 설명과 확인 질문은 각 한 문장으로 간결하게 작성한다.
학교 또는 프로젝트 이름 대신 기술과 실제 업무를 사용하고, 질문을 만들 수 있는 업무와 경험이 있으면 면접 연습 질문에 포함한다."""}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps({**data, "posting_items": {
            key: {"section":item[0], "text":item[2]} for key,item in items.items()},
            "evidence_index": {key: [item, field] for key, (item, field, _) in refs.items()}}, ensure_ascii=False)}]}],
        "generationConfig": {
            "responseMimeType": "application/json", "responseJsonSchema": schema,
            "maxOutputTokens": limit, "candidateCount": 1, "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    return payload, refs, items


def posting_item_id(section, quote):
    return "J" + hashlib.sha256((section+"\0"+quote).encode()).hexdigest()[:16]


def restore_citations(draft, refs, aliases, items):
    try:
        notes = draft["insights"]
        raw_findings = draft.pop("findings")
        if not isinstance(raw_findings, list):
            raise ValidationIssue("posting_id", "findings", "invalid_collection")
        findings = {}
        for entry in raw_findings:
            key = entry.pop("posting_item_id", None) if isinstance(entry, dict) else None
            if not isinstance(key, str) or not re.fullmatch(r"J[0-9a-f]{16}", key):
                raise ValidationIssue("posting_id", "findings", "invalid_posting_id")
            if key in findings:
                raise ValidationIssue("posting_id", "findings", "duplicate_posting_id", key)
            findings[key] = entry
        if set(findings) != set(items):
            missing = ",".join(sorted(set(items) - set(findings))[:5])
            extra = ",".join(sorted(k for k in set(findings) - set(items) if re.fullmatch(r"J[0-9a-f]{16}", k))[:5])
            raise ValidationIssue("posting_id", "findings", "missing_or_extra_posting_ids", f"missing={missing or '-'} extra={extra or '-'}")
        draft["conditions"], draft["relevance"] = [], []
        for key, (section, line, quote) in items.items():
            entry = findings[key]
            duty = section == "주요업무"
            if any(k in entry for k in ("line", "quote")) or (not duty and "kind" in entry):
                raise ValidationIssue("posting_id", "findings", "immutable_posting_field", key)
            entry.update(line=line, quote=quote)
            if not duty:
                entry["kind"] = section
            draft["relevance" if duty else "conditions"].append(entry)
        for collection in notes.values():
            for note in collection:
                key = note.pop("posting_item_id", None)
                note["line"] = items[key][1] if isinstance(key, str) and key in items else -1
        groups = [(g, draft[g]) for g in ("conditions", "relevance")] + [
            ("insights." + g, notes[g]) for g in ("highlights", "priorities", "interview")]
        for group, entries in groups:
            for i, entry in enumerate(entries):
                restored = []
                for j, reference in enumerate(entry["evidence"]):
                    code = reference.get("evidence_id") if isinstance(reference, dict) else None
                    valid = isinstance(code, str) and code in refs
                    if not valid or set(reference) != {"evidence_id"}:
                        safe = code if isinstance(code, str) and re.fullmatch(r"E[0-9]{1,5}", code) else None
                        raise ValidationIssue("profile_id", f"{group}[{i}].evidence[{j}]", "invalid_profile_id", safe)
                    item, field, quote = refs[code]
                    restored.append({"item_id": aliases[item], "field": field, "quote": quote})
                entry["evidence"] = restored
        return DeepDraft.model_validate(draft)
    except ValidationIssue:
        raise
    except ValidationError as exc:
        error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        allowed = {"conditions", "relevance", "insights", "evidence", "line", "kind", "description", "verdict",
                   "reason", "follow_up", "work_notes", "highlights", "priorities", "interview", "employer", "quote",
                   "title", "question", "why", "preparation", "current", "missing", "next_step", "interpretation",
                   "uncertainty", "connection_limit"}
        path = ".".join(str(p) if isinstance(p, int) or p in allowed else "?" for p in error["loc"])
        raise ValidationIssue("schema", path, error["type"]) from None
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValidationIssue("reference_restore", "response", "missing_or_invalid_container") from None


async def generate(model, payload):
    if error := configuration_error(model):
        raise GeminiError(error)
    try:
        async with httpx.AsyncClient(timeout=35, trust_env=False) as client:
            response = await client.post(ENDPOINT + model + ":generateContent",
                                         headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"].strip()}, json=payload)
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status == 429:
            raise GeminiError("Gemini 무료 한도에 도달했습니다. AI Studio에서 한도를 확인하고 나중에 직접 재시도하세요.") from None
        if status in (401, 402, 403, 404):
            raise GeminiError("Gemini 키·프로젝트·모델의 무료 접근이 거부됐습니다. 결제나 다른 모델로 전환하지 않았습니다.") from None
        if status == 400:
            try:
                message = str(exc.response.json().get("error", {}).get("message", "")).lower()
            except (ValueError, AttributeError):
                message = ""
            if "schema" in message and any(word in message for word in ("complex", "too many", "states")):
                raise GeminiError("Gemini가 응답 스키마 복잡도 한도를 초과했다고 응답했습니다. (HTTP 400)") from None
            raise GeminiError("Gemini가 요청 또는 구조화 형식을 거절했습니다. (HTTP 400)") from None
        raise GeminiError("Gemini 서비스의 응답 오류입니다. 자동으로 다시 호출하지 않았습니다.") from None
    except httpx.TimeoutException:
        raise GeminiError("Gemini 응답 시간이 초과됐습니다. 자동으로 다시 호출하지 않았습니다.") from None
    except httpx.RequestError:
        raise GeminiError("Gemini에 연결하지 못했습니다. 네트워크를 확인하세요.") from None
    try:
        data = response.json()
        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise GeminiError("Gemini가 입력을 차단했습니다. 결과를 저장하지 않았습니다.")
        candidates = data.get("candidates") or []
        if not candidates:
            raise GeminiError("Gemini 결과가 비어 있습니다.")
        candidate = candidates[0]
        reason = candidate.get("finishReason")
        if reason == "MAX_TOKENS":
            raise GeminiError("Gemini 출력 한도에 도달했습니다. 잘린 결과는 저장하지 않았습니다.")
        if reason in {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "MODEL_ARMOR"}:
            raise GeminiError("Gemini가 응답을 차단했습니다. 결과를 저장하지 않았습니다.")
        if reason != "STOP":
            raise GeminiError("Gemini 응답이 끝까지 생성되지 않았습니다.")
        body = "".join(p.get("text", "") for p in candidate.get("content", {}).get("parts", []) if not p.get("thought"))
        if not body.strip():
            raise GeminiError("Gemini 응답에 분석 본문이 없습니다.")
        parsed = json.loads(body)
        if isinstance(parsed, dict) and {"findings", "insights"} - parsed.keys():
            raise GeminiError("Gemini 응답에 필수 분석 항목이 누락됐습니다.")
        return parsed
    except (ValueError, TypeError, AttributeError):
        raise GeminiError("Gemini 응답의 JSON 형식이 맞지 않습니다. 결과를 저장하지 않았습니다.") from None
