"""Whole-message translation: mask -> lines -> sentences -> translate -> unmask."""
import re

from . import protect
from .engine import Translator

MAX_CHUNK = 400
MAX_LINE_CHUNK = 1500  # LLM engines take a whole line, cut at sentence ends up to this size
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_MD_PREFIX = re.compile(r"[ \t]*(?:#{1,6}|[-*+]|\d+\.|>)[ \t]+")
_WORDS = {"ru": re.compile(r"[А-Яа-яЁё]"), "en": re.compile(r"[A-Za-z]")}


def _placeholder_re() -> re.Pattern:
    return protect.placeholder_re()


def _has_words(masked: str, src: str) -> bool:
    return bool(_WORDS[src].search(_placeholder_re().sub("", masked)))


def needs_translation(text: str, src: str) -> bool:
    return _has_words(protect.mask(text)[0], src)


def _chunks(sentence: str, limit: int = MAX_CHUNK) -> list[str]:
    out = []
    while len(sentence) > limit:
        cut = sentence.rfind(" ", 0, limit)
        cut = cut if cut > 0 else limit
        out.append(sentence[:cut])
        sentence = sentence[cut:].lstrip()
    return out + [sentence] if sentence else out


def _line_chunks(body: str) -> list[str]:
    """Whole sentences packed into pieces of at most MAX_LINE_CHUNK characters."""
    out, cur = [], ""
    for c in (c for s in _SENTENCE_END.split(body) for c in _chunks(s, MAX_LINE_CHUNK)):
        if cur and len(cur) + 1 + len(c) > MAX_LINE_CHUNK:
            out.append(cur)
            cur = c
        else:
            cur = f"{cur} {c}" if cur else c
    return out + [cur] if cur else out


def _granularity(tr: Translator, src: str, dst: str) -> str:
    g = getattr(tr, "granularity", None)
    return (g(src, dst) if callable(g) else g) or "sentence"


def _translate_line(tr: Translator, line: str, table: dict, src: str, dst: str) -> str:
    if not _has_words(line, src):
        return line
    # A Markdown prefix (its own placeholder at line start) stays outside the translator.
    prefix = ""
    m = _placeholder_re().match(line)
    if m and _MD_PREFIX.fullmatch(table.get(m.group(), "")):
        prefix, line = m.group(), line[m.end():]
    body = line.strip()
    lead, trail = line[: len(line) - len(line.lstrip())], line[len(line.rstrip()):]
    if _granularity(tr, src, dst) == "line":
        pieces = _line_chunks(body)
    else:  # one call per sentence: opus-mt drops sentences when given several at once
        pieces = [c for s in _SENTENCE_END.split(body) for c in _chunks(s)]
    parts = [tr.translate(c, src, dst) for c in pieces]
    return prefix + lead + " ".join(parts) + trail


def translate_text(tr: Translator, text: str, src: str, dst: str) -> str:
    masked, table = protect.mask(text)
    out = "\n".join(_translate_line(tr, line, table, src, dst) for line in masked.split("\n"))
    return protect.unmask(out, table)
