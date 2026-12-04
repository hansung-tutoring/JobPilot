import asyncio
import json
import socket
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import posting_fetch as fetch


SOURCE = "https://jobs.example.org/opening"
DESCRIPTION = "".join(f"<p>{n}. 공개 테스트 채용공고에서 확인할 업무와 지원요건입니다.</p>" for n in range(4)) + "<p>Java 사용 경험</p>"
DOCUMENT = '<script type="application/ld+json">' + json.dumps({
    "@graph": [{"@type": "JobPosting", "title": "개발자 채용", "description": DESCRIPTION}]
}) + "</script>"


class ExtractionTests(unittest.TestCase):
    def test_description_and_error_reasons(self):
        body = fetch.extract(DOCUMENT.encode())
        self.assertEqual(body.splitlines()[0], "개발자 채용")
        self.assertEqual(body.splitlines()[-1], "Java 사용 경험")
        cases = [
            (b'<input type="password">', "충분한"), (b'<script src="app.js"></script>', "스크립트"),
            (b'<article><img src="job.png"></article>', "이미지"), (b'<a href="job.pdf"></a>', "PDF"),
            (b'<main>Hiring</main>', "충분한"), ((DOCUMENT + DOCUMENT).encode(), "여러 개"),
        ]
        for markup, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(fetch.FetchError, reason):
                fetch.extract(markup)

    def test_optional_login_form_is_not_an_access_block(self):
        form = b'<form action="/login"><input type="password"></form>'
        self.assertIn("Java 사용 경험", fetch.extract(form + DOCUMENT.encode()))
        for route, code in ((False, "extraction_failed"), (True, "access_blocked")):
            with self.subTest(route=route), self.assertRaises(fetch.FetchError) as caught:
                fetch.extract(form, login_route=route)
            self.assertEqual(caught.exception.code, code)


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, replies, records, source=SOURCE, *, low_level=False):
        """Only the offline transport sees requests; DNS returns controlled numeric endpoints."""
        seen = []
        async def reply(request):
            seen.append((request.url.host, request.headers["host"], request.extensions["sni_hostname"]))
            code, headers, body = replies.pop(0)
            return httpx.Response(code, headers=headers, stream=body if isinstance(body, httpx.AsyncByteStream) else httpx.ByteStream(body))

        client = httpx.AsyncClient
        def offline(**options):
            self.assertFalse(options["trust_env"])
            self.assertFalse(options["follow_redirects"])
            return client(transport=httpx.MockTransport(reply), **options)

        def dns(host, port, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in records[host]]

        self.seen = seen
        with patch.object(asyncio.get_running_loop(), "getaddrinfo", new=AsyncMock(side_effect=dns)), \
             patch("posting_fetch.httpx.AsyncClient", side_effect=offline):
            return await (fetch.get_bytes(fetch.public_url(source)) if low_level else fetch.fetch_posting(source))

    async def test_pinned_connections_and_redirects(self):
        response = await self.request(
            [(302, {"Location":"https://careers.example.org/job"}, b""),
             (200, {"Content-Type":"text/html"}, DOCUMENT.encode())],
            {"jobs.example.org":["1.1.1.1"], "careers.example.org":["8.8.8.8"]})
        self.assertEqual(self.seen, [("1.1.1.1", "jobs.example.org", "jobs.example.org"),
                                    ("8.8.8.8", "careers.example.org", "careers.example.org")])
        self.assertEqual(response["source_url"], "https://careers.example.org/job")
        self.assertIn("Java 사용 경험", response["body"])

    async def test_non_public_destinations_never_reach_transport(self):
        for address in ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "fd00::1", "224.0.0.1"]:
            with self.subTest(address=address), self.assertRaisesRegex(fetch.FetchError, "목적지"):
                await self.request([], {"jobs.example.org":["1.1.1.1", address]})
            self.assertFalse(self.seen)
        with self.assertRaisesRegex(fetch.FetchError, "목적지"):
            await self.request([(302, {"Location":"https://other.example.org/job"}, b"")],
                               {"jobs.example.org":["1.1.1.1"], "other.example.org":["10.0.0.2"]})
        self.assertEqual(len(self.seen), 1)
        for url in ["http://jobs.example.org", "https://localhost/work", "https://127.0.0.1/work",
                    "https://jobs.example.org:444/job", "https://user@jobs.example.org/job"]:
            with self.subTest(url=url), self.assertRaises(fetch.FetchError):
                fetch.public_url(url)

    async def test_response_limits_and_status(self):
        for code, headers, body, reason in [
            (403, {}, b"", "접근"), (200, {"Content-Type":"application/pdf"}, b"", "PDF"),
            (200, {"Content-Type":"text/html"}, b"x" * (fetch.MAX_BYTES + 1), "크기"),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(fetch.FetchError, reason):
                await self.request([(code, headers, body)], {"jobs.example.org":["1.1.1.1"]})
        with self.assertRaisesRegex(fetch.FetchError, "횟수"):
            await self.request([(302, {"Location":"/again"}, b"")] * 4, {"jobs.example.org":["1.1.1.1"]})
        async def slow(_):
            await asyncio.sleep(1)
        with patch.object(fetch, "TOTAL_SECONDS", 0.01), patch.object(fetch, "get_page", side_effect=slow):
            with self.assertRaisesRegex(fetch.FetchError, "시간"):
                await fetch.fetch_posting(SOURCE)

    async def test_stream_stops_at_host_cap_and_closes(self):
        class Stream(httpx.AsyncByteStream):
            seen, closed = 0, False

            async def __aiter__(self):
                for _ in range(4):
                    self.seen += 1
                    yield b"x" * fetch.MAX_BYTES

            async def aclose(self):
                self.closed = True

        for host, chunks in (("www.saramin.co.kr", 3), ("jobs.example.org", 2)):
            source = "https://" + host + "/job"
            stream = Stream()
            with self.assertRaises(fetch.FetchError) as caught:
                await self.request([(200, {"Content-Type": "text/html"}, stream)], {host: ["1.1.1.1"]},
                                   source, low_level=True)
            self.assertEqual(caught.exception.code, "size_limit")
            self.assertEqual(stream.seen, chunks)
            self.assertTrue(stream.closed)

        stream = Stream()
        with self.assertRaises(fetch.FetchError) as caught:
            await self.request([(200, {"Content-Type": "text/html", "Content-Length": str(3 * fetch.MAX_BYTES)}, stream)],
                               {"www.saramin.co.kr": ["1.1.1.1"]}, "https://www.saramin.co.kr/job", low_level=True)
        self.assertEqual((caught.exception.code, stream.seen, stream.closed), ("size_limit", 0, True))

    async def test_transport_and_policy_codes_are_distinct(self):
        for status, expected in ((401, "access_blocked"), (403, "access_blocked"), (429, "rate_limited"), (503, "http_error")):
            with self.assertRaises(fetch.FetchError) as caught:
                await self.request([(status, {}, b"")], {"jobs.example.org": ["1.1.1.1"]})
            self.assertEqual(caught.exception.code, expected)
        with patch.object(fetch, "get_page", new=AsyncMock(side_effect=socket.gaierror)):
            with self.assertRaises(fetch.FetchError) as caught:
                await fetch.fetch_posting(SOURCE)
            self.assertEqual(caught.exception.code, "network_failed")
        self.assertEqual((await fetch.fetch_posting("https://www.saramin.co.kr/job"))["collection_state"], "catalog_only")
        self.assertEqual((await fetch.fetch_posting("https://www.wanted.co.kr/wd/396190"))["collection_state"], "policy_hold")
