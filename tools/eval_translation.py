"""Translation quality report for the Stage 0 gate.

Reads tests/fixtures/eval/messages_ru.txt (ru->en) and replies_en.txt (en->ru),
items separated by blank lines. Tries several placeholder formats and writes
Docs/translation-eval.md: original | translation | placeholders intact | time, ms.
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent_panel.paths import MODELS_DIR  # noqa: E402
from agent_panel.translate import protect  # noqa: E402
from agent_panel.translate.engine import CT2Translator, verify_models  # noqa: E402
from agent_panel.translate.engines import RoutedTranslator  # noqa: E402

EVAL = ROOT / "tests" / "fixtures" / "eval"
REPORT = ROOT / "Docs" / "translation-eval.md"
FORMATS = ["ZXQ{n}QXZ", "[[{n}]]", "XX{n}XX"]


def items(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return [b.strip("\n") for b in text.split("\n\n") if b.strip()]


def run_one(tr, text: str, src: str, dst: str) -> tuple[str, bool, int]:
    masked, table = protect.mask(text)
    t0 = time.perf_counter()
    # line by line, so Markdown structure survives; the real pipeline (Task 1.2) also splits long lines
    out = "\n".join(tr.translate(line, src, dst) if line.strip() else line for line in masked.split("\n"))
    ms = round((time.perf_counter() - t0) * 1000)
    try:
        return protect.unmask(out, table), True, ms
    except protect.PlaceholderError as e:
        return f"{out}  (lost: {', '.join(e.missing)})", False, ms


def cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", "<br>")


def main() -> int:
    verify_models(MODELS_DIR)
    tr = RoutedTranslator({(s, d): CT2Translator(MODELS_DIR / f"opus-mt-{s}-{d}")
                           for s, d in (("ru", "en"), ("en", "ru"))})
    sets = [("ru → en", items(EVAL / "messages_ru.txt"), "ru", "en"),
            ("en → ru", items(EVAL / "replies_en.txt"), "en", "ru")]
    results: dict[str, list] = {}
    for fmt in FORMATS:
        protect.PLACEHOLDER_FORMAT = fmt
        results[fmt] = [(title, [(t, *run_one(tr, t, s, d)) for t in texts]) for title, texts, s, d in sets]

    def score(fmt):
        return sum(ok for _, rows in results[fmt] for _, _, ok, _ in rows)

    total = sum(len(texts) for _, texts, _, _ in sets)
    best = max(FORMATS, key=score)
    lines = ["# Translation eval (opus-mt, CTranslate2 int8, CPU)", "",
             "## Placeholder formats", "", "| Format | Intact | Note |", "|---|---|---|"]
    lines += [f"| `{f}` | {score(f)}/{total} | {'best' if f == best else ''} |" for f in FORMATS]
    for title, rows in results[best]:
        avg = round(sum(r[3] for r in rows) / max(len(rows), 1))
        lines += ["", f"## {title} (format `{best}`, avg {avg} ms)", "",
                  "| Original | Translation | Placeholders intact | Time, ms |", "|---|---|---|---|"]
        lines += [f"| {cell(o)} | {cell(t)} | {'yes' if ok else 'NO'} | {ms} |" for o, t, ok, ms in rows]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {REPORT} (best format {best}: {score(best)}/{total})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
