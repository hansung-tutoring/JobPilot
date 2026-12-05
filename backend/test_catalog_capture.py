import io
import subprocess
import unittest
from unittest.mock import AsyncMock, patch

from bs4 import BeautifulSoup
from PIL import Image

from catalog_media import collect_images, download_image, image_url
from catalog_text import classify, html_tokens, role_matrix
from document_input import extract_document
from korean_catalog import saramin_detail
from korean_sync import prepare_capture
from posting_fetch import FetchError
from posting_sources import assemble, extract_rows, reviewed_ocr_text, url_source


class PositionHeadingTests(unittest.TestCase):
    def test_position_headings_separate_core_and_tooling(self):
        self.assertEqual(classify([
            ("이런 업무를 해요 (담당 업무)", True), ("서비스 개발", False),
            ("[기술 환경]", True), ("Kotlin", False),
            ("이런 분들을 찾고 있어요 (지원 자격)", True), ("[경력]", True), ("유관 경력 2년", False),
            ("이런 분이면 더 좋아요 (우대 조건)", True), ("SQL 활용", False),
        ]), [["주요업무", ["서비스 개발"]], ["기술·도구", ["Kotlin"]],
             ["필수조건", ["유관 경력 2년"]], ["우대사항", ["SQL 활용"]]])


class BodyCaptureTests(unittest.TestCase):
    def test_legacy_saramin_table_and_list_and_raw_are_separate(self):
        html = '''<div class="jv_detail"><div class="user_content">
          <p>서비스 운영을 하는 팀입니다.</p>
          <table><tr><td><b>주요업무</b></td><td>검색 API 설계<br>기술 문서 작성</td></tr>
          <tr><td><strong>자격요건</strong></td><td><ul><li>서비스 운영 경험</li></ul></td></tr></table>
          <p>우대</p><p>업무 자동화 경험</p>
          <div class="advertisement">광고의 허위 요건</div><span hidden>숨은 문장</span>
          <img src="/logo.jpg" width="900" height="600"><iframe title="입사지원"></iframe>
        </div></div>'''
        data = saramin_detail(html.encode(), "utf-8", allow_partial=True)
        self.assertEqual(dict(data["sections"]), {"주요업무": ["검색 API 설계", "기술 문서 작성"],
                         "필수조건": ["서비스 운영 경험"], "우대사항": ["업무 자동화 경험"]})
        self.assertIn("팀입니다", data["raw_text"])
        self.assertNotIn("광고의 허위 요건", data["raw_text"])
        self.assertNotIn("숨은 문장", data["raw_text"])
        self.assertEqual(data["images"], [])

    def test_multirole_table_is_not_flattened_into_requirements(self):
        html = '''<div class="jv_detail"><div class="user_content"><table>
          <tr><th>모집분야</th><th>담당업무</th><th>자격요건</th></tr>
          <tr><td>개발</td><td>API 개발</td><td>정보처리기사</td></tr>
          <tr><td>치료</td><td>환자 평가</td><td>작업치료사 면허</td></tr>
        </table></div></div>'''
        root = BeautifulSoup(html, "html.parser").select_one(".user_content")
        self.assertTrue(role_matrix(root))
        data = saramin_detail(html.encode(), "utf-8", allow_partial=True)
        self.assertEqual(data["sections"], [])
        self.assertEqual(data["issue"]["code"], "role_unresolved")
        self.assertIn("작업치료사", data["raw_text"])

    def test_extracts_only_explicit_core_headings(self):
        root = BeautifulSoup("<p>함께 할 업무</p><ul><li>서비스 개발</li></ul><h3>기타 정보</h3><p>회사 역사</p>",
                             "html.parser")
        self.assertEqual(classify(html_tokens(root)), [["주요업무", ["서비스 개발"]]])

    def test_application_opening_hours_do_not_count_as_preferences(self):
        root = BeautifulSoup("<div>우대사항</div><div>앱 개발 경험</div><div>접수기간 및 방법</div><div>잡코리아로 접수</div>",
                             "html.parser")
        self.assertEqual(dict(classify(html_tokens(root)))["우대사항"], ["앱 개발 경험"])


class ImageCaptureTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_exact_jobkorea_image_cdn_redirect_is_followed_once(self):
        initial = image_url("https://i.ifh.cc/example.jpg", "잡코리아")
        target = image_url("https://g.ifh.cc/example.jpg", "잡코리아")
        with patch("catalog_media.get_bytes", new_callable=AsyncMock,
                   side_effect=[(target, None, None), (None, b"image", None)]) as fetch:
            self.assertEqual(await download_image(initial, "잡코리아"), (target, b"image"))
            self.assertEqual(fetch.await_count, 2)
        with patch("catalog_media.get_bytes", new_callable=AsyncMock,
                   return_value=(target.copy_with(path="/else.jpg"), None, None)) as fetch:
            with self.assertRaisesRegex(FetchError, "동일 이미지"):
                await download_image(initial, "잡코리아")
            self.assertEqual(fetch.await_count, 1)

    def test_reviewed_ocr_keeps_only_verified_matching_boxes(self):
        image = {"url": "https://g.ifh.cc/example.jpg", "pages": [{"number":1,"text":"API 연 동 개발\n08 오류",
                 "line_regions":[[4,5,40,50],[4,50,40,70]]}]}
        source = reviewed_ocr_text("## 주요업무\nAPI 연동 개발\nDB 오류", image)
        rows = extract_rows(source)[0]["주요업무"]
        self.assertEqual(rows[0]["origin"]["image_region"], [4,5,40,50])
        self.assertEqual(rows[0]["origin"]["line"],1)
        self.assertFalse(rows[1]["origin"]["ocr"])
        self.assertEqual(rows[1]["origin"]["url"],image["url"])

    async def test_image_allowlist_closed_redirect_and_access_stop(self):
        for url in ("https://private.example/photo.png", "http://pds.saramin.co.kr/photo.png",
                    "https://pds.saramin.co.kr/a.pdf"):
            with self.assertRaises(FetchError):
                image_url(url, "사람인")
        urls = ["https://pds.saramin.co.kr/photo.png", "https://pds.saramin.co.kr/next.png"]
        with patch("catalog_media.get_bytes", new_callable=AsyncMock,
                   side_effect=FetchError("HTTP 403", "access_blocked")) as fetch:
            docs, outcomes, stop = await collect_images("사람인", urls)
        self.assertEqual((docs, stop, fetch.await_count), ([], "access_blocked", 1))
        self.assertEqual(outcomes[0]["url"], urls[0])

    async def test_partial_ocr_does_not_adjudicate_or_discard_raw_html(self):
        doc = {"id": "auto-image:test", "review_only": True, "kind": "URL 공고 이미지", "format": "image",
               "name": "공고 이미지 1", "url": "https://pds.saramin.co.kr/test.png",
               "pages": [{"number": 1, "method": "ocr", "complete": False,
                          "text": "필수조건\n작업치료사 면허", "line_regions": [[1, 1, 2, 2], [1, 3, 2, 4]]}]}
        with patch("korean_sync.collect_images", new_callable=AsyncMock,
                   return_value=([doc], [{"status": "부분 판독"}], None)):
            found, stop = await prepare_capture("사람인", {"tokens": [["구조가 없는 원문입니다", False]], "images": [doc["url"]]})
        self.assertEqual(found["raw_text"], "구조가 없는 원문입니다")
        self.assertEqual((found["issue"]["code"], stop), ("ocr_partial", None))
        body, report = assemble([url_source("## 직무명\n개발자", "https://www.saramin.co.kr/"), doc])
        self.assertNotIn("작업치료사", body)
        self.assertEqual(doc["pages"][0]["line_regions"][1], [1, 3, 2, 4])

    def test_poster_ocr_regions_retain_original_image_coordinates(self):
        blob = io.BytesIO()
        Image.new("RGB", (600, 1600), "white").save(blob, "PNG")
        tsv = ("level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n"
               "5\t1\t1\t1\t30\t75\t250\t20\t95\tVerifiedSourceText0123456789\n")
        with patch("document_input.subprocess.run", return_value=subprocess.CompletedProcess([], 0, tsv.encode(), b"")):
            doc = extract_document("공고 이미지", blob.getvalue(), posting_image=True)
        page = doc["pages"][0]
        self.assertEqual(page["image_size"], [600, 1600])
        self.assertEqual(page["line_regions"], [[30, 75, 280, 95], [30, 1233, 280, 1253]])
