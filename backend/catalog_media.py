"""Decode bounded public posting images; only a verified image CDN move can redirect."""
import asyncio
import re
from urllib.parse import urljoin

import httpx

from catalog_text import DECO, visible
from document_input import DocumentError, DocumentTimeout, extract_document, image_format
from posting_fetch import FetchError, get_bytes, public_url


HOSTS = {
    "사람인": {"pds.saramin.co.kr", "www.saraminimage.co.kr", "www.saramin.co.kr"},
    "잡코리아": {"file1.jobkorea.co.kr", "file2.jobkorea.co.kr", "imgraph.jobkorea.co.kr",
             "www.jobkorea.co.kr", "i.ifh.cc", "g.ifh.cc", "static.welaaa.co.kr"},
}
IMAGE_PATH = re.compile(r"\.(?:png|jpe?g)$", re.I)
MAX_IMAGES = 2


async def download_image(url, platform):
    target, raw, _ = await get_bytes(url, image=True)
    if target:
        target = image_url(str(target), platform)
        if (platform, url.host, target.host) != ("잡코리아", "i.ifh.cc", "g.ifh.cc") or target.path != url.path or target.query != url.query:
            raise FetchError("확인된 동일 이미지 경로가 아니어서 이동하지 않았습니다.", "image_redirect")
        # The second request repeats public DNS, pinned HTTPS and image response checks.
        redirect, raw, _ = await get_bytes(target, image=True)
        if redirect:
            raise FetchError("공고 이미지가 한 번 넘게 이동했습니다.", "image_redirect")
        return target, raw
    return url, raw


def image_url(value, platform):
    if not isinstance(value, str):
        raise FetchError("본문 이미지 주소를 확인하지 못했습니다.", "image_source_unverified")
    url = public_url(value)
    if url.host not in HOSTS[platform] or not IMAGE_PATH.search(url.path):
        raise FetchError("허용된 공개 이미지 형식·출처가 아닙니다.", "image_source_unverified")
    return url


def saramin_images(root):
    result = {}
    for node in root.select("img[src]"):
        attributes = [node.get("src", ""), node.get("alt", ""), node.get("id", ""), *node.get("class", [])]
        if (node.has_attr("usemap") or any(not visible(p) for p in (node, *node.parents) if p.name)
                or DECO.search(" ".join(attributes))):
            continue
        dims = []
        for name in ("width", "height"):
            style = re.search(rf"(?:^|;)\s*{name}\s*:\s*(\d+)px", node.get("style", ""), re.I)
            match = re.fullmatch(r"(\d+)(?:px)?", node.get(name, "")) or style
            dims.append(int(match[1]) if match else None)
        if (dims[0] is not None and dims[0] < 400) or (dims[1] is not None and dims[1] < 220):
            continue
        url = urljoin("https://www.saramin.co.kr/", node["src"])
        if IMAGE_PATH.search(url.split("?")[0]):
            result.setdefault(url, None)
    return list(result)


async def collect_images(platform, candidates):
    unique = list(dict.fromkeys(v for v in candidates if isinstance(v, str)))
    outcomes, documents, stop = [], [], None
    start = asyncio.get_running_loop().time()
    for index, candidate in enumerate(unique, 1):
        if index > MAX_IMAGES:
            outcomes.append({"status": "미확보", "code": "image_limit", "count": len(unique) - MAX_IMAGES})
            break
        # Do not persist or show unvalidated image URLs.
        outcome = {"status": "미확보", "number": index}
        remaining = 26 - (asyncio.get_running_loop().time() - start)
        try:
            url = image_url(candidate, platform)
            outcome["url"] = str(url)
            if remaining < 2:
                raise TimeoutError
            async with asyncio.timeout(min(6, remaining - 1)):
                target, raw = await download_image(url, platform)
            if target != url:
                outcome["resolved_url"] = str(target)
            if not image_format(raw):
                raise FetchError("이미지 바이트 형식을 확인하지 못했습니다.", "image_format")
            remaining = 26 - (asyncio.get_running_loop().time() - start)
            document = await asyncio.to_thread(extract_document, f"공고 이미지 {index}", raw,
                                               kind="URL 공고 이미지", url=str(target), seconds=min(19, remaining),
                                               posting_image=True)
            identifier = "auto-image:" + document["id"]
            if any(d["id"] == identifier for d in documents):
                continue
            documents.append(document | {"id": identifier, "review_only": True})
            outcome["status"] = "판독" if not document["limit_reason"] and all(p["complete"] for p in document["pages"]) else "부분 판독"
        except FetchError as exc:
            outcome["code"] = exc.code
            if exc.code in {"access_blocked", "rate_limited"}:
                stop = exc.code
        except (TimeoutError, httpx.TimeoutException, DocumentTimeout):
            outcome["code"] = "image_timeout"
        except (OSError, httpx.HTTPError):
            outcome["code"] = "image_network_failed"
        except DocumentError:
            outcome["code"] = "ocr_unreadable"
        outcomes.append(outcome)
        if stop:
            break
    return documents, outcomes, stop
