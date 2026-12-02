"""Hide code and markup from the translator behind numbered placeholders."""
import re

PLACEHOLDER_FORMAT = "ZXQ{n}QXZ"  # opus-mt kept it 16/16 in Docs/translation-eval.md; "[[{n}]]" only 4/16

_CYRILLIC = re.compile(r"[А-Яа-яЁё]")

# One alternation, scanned left to right: a span taken by an earlier match (a code block)
# is never re-matched by a later rule, and placeholders are never matched again.
# Text that already looks like a placeholder is protected first, so it cannot collide with one.
_RULES = r"""
  | (?P<block>```.*?```)
  | (?P<inline>`[^`\n]+`)
  | (?P<url>\b(?:https?|ftp|file)://[^\s<>`]*[^\s<>`.,;:!?)'"])
  | (?P<winpath>\b[A-Za-z]:[\\/](?:[^\s\\/:]+(?:\ [^\s\\/:А-Яа-яЁё]+)*[\\/])*[^\s\\/:]*[^\s\\/:.,;:!?)'"])
  | (?P<slash>^[ \t]*(?:@[A-Za-z]+[ \t]+)?/[\w:-]+(?![\w./]))
  | (?P<unixpath>(?<![\w/.~])(?:(?:\.{1,2}|~)/[\w.\-]+(?:/[\w.\-]+)*|/[\w.\-]+(?:/[\w.\-]+)+)/?)
  | (?P<mdprefix>^[ \t]*(?:\#{1,6}|[-*+]|\d+\.|>)[ \t]+)
  | (?P<dotted>\b\w+(?:(?:\.|::)\w+)+(?:\(\))?)
  | (?P<ident>\b(?:[A-Za-z]\w*_\w*|_\w+|[a-z]+[A-Z]\w*|[A-Z][a-z0-9]+[A-Z]\w*)(?:\(\))?)
  | (?P<flag>(?<![\w-])--?[A-Za-z][\w-]*)
  | (?P<latin>\b[A-Za-z][A-Za-z0-9'+\#-]*)
"""


def placeholder_re() -> re.Pattern:
    return re.compile(re.escape(PLACEHOLDER_FORMAT).replace(r"\{n\}", r"\d+"))


def _pattern() -> re.Pattern:
    # built per call: PLACEHOLDER_FORMAT may be switched (tools/eval_translation.py does)
    return re.compile(f"(?P<literal>{placeholder_re().pattern})" + _RULES,
                      re.VERBOSE | re.DOTALL | re.MULTILINE | re.ASCII)


class PlaceholderError(Exception):
    def __init__(self, missing: list[str]):
        super().__init__(f"placeholders lost or duplicated: {missing}")
        self.missing = missing


def _line_has_cyrillic(text: str, pos: int) -> bool:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return bool(_CYRILLIC.search(text, start, end if end != -1 else len(text)))


def mask(text: str) -> tuple[str, dict[str, str]]:
    table: dict[str, str] = {}

    def repl(m: re.Match) -> str:
        # Latin words are hidden only inside Russian lines; in English text they are the text itself.
        if m.lastgroup == "latin" and not _line_has_cyrillic(text, m.start()):
            return m.group()
        key = PLACEHOLDER_FORMAT.format(n=len(table))
        table[key] = m.group()
        return key

    return _pattern().sub(repl, text), table


def unmask(text: str, table: dict[str, str]) -> str:
    bad = [k for k in table if text.count(k) != 1]
    if bad:
        raise PlaceholderError(bad)
    # one pass: an original that looks like a placeholder is never replaced again
    return placeholder_re().sub(lambda m: table.get(m.group(), m.group()), text)
