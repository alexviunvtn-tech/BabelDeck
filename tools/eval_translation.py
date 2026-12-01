"""Translation engines comparison for the Task 4 gate.

    python tools/eval_translation.py                         # every installed engine
    python tools/eval_translation.py --engines opus,hymt2

Reads tests/fixtures/eval/messages_ru.txt (ru->en) and replies_en.txt (en->ru), items separated by blank lines,
runs them through the real pipeline (translate_text, placeholders ZXQ{n}QXZ) with one engine on both directions
and writes Docs/translation-compare.md. No quality verdicts: Master reads the tables.
"""
import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent_panel.paths import MODELS_DIR  # noqa: E402
from agent_panel.translate.engine import installed_engines  # noqa: E402
from agent_panel.translate.engines import ENGINES, RoutedTranslator, engine_translators  # noqa: E402
from agent_panel.translate.pipeline import translate_text  # noqa: E402
from agent_panel.translate.protect import PlaceholderError  # noqa: E402

EVAL = ROOT / "tests" / "fixtures" / "eval"
REPORT = ROOT / "Docs" / "translation-compare.md"
_SENTENCE_END = re.compile(r"[.!?…]+(?=\s|$)")


def items(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return [b.strip("\n") for b in text.split("\n\n") if b.strip()]


def cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", "<br>")


def run_one(tr, text: str, src: str, dst: str) -> tuple[str, bool, int]:
    t0 = time.perf_counter()
    try:
        out, ok = translate_text(tr, text, src, dst), True
    except PlaceholderError as e:
        out, ok = f"(lost protected text: {', '.join(e.missing)})", False
    return out, ok, round((time.perf_counter() - t0) * 1000)


def lost_sentences(original: str, translation: str) -> int:
    return max(0, len(_SENTENCE_END.findall(original)) - len(_SENTENCE_END.findall(translation)))


def compare(sets, engines: dict[str, RoutedTranslator]) -> str:
    """sets: [(title, texts, src, dst)]; engines: label -> translator. Returns the Markdown report."""
    results, load_ms = {}, {}
    for label, tr in engines.items():
        t0 = time.perf_counter()
        for _, _, s, d in sets:  # first call loads the model: timed apart from the phrases
            tr.translate("Ok." if s == "en" else "Хорошо.", s, d)
        load_ms[label] = round((time.perf_counter() - t0) * 1000)
        results[label] = [[run_one(tr, t, s, d) for t in texts] for _, texts, s, d in sets]
        print(f"{label}: done", flush=True)

    lines = ["# Translation engines comparison", "",
             "Same phrases as `Docs/translation-eval.md`, real pipeline, placeholders `ZXQ{n}QXZ`, CPU.", "",
             "## Summary", "",
             "| Engine | Direction | Placeholders intact | Avg ms | Max ms | Lost sentences |", "|---|---|---|---|---|---|"]
    for label in engines:
        for (title, texts, _, _), rows in zip(sets, results[label]):
            ms = [r[2] for r in rows]
            lost = sum(lost_sentences(o, r[0]) for o, r in zip(texts, rows) if r[1])
            lines.append(f"| {label} | {title} | {sum(r[1] for r in rows)}/{len(rows)} | "
                         f"{round(sum(ms) / max(len(ms), 1))} | {max(ms, default=0)} | {lost} |")
    for i, (title, texts, _, _) in enumerate(sets):
        lines += ["", f"## {title}", "", "| Original | " + " | ".join(engines) + " |",
                  "|---|" + "---|" * len(engines)]
        lines += [f"| {cell(t)} | " + " | ".join(cell(results[label][i][j][0]) for label in engines) + " |"
                  for j, t in enumerate(texts)]
    lines += ["", "## Model load", ""] + [f"- {label}: load (first call) {ms} ms" for label, ms in load_ms.items()]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", help="comma-separated: " + ",".join(ENGINES) + " (default: every installed)")
    args = ap.parse_args(argv)
    installed = installed_engines(MODELS_DIR)
    wanted = args.engines.split(",") if args.engines else installed
    missing = [e for e in wanted if e not in installed]
    if missing:
        sys.exit(f"not installed: {', '.join(missing)} (installed: {', '.join(installed)})")
    sets = [("ru → en", items(EVAL / "messages_ru.txt"), "ru", "en"),
            ("en → ru", items(EVAL / "replies_en.txt"), "en", "ru")]
    engines = {ENGINES[e].label: RoutedTranslator(engine_translators(e, MODELS_DIR)) for e in wanted}
    REPORT.write_text(compare(sets, engines), encoding="utf-8")
    print(f"wrote {REPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
