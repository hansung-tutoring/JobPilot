"""Integration checks use a fresh schema inside the configured PostgreSQL DB."""
import os
import json
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
from psycopg import sql

import app
from analysis import AnalysisFailure, analyze, employment_periods, example_analysis, llm_request
from domain import SAMPLE_BODY, SAMPLE_PROFILE, validate_result
from gemini import DEFAULT_MODEL, posting_item_id

GEMINI_TEST_ENV = {"GEMINI_API_KEY": "mock-not-a-real-key", "GEMINI_FREE_TIER_CONFIRMED": "true", "GEMINI_MODEL": DEFAULT_MODEL}


def gemini_completion(draft, prompt, *, bad_ref=False):
    output = json.loads(json.dumps(draft))
    index = {tuple(value): key for key, value in prompt["evidence_index"].items()}
    by_line = {}
    notes = output["insights"]
    for row in output["conditions"] + output["relevance"] + notes["highlights"] + notes["priorities"] + notes["interview"]:
        row["evidence"] = [{"evidence_id": "unknown" if bad_ref else index[(ref["item_id"], ref["field"])]}
                           for ref in row["evidence"]]
    findings = []
    for field in ("conditions", "relevance"):
        for row in output.pop(field):
            section = row.pop("kind") if field == "conditions" else "주요업무"
            item = posting_item_id(section, row.pop("quote"))
            by_line[row.pop("line")] = item
            findings.append(row | {"posting_item_id": item})
    for group in notes.values():
        for note in group:
            note["posting_item_id"] = by_line[note.pop("line")]
    output["findings"] = findings
    return httpx.Response(200, json={"candidates":[{"finishReason":"STOP", "content":{"parts":[{"text":json.dumps(output)}]}}]})


def mock_deep(body, profile, as_of):
    base = example_analysis(body, profile, as_of).model_dump(mode="json")
    base["insights"] = {key: [] for key in ("work_notes", "highlights", "priorities", "interview", "employer")}
    rows = base["relevance"]
    if not rows:
        return base
    work = rows[0]
    line, evidence = work["line"], work["evidence"]
    base["insights"]["work_notes"] = [dict(line=line, interpretation="API를 호출하는 쪽과 요청·응답 계약을 맞추는 작업일 수 있습니다.",
                                          uncertainty="트래픽 규모와 장애 대응 담당 범위는 원문에서 확인되지 않습니다.",
                                          connection_limit="개발 인용에서 API 운영 또는 장애 당직까지 확인되지는 않습니다.")]
    if evidence:
        base["insights"]["highlights"] = [dict(line=line, evidence=evidence, title="Spring Boot 채용 API 구현",
                                              why="공고의 Java 기반 API 개발과 직접 연결됩니다.",
                                              missing="채용 API에서 구현한 엔드포인트 하나와 실패 응답을 검증한 방법을 덧붙이세요.")]
        base["insights"]["interview"] = [dict(line=line, evidence=evidence, question="채용 API의 오류 응답 규칙은 어떻게 결정했나요?",
                                             why="API 명세를 실제 구현과 연결한 방법을 설명할 수 있습니다.",
                                             preparation="구현한 엔드포인트에서 정상 응답과 입력 오류 응답의 차이를 확인하세요.")]
    else:
        base["insights"]["priorities"] = [dict(line=line, evidence=[], kind="경험 유무 확인",
                                               current="API를 직접 구현한 기록을 확인하지 못했습니다.",
                                               missing="어떤 API의 구현을 맡았는지 확인할 기록이 없습니다.",
                                               next_step="작성한 API가 있다면 엔드포인트와 담당 범위를 추가하세요.")]
    return base


class EvidenceTests(unittest.TestCase):
    def test_distinct_months_and_unresolved_dates(self):
        fields = [{"입사 연월":"2025-01", "퇴사 연월":"2025-03"},
                  {"입사 연월":"2025-02", "재직 여부":"재직 중"}, {"입사 연월":"2026"}]
        items = [{"id":str(i), "category":"경력", "fields":f} for i, f in enumerate(fields)]
        result = employment_periods(items, date(2025, 5, 16))
        self.assertEqual(result["distinct_calendar_months"], 5)
        self.assertEqual(result["unknown_ids"], ["2"])

    def test_evidence_and_summary(self):
        draft = example_analysis(SAMPLE_BODY, SAMPLE_PROFILE)
        result = validate_result(draft, SAMPLE_BODY, SAMPLE_PROFILE)
        self.assertEqual(result["counts"], {"충족": 1, "미충족": 1, "확인 필요": 1})
        self.assertEqual([r["verdict"] for r in result["conditions"]], ["충족", "확인 필요", "미충족"])
        self.assertEqual(result["summary"], "확인 필요한 필수조건 존재")
        self.assertEqual(sum(result["counts"].values()), len(result["conditions"]))
        draft.conditions.pop(1)
        self.assertEqual(validate_result(draft, SAMPLE_BODY, SAMPLE_PROFILE)["summary"], "추출된 필수조건 모두 충족")
        draft.conditions[-1].kind = "필수조건"
        self.assertEqual(validate_result(draft, SAMPLE_BODY, SAMPLE_PROFILE)["summary"], "필수조건 중 미충족 존재")

    def test_reject_invented_and_misplaced_evidence(self):
        for change in ["quote", "line", "item", "field", "profile_quote", "missing"]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                draft = example_analysis(SAMPLE_BODY, SAMPLE_PROFILE)
                row = draft.conditions[0]
                if change == "quote":
                    row.quote = "원문에 없는 문장"
                elif change == "line":
                    row.line = 1
                elif change == "item":
                    row.evidence[0].item_id = str(uuid4())
                elif change == "field":
                    row.evidence[0].field = "사용 기간"
                elif change == "profile_quote":
                    row.evidence[0].quote = "SQL"
                else:
                    row.evidence.clear()
                validate_result(draft, SAMPLE_BODY, SAMPLE_PROFILE)


class ModelContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_findings_schema_size_does_not_grow_with_posting_items(self):
        row = dict(mode="llm", model=DEFAULT_MODEL, as_of=date(2026, 11, 21), body=SAMPLE_BODY, profile=SAMPLE_PROFILE)
        small = llm_request(row)[0]["generationConfig"]["responseJsonSchema"]
        larger = row | {"body": SAMPLE_BODY + "\n## 주요업무\n" + "\n".join(f"서비스 {i} 운영" for i in range(35))}
        large = llm_request(larger)[0]["generationConfig"]["responseJsonSchema"]
        for key in ("minItems", "maxItems"):
            self.assertGreater(large["properties"]["findings"].pop(key), small["properties"]["findings"].pop(key))
        self.assertEqual(small, large)

    async def test_structured_completion_and_invalid_citation(self):
        row = dict(mode="llm", model=DEFAULT_MODEL, as_of=date(2026, 11, 21),
                   body=SAMPLE_BODY, profile=SAMPLE_PROFILE)
        sent = [item | {"id":f"P{i:02}"} for i,item in enumerate(SAMPLE_PROFILE,1)]
        sent[0] = sent[0] | {"fields":{k:v for k,v in sent[0]["fields"].items() if k != "사용 기간"}}
        draft = mock_deep(SAMPLE_BODY, sent, row["as_of"])
        bad_ref = False

        def respond(request):
            payload = json.loads(request.content)
            self.assertEqual(payload["generationConfig"]["responseMimeType"], "application/json")
            self.assertNotIn("tools", payload)
            data = json.loads(payload["contents"][0]["parts"][0]["text"])
            self.assertEqual(data["profile"], sent)
            self.assertEqual(data["posting_lines"], [[i, text] for i, text in enumerate(SAMPLE_BODY.splitlines(), 1)])
            self.assertEqual(data["targets"], {"필수조건": [5, 6], "우대사항": [8], "주요업무": [3]})
            return gemini_completion(draft, data, bad_ref=bad_ref)

        client_type = httpx.AsyncClient
        def mock_client(**kwargs):
            return client_type(transport=httpx.MockTransport(respond), **kwargs)

        with patch.dict(os.environ, GEMINI_TEST_ENV), patch("gemini.httpx.AsyncClient", side_effect=mock_client):
            result = await analyze(row)
            self.assertEqual(result["counts"]["충족"], 1)
            self.assertEqual(result["insights"]["highlights"][0]["ref"], "T01")
            self.assertEqual(result["insights"]["highlights"][0]["evidence"][0]["item_id"], SAMPLE_PROFILE[0]["id"])
            bad_ref = True
            with self.assertRaisesRegex(AnalysisFailure, r"stage=profile_id path=conditions\[0\].evidence\[0\]"):
                await analyze(row)

    async def test_unlinked_insight_is_omitted_without_changing_supported_interview(self):
        row = dict(mode="llm", model=DEFAULT_MODEL, as_of=date(2026, 11, 21), body=SAMPLE_BODY, profile=SAMPLE_PROFILE)
        payload, _, _, _ = llm_request(row)
        data = json.loads(payload["contents"][0]["parts"][0]["text"])
        draft = mock_deep(SAMPLE_BODY, data["profile"], row["as_of"])
        unrelated = draft["insights"]["highlights"][0]
        unrelated["evidence"] = [{"item_id": "P02", "field": "숙련도·경험 설명", "quote": "초급"}]
        reply = gemini_completion(draft, data)
        client_type = httpx.AsyncClient
        with patch.dict(os.environ, GEMINI_TEST_ENV), patch("gemini.httpx.AsyncClient", side_effect=lambda **kw:
                client_type(transport=httpx.MockTransport(lambda _: reply), **kw)), self.assertLogs("uvicorn.error", "WARNING") as logs:
            result = await analyze(row)
        self.assertIn("evidence_not_linked_to_row", logs.output[0])
        self.assertEqual(result["insights"]["highlights"], [])
        self.assertEqual(len(result["insights"]["interview"]), 1)
        self.assertEqual(result["relevance"][0]["kind"], "연결 경험")

    async def test_model_condition_without_evidence_is_unknown_and_does_not_erase_other_findings(self):
        row = dict(mode="llm", model=DEFAULT_MODEL, as_of=date(2026, 11, 21), body=SAMPLE_BODY, profile=SAMPLE_PROFILE)
        payload, _, _, _ = llm_request(row)
        data = json.loads(payload["contents"][0]["parts"][0]["text"])
        draft = mock_deep(SAMPLE_BODY, data["profile"], row["as_of"])
        draft["conditions"][1].update(verdict="미충족", evidence=[], follow_up="")
        reply = gemini_completion(draft, data)
        client_type = httpx.AsyncClient
        with patch.dict(os.environ, GEMINI_TEST_ENV), patch("gemini.httpx.AsyncClient", side_effect=lambda **kw:
                client_type(transport=httpx.MockTransport(lambda _: reply), **kw)):
            result = await analyze(row)
        self.assertEqual([c["verdict"] for c in result["conditions"]], ["충족","확인 필요","미충족"])
        self.assertEqual(result["conditions"][1]["evidence"], [])
        self.assertTrue(result["conditions"][1]["follow_up"])
        self.assertEqual(len(result["insights"]["interview"]), 1)

    async def test_oversize_and_incomplete_model_response_do_not_fall_back(self):
        row = dict(mode="llm", model=DEFAULT_MODEL, as_of=date(2026, 12, 4), body=SAMPLE_BODY, profile=SAMPLE_PROFILE)
        with self.assertRaisesRegex(AnalysisFailure, "전송하지 않았습니다"):
            llm_request(row | {"body": SAMPLE_BODY + "\n## 공고 안내\n" + "가" * 40000})
        client_type = httpx.AsyncClient
        for response, expected in [(httpx.Response(200, json={"candidates":[{"finishReason":"MAX_TOKENS"}]}), "출력 한도"),
                                   (httpx.Response(429), "무료 한도"), (httpx.Response(402), "무료 접근"),
                                   (httpx.Response(200, json={"promptFeedback":{"blockReason":"SAFETY"}}), "입력을 차단")]:
            transport = httpx.MockTransport(lambda _: response)
            with patch.dict(os.environ, GEMINI_TEST_ENV), patch("gemini.httpx.AsyncClient", side_effect=lambda **kw: client_type(
                    transport=transport, **kw)) as client, patch("analysis.example_analysis") as fallback:
                with self.assertRaisesRegex(AnalysisFailure, expected):
                    await analyze(row)
                client.assert_called_once()
                fallback.assert_not_called()

    def test_payload_excludes_identifiers(self):
        profile = SAMPLE_PROFILE + [{"id":"private-record", "category":"경력", "fields":{
            "회사명":"Private Enterprise", "입사 연월":"2022-01", "퇴사 연월":"2025-12",
            "담당 업무와 성과":"Private Enterprise에서 API를 개발했습니다. 개인 연락처: private@example.org"}}]
        row = dict(mode="llm", model=DEFAULT_MODEL, as_of=date(2026, 12, 4), body=SAMPLE_BODY, profile=profile)
        payload, _, _, _ = llm_request(row)
        prompt = payload["contents"][0]["parts"][0]["text"]
        for value in ("Private Enterprise","private@example.org","2022-01","private-record"):
            self.assertNotIn(value, prompt)
        self.assertEqual(json.loads(prompt)["employment"]["P03"], 46)


class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "test_" + uuid4().hex
        with app.db() as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        cls.env = patch.dict(os.environ, {"PGOPTIONS": "-c search_path=" + cls.schema, "APP_ENV": "local", "GEMINI_API_KEY": "", "GEMINI_FREE_TIER_CONFIRMED": "false"})
        cls.env.start()
        # Boot the current app on a v1 database containing an actual saved result.
        cls.legacy_id = uuid4()
        old_posting = uuid4()
        previous = validate_result(example_analysis(SAMPLE_BODY, SAMPLE_PROFILE), SAMPLE_BODY, SAMPLE_PROFILE)
        with app.db() as conn:
            migration = Path(__file__).with_name("migrations") / "001_initial.sql"
            conn.execute(migration.read_text())
            conn.execute("CREATE TABLE migrations(name text PRIMARY KEY)")
            conn.execute("INSERT INTO migrations VALUES (%s)", (migration.name,))
            conn.execute("INSERT INTO users VALUES (%s,'이전 사용자')", (app.LOCAL_USER,))
            conn.execute("INSERT INTO postings(id,owner,body,digest) VALUES (%s,%s,%s,%s)",
                         (old_posting, app.LOCAL_USER, SAMPLE_BODY, app.digest(SAMPLE_BODY)))
            conn.execute("""INSERT INTO analyses(id,owner,posting_id,body,profile,as_of,mode,model,fingerprint,status,result)
                            VALUES (%s,%s,%s,%s,%s,current_date,'example','example-v1','legacy','done',%s)""",
                         (cls.legacy_id, app.LOCAL_USER, old_posting, SAMPLE_BODY,
                          app.Jsonb(SAMPLE_PROFILE), app.Jsonb(previous)))
        cls.client = TestClient(app.api)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.env.stop()
        with app.db() as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))

    def wait_for(self, aid, status):
        for _ in range(75):
            row = self.client.get("/analyses/" + aid).json()
            if row["status"] == status:
                return row
            time.sleep(0.08)
        self.fail(f"Expected {status}, got {row['status']}")

    def test_single_mocked_ai_request_persists_insights_and_keeps_modes_separate(self):
        c = self.client
        with app.db() as conn:
            before = conn.execute("SELECT items FROM profiles WHERE owner=%s", (app.LOCAL_USER,)).fetchone()
        c.put("/profile", json={"items": SAMPLE_PROFILE})
        pid = c.post("/postings", json={"body": SAMPLE_BODY}).json()["id"]
        request = {"posting_id": pid, "mode": "llm"}
        try:
            self.assertEqual(c.post("/analyses", json=request).status_code, 409)
            responses = []
            def complete(outbound):
                prompt = json.loads(json.loads(outbound.content)["contents"][0]["parts"][0]["text"])
                self.assertEqual([i["id"] for i in prompt["profile"]], ["P01","P02"])
                responses.append(outbound.url.host)
                body = "\n".join(line for _, line in prompt["posting_lines"])
                draft = mock_deep(body, prompt["profile"], date.fromisoformat(prompt["as_of"]))
                return gemini_completion(draft, prompt)
            client_type = httpx.AsyncClient
            with patch.dict(os.environ, GEMINI_TEST_ENV), patch("gemini.httpx.AsyncClient",
                    side_effect=lambda **kw: client_type(transport=httpx.MockTransport(complete), **kw)):
                aid = c.post("/analyses", json=request).json()["id"]
                saved = self.wait_for(aid, "done")
                self.assertEqual(saved["mode"], "llm")
                self.assertEqual(saved["result"]["insights"]["highlights"][0]["ref"], "T01")
                self.assertEqual(c.get("/analyses/" + aid).json(), saved)
                self.assertEqual(responses, ["generativelanguage.googleapis.com"])
        finally:
            c.put("/profile", json={"items": before["items"] if before else []})

    def test_persist_retry_and_snapshot(self):
        c = self.client
        self.assertEqual(c.post("/postings", json={"body":" \n "}).status_code, 422)
        self.assertEqual(c.post("/postings", json={"body":"가"*20001}).status_code, 422)
        pid = c.post("/postings", json={"body":SAMPLE_BODY}).json()["id"]
        request = {"posting_id":pid, "mode":"example"}
        without_profile = self.wait_for(c.post("/analyses", json=request).json()["id"], "done")
        self.assertEqual(without_profile["profile"], [])
        self.assertEqual(without_profile["result"]["match"]["hold"], "프로필 근거 없음")
        self.assertIsNone(without_profile["result"]["match"]["percent"])
        self.assertEqual(c.put("/profile", json={"items":SAMPLE_PROFILE}).status_code, 200)
        self.assertEqual(c.get("/workspace").json()["items"], SAMPLE_PROFILE)
        with patch("app.analyze", side_effect=AnalysisFailure("검증 실패")):
            aid = c.post("/analyses", json=request).json()["id"]
            failed = self.wait_for(aid, "failed")
            self.assertIsNone(failed["result"])
        self.assertEqual(c.post("/analyses", json=request).json()["id"], aid)
        self.assertEqual(c.post(f"/analyses/{aid}/retry").json()["id"], aid)
        saved = self.wait_for(aid, "done")
        self.assertEqual(saved["attempts"], 2)
        self.assertEqual(saved["result"]["counts"]["확인 필요"], 1)
        c.put("/profile", json={"items":[]})
        self.assertEqual(c.get("/analyses/" + aid).json(), saved | {"profile_changed": True})
        self.assertTrue(any(h["id"] == aid for h in c.get("/workspace").json()["history"]))
        self.assertEqual((saved["method"], saved["source_url"]), ("paste", None))
        c.put("/profile", json={"items": SAMPLE_PROFILE})
        # Identical text from two places must retain distinct, immutable attribution.
        source = "https://careers.example.org/opening"
        new_pid = c.post("/postings", json={"body": SAMPLE_BODY, "source_url": source, "method":"url_edited"}).json()["id"]
        self.assertNotEqual(pid, new_pid)
        new_id = c.post("/analyses", json={**request, "posting_id":new_pid}).json()["id"]
        self.assertNotEqual(aid, new_id)
        imported = self.wait_for(new_id, "done")
        self.assertEqual((imported["method"], imported["source_url"], imported["body"]), ("url_edited", source, SAMPLE_BODY))
        self.assertEqual(c.get("/analyses/" + aid).json(), saved)
        with patch.dict(os.environ, {"APP_ENV":"production"}):
            self.assertEqual(c.get("/workspace").status_code, 403)
            self.assertEqual(c.get("/analyses/" + aid).status_code, 403)

    def test_v1_record_after_upgrade(self):
        row = self.client.get(f"/analyses/{self.legacy_id}").json()
        self.assertEqual((row["status"], row["method"], row["source_url"]), ("done", "paste", None))
        self.assertEqual(row["body"], SAMPLE_BODY)
        self.assertEqual(row["result"]["counts"], {"충족":1, "미충족":1, "확인 필요":1})

    def test_url_one_step_dedup_and_policy(self):
        c = self.client
        before = len(c.get("/workspace").json()["history"])
        jobkorea = ("https://www.jobkorea.co.kr/Recruit/GI_Read/50352489?Oem_Code=C1"
                    "&logpath=1&stext=%EC%95%88%EB%93%9C%EB%A1%9C%EC%9D%B4%EB%93%9C&listno=6&sc=630")
        blocked = [
            ("https://www.wanted.co.kr/wd/396190", "원티드", "integration_required"),
            ("https://m.saramin.co.kr/zf_user/jobs", "사람인", "catalog_only"),
            ("https://jobkorea.co.kr.example.org/posting", "기타", "unsupported_source"),
        ]
        with patch("posting_fetch.get_page", side_effect=AssertionError("unexpected request")):
            for url, label, code in blocked:
                result = c.post("/analyses/from-url", json={"url": url}).json()
                self.assertIsNone(result["id"])
                detail = c.get("/catalog/" + result["catalog_id"]).json()
                self.assertEqual((detail["source_url"], detail["platform"]), (url, label))
                self.assertFalse(detail["can_analyze_body"])
            self.assertEqual(c.post("/analyses/from-url", json={"url": "https://127.0.0.1/job"}).status_code, 422)
        self.assertEqual(len(c.get("/workspace").json()["history"]), before)
        c.put("/profile", json={"items": []})
        source = "https://jobs.lever.co/test/one-step"
        with patch("posting_fetch.get_page", return_value=(None, SAMPLE_BODY)):
            first = c.post("/analyses/from-url", json={"url": source}).json()["id"]
            again = c.post("/analyses/from-url", json={"url": source}).json()["id"]
        self.assertEqual(first, again)
        row = self.wait_for(first, "done")
        self.assertEqual((row["mode"], row["body"], row["source_url"], row["profile"]), ("example", SAMPLE_BODY, source, []))
        self.assertEqual(len(c.get("/workspace").json()["history"]), before + 1)
        posting = c.post("/postings", json={"body": SAMPLE_BODY, "source_url": jobkorea,
                                          "method": "url_edited", "original_body": ""}).json()
        manual = c.post("/analyses", json={"posting_id": posting["id"], "mode": "example"}).json()["id"]
        saved = self.wait_for(manual, "done")
        self.assertEqual((saved["platform"], saved["source_url"], saved["source_manual"]), ("잡코리아", jobkorea, True))
        history = c.get("/workspace").json()["history"]
        self.assertEqual(next(h["platform"] for h in history if h["id"] == manual), "잡코리아")

    def test_direct_jobkorea_uses_one_detail_and_keeps_identity_for_supplement(self):
        c = self.client
        c.put("/profile", json={"items": SAMPLE_PROFILE})
        url = "https://www.jobkorea.co.kr/Recruit/GI_Read/98987654"

        async def unavailable(limit, keyword, *, detail_id):
            self.assertEqual((limit, keyword, detail_id), (1, "", "98987654"))
            yield {"type": "issue", "code": "iframe_missing", "reason": "공고 프레임 미확보"}

        before = len(c.get("/workspace").json()["history"])
        with patch("app.korean_sync.jobkorea_events", unavailable):
            original = c.post("/analyses/from-url", json={"url": url, "mode": "llm"}).json()
            repeated = c.post("/analyses/from-url", json={"url": url + "?logpath=1"}).json()
        self.assertIsNone(original["id"])
        self.assertEqual(original, repeated)
        self.assertEqual(len(c.get("/workspace").json()["history"]), before)
        cid = original["catalog_id"]
        self.assertEqual(c.get("/catalog/" + cid).json()["collection_issue"]["code"], "iframe_missing")
        draft = {"catalog_id": cid, "preview_only": True, "text": SAMPLE_BODY}
        self.assertTrue(c.post("/analyses/documents", json=draft).json().get("confirmation"))
        preview = c.post("/analyses/documents", json=draft | {"confirm_unverified": True})
        self.assertIsNotNone(preview.json().get("preview"), preview.status_code)
        result = c.post("/analyses/documents", json={"catalog_id": cid, "use_saved_draft": True}).json()
        saved = self.wait_for(result["id"], "done")
        self.assertEqual((saved["catalog_id"], saved["source_url"]), (cid, url))

    def test_revision_preserves_original_and_rejects_failed_document(self):
        from document_input import DocumentError
        from test_posting_sources import document

        c = self.client
        c.put("/profile", json={"items": SAMPLE_PROFILE})
        url = "https://jobs.lever.co/test/revision"
        with patch("posting_fetch.get_page", return_value=(None, "전산 채용\n공고번호: 2026-8\n필수조건\nJava 사용 경험")):
            baseline = c.post("/analyses/from-url", json={"url": url}).json()["id"]
        old = self.wait_for(baseline, "done")
        c.put("/profile", json={"items": []})
        request = {"parent_id": baseline, "documents": [{"name": "직무기술서.pdf", "content": "YWJj"}]}
        with patch("app.extract_document", side_effect=DocumentError("OCR 실패")):
            self.assertEqual(c.post("/analyses/documents", json=request).status_code, 422)
        self.assertEqual(c.get("/analyses/" + baseline).json(), old | {"profile_changed": True})
        pdf = document("전산 채용\n공고번호: 2026-8\n주요업무\nJava API 개발", "직무기술서",
                       identifier=app.hashlib.sha256(b"abc").hexdigest())
        with patch("app.extract_document", return_value=pdf):
            revision = c.post("/analyses/documents", json=request).json()["id"]
            self.assertEqual(c.post("/analyses/documents", json=request).json()["id"], revision)
            new = self.wait_for(revision, "done")
            self.assertEqual(c.post("/analyses/documents", json={**request, "parent_id": revision}).json()["id"], revision)
        self.assertEqual(new["parent_id"], baseline)
        self.assertEqual(new["profile"], old["profile"])
        self.assertIn("Java API 개발", new["changes"]["added"])
        self.assertEqual(c.get("/analyses/" + baseline).json(), old | {"profile_changed": True})


if __name__ == "__main__":
    unittest.main()
