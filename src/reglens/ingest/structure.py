"""Split a parsed legal text (Docling Markdown) into structural segments.

Handles the two layouts seen in the corpus:
- EUR-Lex: "Article 28" alone on a line, the article title on the next line; recitals
  "(12) ..." before Article 1; "CHAPTER V" / "Section I" headings; signature
  "Done at ..." followed by footnotes; annexes "ANNEX I".
- BCEAO PDF: "## Article 5 : Identification des personnes physiques" (title inline),
  "TITRE I : ...", "Chapitre premier : ...", signature "Fait à ...".

Pure function, no I/O: tested on small hand-written samples.
"""

from __future__ import annotations

import re

from reglens.ingest.chunk import Segment

_PREFIX = r"^(?:#+\s*)?(?:\*\*)?\s*"
_SUFFIX = r"\s*(?:\*\*)?\s*$"

ARTICLE_RE = re.compile(
    _PREFIX + r"Article\s+(premier|1er|\d+(?:\s?(?:bis|ter|[a-z]))?)"
    r"(?:\s*[:.\-\u2013\u2014]+\s*(?P<title>.*?))?" + _SUFFIX,
    re.IGNORECASE,
)
DIVISION_RE = re.compile(
    _PREFIX + r"(?P<kind>CHAPTER|CHAPITRE|TITLE|TITRE|PART|PARTIE)\s+"
    r"(?P<num>[IVXLC]+|\d+|premier|PREMIER|PRELIMINAIRE|PRÉLIMINAIRE|[Il1]{2,3})"
    r"(?:\s*[:.\-\u2013\u2014]+\s*(?P<title>.*?))?" + _SUFFIX,
    re.IGNORECASE,
)
SECTION_RE = re.compile(
    _PREFIX
    + r"(?:SECTION|Section|Sous-section)\s+(?:[IVXLC]+|\d+)(?:\s*[:.\-\u2013\u2014]+.*)?"
    + _SUFFIX
)
ANNEX_RE = re.compile(
    _PREFIX + r"(?:ANNEX|ANNEXE)(?:\s+(?P<num>[IVXLC]+|\d+))?" + _SUFFIX, re.IGNORECASE
)
RECITAL_RE = re.compile(r"^\(\s*(\d+)\s*\)\s+(.*)$", re.DOTALL)
SIGNATURE_RE = re.compile(r"^(?:Done at|Fait à)\b", re.IGNORECASE)
ADOPTION_RE = re.compile(r"^(?:HAVE ADOPTED|ONT ADOPTÉ|ONT ARRÊTÉ|DECIDE\b)", re.IGNORECASE)

_TABLE_SEP_RE = re.compile(r"^\|[\s\-:|]+\|$")
_FOOTNOTE_LINE_RE = re.compile(r"^\[\(\*?\d+\)\]\(#ntc")
_NOTE_REF_RE = re.compile(r"\[\(\*?\d+\)\]\(#[^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]*)\]\((?:#|https?://)[^)]*\)")
_SPACES_RE = re.compile(r"[ \t]+")
_HEADING_MARK_RE = re.compile(r"^#+\s*")


def clean_line(line: str) -> str:
    """Normalise one Markdown line to plain text; '' means drop it."""
    s = line.strip()
    if not s or s == "<!-- image -->" or _TABLE_SEP_RE.match(s):
        return ""
    if _FOOTNOTE_LINE_RE.match(s):
        return ""
    s = _NOTE_REF_RE.sub("", s)
    s = _LINK_RE.sub(r"\1", s)
    if s.startswith("|") and s.endswith("|"):
        s = " ".join(c.strip() for c in s.strip("|").split("|") if c.strip())
    if s.startswith("- "):
        s = s[2:]
    s = _HEADING_MARK_RE.sub("", s)
    s = s.replace("\\_", "_")
    if set(s) <= set("_ .I"):  # scanner noise such as "I.___ _"
        return ""
    return _SPACES_RE.sub(" ", s).strip()


def _is_title_like(line: str) -> bool:
    """A short line without final punctuation: an article / chapter title."""
    return (
        len(line.split()) <= 20
        and not line.endswith((".", ";", ":", ","))
        and not (line[:1].isdigit() or line.startswith("("))
    )


def _article_label(num: str) -> str:
    num = num.strip()
    if num.lower() in {"premier", "1er"}:
        num = "1"
    return f"Art. {num}"


def _division_label(kind: str, num: str) -> str:
    num = {"Il": "II", "11": "II", "Ill": "III", "lll": "III", "111": "III"}.get(num, num)
    return f"{kind.upper()} {num.upper()}"


def split_articles(markdown: str) -> list[Segment]:
    lines = [c for c in (clean_line(raw) for raw in markdown.splitlines()) if c]

    segments: list[Segment] = []
    label, title, paras = "Preamble", None, []
    chapter: str | None = None
    in_preamble = True
    after_signature = False
    pending = None  # "article" | "division": next title-like line is a title, not body

    def flush() -> None:
        if paras:
            segments.append(Segment(label, title, seg_chapter, tuple(paras)))

    seg_chapter = chapter
    for line in lines:
        if m := ARTICLE_RE.match(line):
            flush()
            label, title, paras = _article_label(m.group(1)), (m.group("title") or None), []
            seg_chapter = chapter
            in_preamble, after_signature = False, False
            pending = None if title else "article"
            continue
        if m := ANNEX_RE.match(line):
            flush()
            num = m.group("num")
            label, title, paras = (f"Annex {num}" if num else "Annex"), None, []
            seg_chapter, after_signature = None, False
            pending = "article"
            continue
        if after_signature:
            continue  # signatures and footnotes after the enacting terms
        if m := DIVISION_RE.match(line):
            chapter = _division_label(m.group("kind"), m.group("num"))
            if m.group("title"):
                chapter = f"{chapter} — {m.group('title')}"
                pending = None
            else:
                pending = "division"
            continue
        if SECTION_RE.match(line):
            pending = "section"
            continue
        if pending and _is_title_like(line):
            if pending == "article":
                title = line
            elif pending == "division":
                chapter = f"{chapter} — {line}"
            pending = None
            continue
        pending = None
        if SIGNATURE_RE.match(line) and not in_preamble:
            paras.append(line)
            after_signature = True
            continue
        if in_preamble:
            if ADOPTION_RE.match(line):
                continue
            if m := RECITAL_RE.match(line):
                flush()
                label, title, paras = f"Recital {m.group(1)}", None, [m.group(2)]
                seg_chapter = None
                continue
        paras.append(line)
    flush()
    return segments


def count_articles(segments: list[Segment]) -> int:
    return len({s.article for s in segments if s.article.startswith("Art. ")})


# --- Internal documents (policies, procedures) ------------------------------------
# They have no "Article N": the unit is the section, i.e. a Markdown heading. The
# section title becomes the citation label ("4. Exit plans"); the enclosing heading
# of a higher level becomes the chapter.

_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_MAX_LABEL_CHARS = 80


def _heading_text(raw: str) -> str:
    text = clean_line(raw).replace("**", "").strip()
    return text[:_MAX_LABEL_CHARS].rstrip()


def split_sections(markdown: str, intro_label: str = "Introduction") -> list[Segment]:
    """One segment per heading; text before the first heading is `intro_label`.

    Labels are unique within a document (a repeated heading gets " (2)", " (3)"...),
    because the label is part of the deterministic chunk ID.
    """
    segments: list[Segment] = []
    used: dict[str, int] = {}
    stack: list[tuple[int, str]] = []  # (level, heading text) of open headings
    label, chapter, paras = intro_label, None, []

    def flush() -> None:
        if not paras:
            return
        n = used.get(label, 0) + 1
        used[label] = n
        unique = label if n == 1 else f"{label} ({n})"
        segments.append(
            Segment(article=unique, title=None, chapter=chapter, paragraphs=tuple(paras))
        )

    for line in markdown.splitlines():
        m = _MD_HEADING_RE.match(line.strip())
        if m:
            text = _heading_text(m.group(2))
            if not text:
                continue
            flush()
            level = len(m.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            chapter = stack[-1][1] if stack else None
            stack.append((level, text))
            label, paras = text, []
            continue
        cleaned = clean_line(line)
        if cleaned:
            paras.append(cleaned)
    flush()
    return segments
