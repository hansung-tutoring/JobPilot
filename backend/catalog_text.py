"""Conservative section recognition for public job-body HTML and OCR lines."""
import re

from bs4 import NavigableString, Tag

from sections import HEADINGS, key


EXTRA = {
    "주요업무": ("업무", "담당 업무", "수행 업무", "맡게 될 업무", "함께 할 업무", "함께할 업무",
               "하실 일", "이런 일을 해요", "이런 일을 합니다", "이런 업무를 해요", "하실 업무"),
    "필수조건": ("지원 요건", "지원 조건", "필수", "필수 사항", "필수 조건", "지원 자격 및 요건",
               "이런 분들을 찾고 있어요", "이런 분을 찾습니다", "이런 분을 찾고 있어요", "이런 분과 함께하고 싶어요"),
    "우대사항": ("우대", "이런 분이면 더 좋아요", "이런 분이라면 더 좋아요"),
    "소개": ("우리는 이런 조직이에요", "조직 소개", "포지션 소개", "직무 소개", "기업 소개", "채용 배경"),
    "복리후생": ("복지 및 혜택", "복지·혜택", "복지"),
    "공고 안내": ("유의사항", "채용 안내", "지원 안내", "기타사항", "문의", "지원 방법", "전형 안내", "포지션 및 자격요건",
                "접수기간 및 방법", "접수기간·방법", "접수 방법", "모집분야 및 전형개요"),
    "기술·도구": ("스킬", "핵심역량", "기술 환경"),
}
LABELS = HEADINGS | {key(alias): name for name, aliases in EXTRA.items() for alias in aliases}
CORE = {"주요업무", "필수조건", "우대사항"}
MARKERS = re.compile(r"^[\s\[【(<#■□▣◆◇▶▷○●◎•ㆍ▪︎★☆\-]+|[\s\]】)>:：.!?。]+$")
DECO = re.compile(r"(?:^|[\s_/.-])(?:logo|banner|icon|badge|button|btn|advert|tracking|spacer|footer|header|top)(?:$|[\s_/.-])|로고|광고|지원\s*버튼", re.I)
BLOCKS = {"p", "div", "section", "article", "header", "footer", "li", "td", "th", "dt", "dd", "tr", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"}
SKIP = {"script", "style", "template", "form", "button", "nav", "noscript", "svg", "img", "iframe", "map", "area"}
SKIP_CLASSES = {"advertisement", "advertising", "ad-banner", "apply-button", "quick-apply", "blind"}


def label(value):
    suffix = re.search(r"\s+\((담당\s*업무|지원\s*자격|우대\s*조건)\)\s*$", value)
    if suffix:
        return {"담당업무": "주요업무", "지원자격": "필수조건", "우대조건": "우대사항"}[key(suffix[1])]
    normalized = key(MARKERS.sub("", value.strip()).rstrip("：: "))
    return LABELS.get(normalized) or ("주요업무" if re.fullmatch(
        r"함께(?:이런|다음과같은)(?:문제|일|업무)(?:를|을)?(?:풀어나갈|해나갈|담당할)(?:거예요|예정이에요|예정입니다)",
        normalized) else None)


def visible(node):
    return (not node.has_attr("hidden") and node.get("aria-hidden") != "true"
            and not SKIP_CLASSES.intersection(node.get("class", []))
            and not re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", node.get("style", ""), re.I))


def html_tokens(root):
    tokens = []

    def walk(node):
        if node.name in SKIP or not visible(node):
            return
        if node.name == "tr":
            cells = node.find_all(["th", "td"], recursive=False)
            if len(cells) >= 2 and label(cells[0].get_text(" ", strip=True)):
                tokens.append([cells[0].get_text(" ", strip=True), True])
                for cell in cells[1:]:
                    walk(cell)
                return
        buffer = []
        boundary = (node.name in {"h1", "h2", "h3", "h4", "h5", "h6", "th", "dt"}
                    or any(c in {"heading", "info-block__title"} for c in node.get("class", [])))

        def flush():
            if value := " ".join("".join(buffer).split()):
                tokens.append([value, boundary])
            buffer.clear()

        def inline(child):
            if isinstance(child, NavigableString):
                buffer.append(str(child))
            elif isinstance(child, Tag) and child.name not in SKIP and visible(child):
                if child.name in BLOCKS or any(n.name in BLOCKS for n in child.descendants if isinstance(n, Tag)):
                    flush()
                    walk(child)
                elif child.name == "br":
                    flush()
                else:
                    for item in child.children:
                        inline(item)

        for child in node.children:
            inline(child)
        flush()

    walk(root)
    return tokens


def classify(tokens):
    blocks, section = [], None
    for text, boundary in tokens:
        text = " ".join(text.split())
        if re.fullmatch(r"(?:입사\s*)?지원하기|지도보기|자세히\s*보기", text):
            continue
        if section == "필수조건" and re.fullmatch(r"\[(?:경력|기술\s*역량|업무\s*역량)\]", text):
            continue
        name = label(text)
        if name:
            section = name
            blocks.append([section, []])
        elif boundary:
            section = None
        elif section and text:
            blocks[-1][1].append(text)
    return [[name, rows] for name, rows in blocks if rows]


def role_matrix(root):
    # Once roles occupy different rows of the same conditions table, never join the cells into one requirement list.
    for tr in root.find_all("tr"):
        cells = tr.find_all(["td", "th"], recursive=False)
        header = {label(n.get_text(" ", strip=True)) for n in cells}
        # Require separate role and conditions headers (a layout table is not a role matrix).
        tagged = any(key(n.get_text(" ", strip=True)) in {"모집분야", "채용분야", "직무", "모집직무"} for n in cells)
        if len(cells) >= 2 and tagged and header & CORE and tr.find_next_sibling("tr"):
            return True
    return False
