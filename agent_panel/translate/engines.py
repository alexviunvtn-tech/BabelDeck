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
