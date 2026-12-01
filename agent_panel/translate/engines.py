"""Translation engines: registry and per-direction routing."""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .engine import CT2Translator, Granularity, Lang, Translator


@dataclass(frozen=True)
class EngineSpec:
    id: str
    label: str
    kind: Literal["ct2", "llama"]
    dirs: dict[tuple[Lang, Lang], str]  # direction -> folder or .gguf inside models/
    target_token: dict[tuple[Lang, Lang], str] = field(default_factory=dict)


LLAMA_RUNTIME = "llama-cpp-b12651"  # official llama.cpp DLLs in models/ (tools/convert_models.py)
_TGEMMA = "translategemma-4b-it-Q4_K_M.gguf"
_HYMT2 = "Hy-MT2-1.8B-Q8_0.gguf"
ENGINES: dict[str, EngineSpec] = {e.id: e for e in [
    EngineSpec("opus", "opus-mt", "ct2", {("ru", "en"): "opus-mt-ru-en", ("en", "ru"): "opus-mt-en-ru"}),
    EngineSpec("tcbig", "opus-mt tc-big", "ct2",
               {("ru", "en"): "opus-mt-tc-big-zle-en", ("en", "ru"): "opus-mt-tc-big-en-zle"},
               {("en", "ru"): ">>rus<<"}),
    EngineSpec("tgemma4b", "TranslateGemma 4B", "llama", {("ru", "en"): _TGEMMA, ("en", "ru"): _TGEMMA}),
    EngineSpec("hymt2", "Hy-MT2 1.8B", "llama", {("ru", "en"): _HYMT2, ("en", "ru"): _HYMT2}),
]}


DEFAULT_ROUTES: dict[tuple[Lang, Lang], str] = {("ru", "en"): "tgemma4b", ("en", "ru"): "tgemma4b"}  # Master, Task 4
SETTING_KEYS: dict[tuple[Lang, Lang], str] = {("ru", "en"): "engine_ru_en", ("en", "ru"): "engine_en_ru"}


def direction(pair: tuple[Lang, Lang]) -> str:
    return f"{pair[0]} → {pair[1]}"


def chosen_engine(store, pair: tuple[Lang, Lang]) -> str:
    engine_id = store.get_setting(SETTING_KEYS[pair], DEFAULT_ROUTES[pair])
    return engine_id if engine_id in ENGINES else DEFAULT_ROUTES[pair]


class RoutedTranslator:
    """Sends each direction to its own engine."""

    def __init__(self, routes: dict[tuple[Lang, Lang], Translator]):
        self.routes = routes

    def translate(self, text: str, src: Lang, dst: Lang) -> str:
        return self.routes[(src, dst)].translate(text, src, dst)

    def granularity(self, src: Lang, dst: Lang) -> Granularity:
        return getattr(self.routes[(src, dst)], "granularity", "sentence")


def engine_translators(engine_id: str, models_dir: Path) -> dict[tuple[Lang, Lang], Translator]:
    """Lazy translators of one engine for both directions; an LLM engine shares one model for both."""
    spec = ENGINES[engine_id]
    if spec.kind == "ct2":
        return {pair: CT2Translator(models_dir / d, spec.target_token.get(pair)) for pair, d in spec.dirs.items()}
    from .llm import LlamaTranslator

    shared: dict[str, LlamaTranslator] = {}
    style = "translategemma" if engine_id == "tgemma4b" else "hymt2"
    return {pair: shared.setdefault(f, LlamaTranslator(models_dir / f, style)) for pair, f in spec.dirs.items()}


def make_translator(store, models_dir: Path, installed: list[str] | None = None, built: dict | None = None
                    ) -> tuple["RoutedTranslator", list[str]]:
    """Engine per direction from Settings (else DEFAULT_ROUTES); a missing one falls back to opus-mt with a
    warning. Models load on the first translation. RuntimeError when even opus-mt is missing.
    `built` (engine id -> translators) is kept between rebuilds: an engine still chosen keeps its loaded model,
    engines no longer chosen are dropped so their memory is freed."""
    from .engine import engine_problem

    def ok(engine_id: str) -> bool:
        return engine_id in installed if installed is not None else engine_problem(models_dir, engine_id) is None

    built = {} if built is None else built
    routes, warnings = {}, []
    for pair in SETTING_KEYS:
        engine_id = chosen_engine(store, pair)
        if not ok(engine_id):
            if engine_id == "opus" or not ok("opus"):
                raise RuntimeError(f"No translator installed for {direction(pair)}")
            label = ENGINES[engine_id].label
            warnings.append(f"Engine {label} is not installed for {direction(pair)}: using opus-mt.")
            engine_id = "opus"
        if engine_id not in built:
            built[engine_id] = engine_translators(engine_id, models_dir)
        routes[pair] = built[engine_id][pair]
    for engine_id in [e for e in built if all(built[e][pair] is not routes[pair] for pair in routes)]:
        del built[engine_id]
    return RoutedTranslator(routes), warnings


def report_speeds(report: Path) -> dict[tuple[str, str], int]:
    """(engine id, "ru → en") -> average ms per phrase, from the summary of Docs/translation-compare.md."""
    by_label = {e.label: e.id for e in ENGINES.values()}
    try:
        lines = report.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    out = {}
    for line in lines:
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) == 6 and cells[0] in by_label and cells[3].isdigit():
            out[(by_label[cells[0]], cells[1])] = int(cells[3])
    return out
