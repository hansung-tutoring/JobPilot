"""Read bounded hiring documents locally; never execute document content."""
import csv
import hashlib
import io
import re
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, UnidentifiedImageError


MAX_FILE = 8 * 1024 * 1024
MAX_PAGES = 40
PAGE_BATCH = 5
MAX_PIXELS = 12_000_000
MAX_TEXT = 64000


class DocumentError(ValueError):
    pass


class DocumentTimeout(DocumentError):
    pass


def image_format(raw):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if raw.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    return None


def extract_document(name, raw, *, kind=None, url=None, seconds=35, posting_image=False):
    if not raw or len(raw) > MAX_FILE:
        raise DocumentError("문서당 최대 8 MiB를 지원합니다.")
    pdf = raw.startswith(b"%PDF-")
    fmt = image_format(raw)
    if not (pdf or fmt):
        raise DocumentError("PDF, PNG 또는 JPG 파일만 분석할 수 있습니다.")
    deadline = time.monotonic() + seconds

    def run(*args):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DocumentTimeout("문서 처리 시간이 초과되었습니다.")
        try:
            result = subprocess.run(args, capture_output=True, check=True, timeout=remaining,
                                    env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "OMP_THREAD_LIMIT": "1"})
        except subprocess.TimeoutExpired as exc:
            raise DocumentTimeout("문서 처리 시간이 초과되었습니다.") from exc
        except (subprocess.CalledProcessError, OSError) as exc:
            raise DocumentError("문서를 읽지 못했습니다. 암호·파일 상태·처리 시간을 확인하세요.") from exc
        return result.stdout.decode("utf-8", errors="replace")

    def ocr(path):
        data = run("tesseract", str(path), "stdout", "-l", "kor+eng", "--psm", "6", "tsv")
        lines, confidences = {}, []
        for row in csv.DictReader(io.StringIO(data), delimiter="\t", quoting=csv.QUOTE_NONE):
            word = (row.get("text") or "").strip()
            if not word or row.get("level") != "5":
                continue
            try:
                confidence = float(row["conf"])
            except (ValueError, TypeError, KeyError):
                continue
            if confidence >= 0:
                confidences.append(confidence)
            where = tuple(row[k] for k in ("block_num", "par_num", "line_num"))
            # Keep a low-confidence line out of decisive evidence instead of silently correcting it.
            try:
                left, top, width, height = (int(row[k]) for k in ("left", "top", "width", "height"))
                region = (left, top, left + width, top + height)
            except (KeyError, ValueError, TypeError):
                region = None
            lines.setdefault(where, []).append((word, confidence, region))
        if not confidences or sum(confidences) / len(confidences) < 72:
            return "", False, []
        trusted, boxes = [], []
        for words in lines.values():
            if min(conf for _, conf, _ in words) >= 50:
                trusted.append(" ".join(word for word, _, _ in words))
                regions = [region for _, _, region in words if region]
                boxes.append([min(r[0] for r in regions), min(r[1] for r in regions),
                              max(r[2] for r in regions), max(r[3] for r in regions)] if regions else None)
        text = "\n".join(trusted)
        return text, len(trusted) == len(lines), boxes

    def poster(image, work):
        # OCR tall posters at their original text scale; keep boxes in the oriented image coordinate system.
        if image.width < 400 or image.height < 220:
            raise DocumentError("본문 크기 기준보다 작은 이미지입니다.")
        tile_height = max(1100, min(1950, image.width * 2))
        text, regions, complete = [], [], True
        count = (image.height + tile_height - 1) // tile_height
        for first in range(0, min(image.height, 6 * tile_height), tile_height):
            last = min(image.height, first + tile_height)
            top = max(0, first - 42)
            tile = image.crop((0, top, image.width, min(image.height, last + 42)))
            ratio = min(1, 1450 / tile.width)
            if ratio < 1:
                tile = tile.resize((round(tile.width * ratio), round(tile.height * ratio)), Image.Resampling.LANCZOS)
            tile.save(work)
            try:
                portion, ok, boxes = ocr(work)
            except DocumentTimeout:
                return "\n".join(text), regions, False, "이미지 OCR 처리 시간 한도"
            except DocumentError:
                complete = False
                continue
            complete &= ok
            for quote, box in zip(portion.splitlines(), boxes):
                if not box:
                    continue
                x1, y1, x2, y2 = (round(v / ratio) for v in box)
                if first <= top + (y1 + y2) / 2 < last:
                    text.append(quote)
                    regions.append([x1, top + y1, x2, top + y2])
        return "\n".join(text), regions, complete and count <= 6, "이미지 OCR 영역 한도" if count > 6 else None

    pages, page_total, limit_reason = [], 1, None
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        path = root / ("input.pdf" if pdf else "input.img")
        path.write_bytes(raw)
        if pdf:
            meta = run("pdfinfo", str(path))
            count = re.search(r"(?m)^Pages:\s+(\d+)", meta)
            if not count or int(count[1]) < 1:
                raise DocumentError("PDF 페이지 수를 확인하지 못했습니다.")
            page_total = int(count[1])
            if re.search(r"(?m)^Encrypted:\s+yes", meta):
                raise DocumentError("암호화된 PDF는 분석할 수 없습니다.")
            last = min(page_total, MAX_PAGES)
            if last < page_total:
                limit_reason = f"문서당 처리 상한 {MAX_PAGES}쪽"
            remaining_text = MAX_TEXT
            try:
                for first in range(1, last + 1, PAGE_BATCH):
                    end = min(first + PAGE_BATCH - 1, last)
                    batch = run("pdftotext", "-f", str(first), "-l", str(end), "-layout", "-enc", "UTF-8", str(path), "-").split("\f")
                    if len(batch) != end - first + 2 or batch[-1]:
                        # A malformed page delimiter must not shift evidence page numbers.
                        batch = [None] * (end - first + 1)
                    for n, text in zip(range(first, end + 1), batch):
                        if text is None:
                            text = run("pdftotext", "-f", str(n), "-l", str(n), "-layout", "-enc", "UTF-8", str(path), "-")
                        method, complete = "text", True
                        if len(re.findall(r"[가-힣A-Za-z0-9]", text)) < 20 or "\ufffd" in text:
                            method = "ocr"
                            try:
                                run("pdftoppm", "-f", str(n), "-l", str(n), "-scale-to", "2000", "-singlefile",
                                    "-png", str(path), str(root / "page"))
                                text, complete, _ = ocr(root / "page.png")
                            except DocumentTimeout:
                                raise
                            except DocumentError:
                                text, complete = "", False
                        text = text.strip()
                        if len(text) > remaining_text:
                            limit_reason = "문서당 텍스트 한도"
                            remaining_text = 0
                            break
                        remaining_text -= len(text)
                        pages.append({"number": n, "method": method, "complete": complete, "text": text})
                    if remaining_text == 0:
                        limit_reason = "문서당 텍스트 한도"
                        break
            except DocumentTimeout:
                limit_reason = "문서 처리 시간 한도"
        else:
            try:
                with Image.open(path, formats=[fmt]) as image:
                    if image.width * image.height > MAX_PIXELS:
                        raise DocumentError("이미지 해상도 한도를 넘었습니다.")
                    from PIL import ImageOps
                    image = ImageOps.exif_transpose(image)
                    if posting_image:
                        rgba = image.convert("RGBA")
                        canvas = Image.new("RGB", image.size, "white")
                        canvas.paste(rgba, mask=rgba.getchannel("A"))
                        text, regions, complete, limit_reason = poster(canvas, root / "page.png")
                        pages.append({"number": 1, "method": "ocr", "complete": complete, "text": text,
                                      "line_regions": regions, "image_size": list(canvas.size)})
                    else:
                        image.thumbnail((2600, 2600))
                        image.convert("RGB").save(root / "page.png")
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
                raise DocumentError("이미지 형식이 손상됐거나 크기 한도를 넘었습니다.") from exc
            if not posting_image:
                text, complete, _ = ocr(root / "page.png")
                pages.append({"number": 1, "method": "ocr", "complete": complete, "text": text})
    if sum(len(p["text"]) for p in pages) > MAX_TEXT:
        raise DocumentError("문서의 텍스트 수집 한도를 넘었습니다.")
    if sum(len(re.findall(r"[가-힣A-Za-z0-9]", p["text"])) for p in pages) < 20:
        if posting_image and limit_reason == "이미지 OCR 처리 시간 한도":
            raise DocumentTimeout("공고 이미지 판독 시간이 초과되었습니다.")
        raise DocumentError("판독할 수 있는 본문이 부족합니다. 기존 분석은 변경되지 않았습니다.")
    prefix = "\n".join(page["text"] for page in pages)[:500]
    label = kind or ("직무기술서" if re.search(r"직무\s*기술서", name + "\n" + prefix) else "공고문")
    return {"id": hashlib.sha256(raw).hexdigest(), "name": name[:180], "kind": label,
            "format": "pdf" if pdf else "image", "url": url, "pages": pages,
            "page_total": page_total, "limit_reason": limit_reason}
