import subprocess
import unittest
from unittest.mock import patch

from document_input import extract_document


class LongPDFTests(unittest.TestCase):
    def pdf(self, total, *, timeout_at=None):
        batches = []

        def run(args, **_):
            if args[0] == "pdfinfo":
                return subprocess.CompletedProcess(args, 0, f"Pages: {total}\n".encode())
            first, last = int(args[args.index("-f") + 1]), int(args[args.index("-l") + 1])
            batches.append((first, last))
            if first == timeout_at:
                raise subprocess.TimeoutExpired(args, 30)
            content = "".join(f"Page {n} contains the original hiring document text.\f" for n in range(first, last + 1))
            return subprocess.CompletedProcess(args, 0, content.encode())

        with patch("document_input.subprocess.run", side_effect=run):
            return extract_document("notice.pdf", b"%PDF-test"), batches

    def test_reads_seventeen_pages_in_bounded_batches(self):
        doc, calls = self.pdf(17)
        self.assertEqual(calls, [(1, 5), (6, 10), (11, 15), (16, 17)])
        self.assertEqual([p["number"] for p in doc["pages"]], list(range(1, 18)))
        self.assertIn("Page 17", doc["pages"][-1]["text"])
        self.assertEqual((doc["page_total"], doc["limit_reason"]), (17, None))

    def test_document_limit_and_timeout_preserve_processed_pages(self):
        doc, _ = self.pdf(45)
        self.assertEqual((doc["page_total"], doc["pages"][-1]["number"]), (45, 40))
        self.assertTrue(doc["limit_reason"])
        doc, _ = self.pdf(17, timeout_at=11)
        self.assertEqual((doc["page_total"], doc["pages"][-1]["number"]), (17, 10))
        self.assertIn("시간", doc["limit_reason"])
