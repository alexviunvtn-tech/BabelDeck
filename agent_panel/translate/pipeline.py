"""Whole-message translation: mask -> lines -> sentences -> translate -> unmask."""
import re

from . import protect
from .engine import Translator

MAX_CHUNK = 400
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_MD_PREFIX = re.compile(r"[ \t]*(?:#{1,6}|[-*+]|\d+\.|>)[ \t]+")
_WORDS = {"ru": re.compile(r"[А-Яа-яЁё]"), "en": re.compile(r"[A-Za-z]")}


def _placeholder_re() -> re.Pattern:
    return re.compile(re.escape(protect.PLACEHOLDER_FORMAT).replace(r"\{n\}", r"\d+"))


def _has_words(masked: str, src: str) -> bool:
    return bool(_WORDS[src].search(_placeholder_re().sub("", masked)))


def needs_translation(text: str, src: str) -> bool:
    return _has_words(protect.mask(text)[0], src)


def _chunks(sentence: str) -> list[str]:
    out = []
    while len(sentence) > MAX_CHUNK:
        cut = sentence.rfind(" ", 0, MAX_CHUNK)
        cut = cut if cut > 0 else MAX_CHUNK
        out.append(sentence[:cut])
        sentence = sentence[cut:].lstrip()
    return out + [sentence] if sentence else out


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
    # One call per sentence: opus-mt drops sentences when given several at once.
    parts = [tr.translate(c, src, dst) for s in _SENTENCE_END.split(body) for c in _chunks(s)]
    return prefix + lead + " ".join(parts) + trail


def translate_text(tr: Translator, text: str, src: str, dst: str) -> str:
    masked, table = protect.mask(text)
    out = "\n".join(_translate_line(tr, line, table, src, dst) for line in masked.split("\n"))
    return protect.unmask(out, table)
