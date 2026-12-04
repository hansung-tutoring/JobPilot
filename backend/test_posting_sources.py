import unittest

from document_input import DocumentError, extract_document
from posting_fetch import FetchError, download_number, public_url
from posting_sources import assemble, compatibility, deadline, url_source
from sections import entries, index_sections


SCREENSHOT = """보훈병원 기간제 채용
회사: 테스트 공단
공고번호: 2026-A
마감: 2026. 12. 7. ~ 12. 18.
응시자격
[공통 자격요건]
인사규정에 정한 결격사유에 해당하지 않는 자
성별, 학력 및 전공: 제한 없음
※단, 공고마감일 기준 정년(60세)에 도달한 자는 지원 불가
[필수 자격요건]
기간제 보건직(작업치료사): (필수1) 공고일 기준 작업치료사 면허증 소지자
기간제 기술직(전산담당): (필수1) 공고일 기준 정보처리산업기사 이상 자격증 소지자
※ 자세한 내용은 채용공고문 확인
우대사항
장애인 대상 면접 가점
"""


def document(text, kind="공고문", *, identifier="pdf", official=False):
    return {"id": identifier, "name": kind + ".pdf", "kind": kind, "format": "pdf", "url": None,
            "official_correction": official,
            "pages": [{"number": 1, "method": "text", "complete": True, "text": text}]}


class PostingSourceTests(unittest.TestCase):
    def test_shared_vs_selected_requirements_from_screenshot(self):
        source = url_source(SCREENSHOT, None)
        shared, unresolved = assemble([source])
        self.assertTrue(unresolved["role_required"])
        self.assertNotIn("면허증", shared)
        role = "기간제 기술직(전산담당)"
        body, meta = assemble([source], role)
        rows = [r["quote"] for r in entries(index_sections(body), "필수조건")]
        self.assertEqual(len(rows), 3)
        self.assertTrue(any("공고일 기준 정보처리산업기사 이상" in r for r in rows))
        self.assertTrue(any("※단" in r for r in rows))
        self.assertFalse(any("작업치료사" in r for r in rows))
        self.assertEqual(meta["role"], role)

    def test_other_round_and_conflicting_dates_are_not_overwritten(self):
        source = url_source(SCREENSHOT, None)
        other = document(SCREENSHOT.replace("2026-A", "2026-B"))
        self.assertEqual(compatibility(source, other), "different")
        same = document(SCREENSHOT.replace("12. 18.", "12. 21."))
        self.assertEqual(compatibility(source, same), "verified")
        body, meta = assemble([source, same])
        self.assertNotIn("마감", index_sections(body))
        self.assertEqual(len(meta["conflicts"][0]["values"]), 2)
        self.assertEqual(deadline("26.07.22 ~ 26.08.05"), "2026-08-05")
        same["official_correction"] = True
        same["url"] = "https://www.alio.go.kr/download/download.json?fileNo=123"
        body, meta = assemble([source, same])
        self.assertFalse(meta["conflicts"])
        self.assertIn("12. 21.", index_sections(body)["마감"][0]["quote"])

    def test_same_condition_has_one_row_and_multiple_provenances(self):
        source = url_source("전산 채용\n필수조건\nJava 사용 경험", None)
        pdf = document("전산 채용\n지원자격\n• Java 사용 경험\n주요업무\nAPI 운영")
        body, meta = assemble([source, pdf])
        row, = entries(index_sections(body), "필수조건")
        self.assertEqual([v["page"] for v in meta["origins"][str(row["line"])]], [None, 1])

    def test_upload_rejects_unrecognized_bytes(self):
        with self.assertRaises(DocumentError):
            extract_document("fake.pdf", b"<html></html>")

    def test_conflicting_requirement_threshold_is_not_counted_twice(self):
        source = url_source("전산 채용\n필수조건\n보안 경력 3년 이상", None)
        pdf = document("전산 채용\n필수조건\n보안 경력 5년 이상")
        body, meta = assemble([source, pdf])
        self.assertFalse(entries(index_sections(body), "필수조건"))
        self.assertEqual(meta["conflicts"][0]["field"], "필수조건")

    def test_attachment_allowlist_is_file_scoped(self):
        self.assertEqual(download_number(public_url("https://www.alio.go.kr/download/download.json?fileNo=123")), "123")
        for bad in ("https://alio.go.kr.example.org/download/download.json?fileNo=1",
                    "https://alio.go.kr/download/download.json?fileNo=1&fileNo=2",
                    "https://alio.go.kr/recruitview.do?fileNo=1"):
            with self.assertRaises(FetchError):
                download_number(public_url(bad))
