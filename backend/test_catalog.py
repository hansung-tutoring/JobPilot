import json
import unittest
from unittest.mock import AsyncMock, patch

import alio
from catalog import collect_alio, domestic_location, lever_feed, lever_posting, material_status
from posting_fetch import FetchError, public_url
from posting_sources import assemble, extract_rows, url_source


KEY = "d416be5a-0cd9-4e8e-aac1-17432c72a12d"
BASE = "https://jobs.lever.co/example/" + KEY
PAYLOAD = {
    "id": KEY, "text": "Backend Engineer",
    "hostedUrl": BASE, "applyUrl": BASE + "/apply",
    "categories": {"team": "Backend", "location": "Seoul"},
    "lists": [
        {"text": "Responsibilities", "content": "<li>Maintain API integrations</li>"},
        {"text": "Requirements", "content": "<li>Java experience</li>"},
    ],
}
ALIO_LIST = """<table><thead><tr><th>번호</th><th>채용제목</th><th>기관명</th><th>근무지</th>
<th>고용형태</th><th>마감일</th><th>상태</th></tr></thead><tbody>{}</tbody></table>"""


def notice_row(url, location="부산", state="진행중"):
    return (f'<tr><td>12</td><td><a href="{url}"/>사무직 채용</td><td>공공기관</td>'
            f'<td>{location}</td><td>정규직</td><td>2099.12.18<br>D-1</td><td>{state}</td></tr>')


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_alio_fetches_only_open_domestic_notices_and_tracks_detail_failure(self):
        listing = ALIO_LIST.format("".join((notice_row("/recruitview.do?idx=1"), notice_row("/recruitview.do?idx=2"),
                                            notice_row("/recruitview.do?idx=3", "해외"), notice_row("/recruitview.do?idx=4", state="마감"),
                                            notice_row("https://example.org/recruitview.do?idx=9"))))
        body = "사무직 채용\n회사: 공공기관\n직무분류: 행정\n기관 공고 URL: https://example.org/\n필수조건\n자격증 보유"
        doc = {"source_url": alio.canonical("1"), "body": body, "attachments": [
            {"url": "https://example.org/job.pdf", "name": "job.pdf", "kind": "공고문"}
        ]}
        with patch("catalog.get_bytes", AsyncMock(return_value=(None, listing.encode(), "utf-8"))), \
             patch("catalog.fetch_posting", AsyncMock(side_effect=[doc, FetchError("접근 제한", "access_blocked")])) as get:
            rows = await collect_alio(5)
        self.assertEqual([c.args[0] for c in get.await_args_list], [alio.canonical("1"), alio.canonical("2")])
        self.assertEqual([row[3] for row in rows], ["1", "2"])
        self.assertEqual([material_status(row[11]) for row in rows], ["부분 확보", "기본정보"])
        self.assertEqual((rows[0][9], rows[0][10], rows[0][13]), (alio.canonical("1"), None, []))
        self.assertEqual(rows[1][14]["code"], "access_blocked")
        self.assertIsNone(alio.parse_list("<h1>기관 홈페이지</h1>".encode("utf-8"), "utf-8"))

    async def test_alio_pagination_keeps_partial_results_and_skips_duplicate_id(self):
        attrs = {"title": "공고", "company": "기관", "location": "부산", "deadline": "2099-01-01",
                 "employment": "정규직", "open": True}
        report = {"pages": 0, "errors": []}
        listings = [{"1": attrs}, {"1": attrs, "2": attrs}, FetchError("목록 오류", "network_failed")]
        notices = [(identifier, *([None] * 16)) for identifier in ("one", "two")]
        with patch("catalog.alio_page", AsyncMock(side_effect=listings)) as page, \
             patch("catalog.alio_detail_row", AsyncMock(side_effect=notices)) as detail:
            self.assertEqual(await collect_alio(5, max_pages=4, ongoing_only=False, report=report), notices)
        self.assertEqual([call.args for call in page.await_args_list], [(1, False), (2, False), (3, False)])
        self.assertEqual([call.args[0] for call in detail.await_args_list], ["1", "2"])
        self.assertEqual(report["errors"][0]["code"], "network_failed")

    async def test_alio_can_include_closed_official_rows(self):
        listing = ALIO_LIST.format(notice_row("/recruitview.do?idx=42", state="마감"))
        self.assertEqual(alio.parse_list(listing.encode(), "utf-8"), {})
        self.assertFalse(alio.parse_list(listing.encode(), "utf-8", ongoing_only=False)["42"]["open"])

    def test_structured_body_and_missing_date(self):
        row = lever_posting(PAYLOAD, "example", "Example")
        self.assertEqual(row[3], KEY)
        self.assertEqual(row[7], "Seoul")
        self.assertIsNone(row[8])
        self.assertEqual(material_status(row[-2]), "본문 확보")
        self.assertTrue(row[-1])
        self.assertEqual(material_status(lever_posting(PAYLOAD | {"lists": []}, "example", "Example")[-2]), "기본정보")

    def test_only_verified_korean_work_locations(self):
        self.assertTrue(domestic_location("KR", "Busan"))
        self.assertTrue(domestic_location(None, "Seoul"))
        self.assertFalse(domestic_location("US", "Seoul"))
        self.assertFalse(domestic_location(None, "Remote"))
        self.assertFalse(domestic_location(None, "Tokyo"))

    async def test_bad_posting_is_not_a_successful_full_sync(self):
        get = AsyncMock(return_value=(None, json.dumps([PAYLOAD, PAYLOAD | {"hostedUrl": "https://example.org"}]), None))
        with patch("catalog.get_bytes", get):
            rows, skipped, complete = await lever_feed("example", "Example")
        self.assertEqual(len(rows), 1)
        self.assertEqual(skipped, 1)
        self.assertFalse(complete)
        self.assertEqual(get.call_args.args[0].host, "api.lever.co")
        self.assertTrue(get.call_args.kwargs["json_feed"])

    async def test_no_redirect_or_user_supplied_feed_host(self):
        with patch("catalog.get_bytes", AsyncMock(return_value=(public_url("https://example.org"), None, None))) as get:
            with self.assertRaises(ValueError):
                await lever_feed("https://example.org", "Example")
            get.assert_not_called()
            with self.assertRaises(FetchError):
                await lever_feed("example", "Example")
            self.assertEqual(get.await_count, 1)

    def test_text_revision_conflict_keeps_both_origins(self):
        shared = url_source("Backend Engineer\n마감: 2026-12-09", BASE)
        private = url_source("Backend Engineer\n마감: 2026-12-10", None, "사용자 확인 텍스트") | {
            "id": "private-id", "format": "text"}
        body, report = assemble([shared, private])
        self.assertNotIn("2026-12-10", body)
        self.assertEqual(report["conflicts"][0]["field"], "마감")
        self.assertEqual([r["origin"]["source_id"] for r in report["conflicts"][0]["values"]], ["url", "private-id"])

    def test_role_pdf_knowledge_and_attitude_are_not_duties(self):
        source = {"id": "role", "name": "직무기술서.pdf", "kind": "직무기술서", "format": "pdf", "url": None,
                  "pages": [{"number": 1, "method": "text", "complete": True,
                             "text": "직무수행내용 □ 점검 작업\n□ 고객관리\n□ 필요지식\n설비 기초\n□ 직무수행태도\n협업적 태도"}]}
        groups, _, _ = extract_rows(source)
        self.assertEqual([r["quote"] for r in groups["주요업무"]], ["□ 점검 작업", "□ 고객관리"])
        self.assertEqual(groups["주요업무"][1]["origin"]["line"], 2)

    def test_mixed_roles_do_not_leak_unclassified_or_other_role_requirements(self):
        html = url_source("복합 공고\n## 모집분야\n전산\n회계\n## 필수조건\n구분되지 않은 조건\n[공통 자격요건]\n공통 기준\n[전산]\n전산 조건\n[회계]\n회계 조건", BASE)
        body, report = assemble([html], "전산")
        self.assertIn("전산 조건", body)
        self.assertIn("공통 기준", body)
        self.assertNotIn("회계 조건", body)
        self.assertNotIn("구분되지 않은 조건", body)
        self.assertTrue(report["role_unresolved"])
        self.assertTrue(assemble([html])[1]["role_required"])

    def test_role_document_alone_does_not_establish_eligibility(self):
        doc = {"id": "doc", "name": "업무.pdf", "kind": "직무기술서", "format": "pdf", "url": None,
               "pages": [{"number": 1, "method": "text", "complete": True,
                          "text": "직무기술서\n필수조건\n전산 경력 3년\n주요업무\n자료 관리"}]}
        body, _ = assemble([doc])
        self.assertNotIn("필수조건", body)
        self.assertIn("자료 관리", body)

    def test_numbered_role_ranges_end_the_common_block(self):
        html = url_source(
            "공고\n## 모집분야\n연번01. 전산\n연번02. 회계\n연번03. 시설\n"
            "## 필수조건\n[공통]\n공통 자격\n[(연번1) 전산]\n전산 자격\n"
            "[(연번2~3) 회계 및 시설]\n비전산 자격\n[분류 불명]\n귀속 불명 자격", BASE)
        body, report = assemble([html], "연번01. 전산")
        self.assertIn("공통 자격", body)
        self.assertIn("전산 자격", body)
        self.assertNotIn("비전산 자격", body)
        self.assertNotIn("귀속 불명 자격", body)
        self.assertTrue(report["role_unresolved"])
        self.assertIn("비전산 자격", assemble([html], "연번03. 시설")[0])

    def test_deadline_paragraph_does_not_turn_opening_date_into_conflict(self):
        web = url_source("공고\n마감: 26.12.04 ~ 26.12.18", BASE)
        pdf = {"id": "pdf", "name": "공고문.pdf", "kind": "공고문", "format": "pdf", "url": None,
               "pages": [{"number": 2, "method": "text", "complete": True,
                          "text": "공고\n□ 접수기간 : ’26. 12. 4. ~ ’26. 12. 18.\n18:00\n※ 입사지원은 ’26. 12. 4. 부터 가능합니다."}]}
        _, report = assemble([web, pdf])
        self.assertEqual(report["conflicts"], [])
        groups, _, _ = extract_rows(pdf)
        self.assertEqual([row["origin"]["line"] for row in groups["마감"]], [2, 3])
        self.assertEqual(groups["공고 안내"][0]["origin"]["line"], 4)
