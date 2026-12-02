"""Which models and efforts a thread may pick. Facts behind every choice: Docs/model-effort-probe.md."""
import re
import subprocess
import threading
from dataclasses import dataclass
from typing import Callable

from agent_panel.store import Agent, Store

EFFORTS = ("low", "medium", "high", "xhigh", "max")
CLAUDE_MODELS = ("fable", "opus", "sonnet", "haiku")  # aliases from code.claude.com/docs/en/model-config


@dataclass(frozen=True)
class Choice:
    model: str | None = None  # None = Default: nothing is passed, the agent picks
    effort: str | None = None


@dataclass(frozen=True)
class AgyModel:
    slug: str  # what goes to --model: a family ("gemini-4-neon") or a model without effort levels
    label: str
    efforts: tuple[str, ...]  # empty = this model takes no --effort


_SUFFIX = re.compile(r"^(.+)-(" + "|".join(EFFORTS) + r")$")


def parse_agy_models(output: str) -> list[AgyModel]:
    """`agy models` prints `slug<TAB>label` lines; the effort is the slug's suffix (gemini-4-neon-high)."""
    families: dict[str, tuple[str, list[str]]] = {}
    for line in output.splitlines():
        slug, tab, label = line.strip().partition("\t")
        if not tab or not slug or not label.strip():
            continue
        m = _SUFFIX.match(slug)
        if m is None:
            families.setdefault(slug, (label.strip(), []))
        else:
            family = families.setdefault(m[1], (re.sub(r"\s*\([^)]*\)$", "", label.strip()), []))
            family[1].append(m[2])
    return [AgyModel(slug, label, tuple(e for e in EFFORTS if e in found)) for slug, (label, found) in families.items()]


def agy_efforts(model: str | None, agy: list[AgyModel]) -> tuple[str, ...]:
    """Efforts agy accepts with this --model; a model agy did not list (or no list at all) gets them all."""
    if model is None:  # agy's own default (gemini-4-neon in the probe) is not named in `agy models`
        # shortcut: any effort some listed model has; upgrade if agy ever names its default model
        found = {e for m in agy for e in m.efforts}
        return tuple(e for e in EFFORTS if e in found) if agy else EFFORTS
    return next((m.efforts for m in agy if m.slug == model), EFFORTS)


def _find_agy() -> str:
    from .agy import find_agy  # here, not at the top: agy -> events -> models would be a cycle
    return find_agy()


class AgyCatalog:
    def __init__(self, run=subprocess.run, agy_path: Callable[[], str] = _find_agy):
        self._run, self._agy_path = run, agy_path
        self._models: list[AgyModel] | None = None
        self._lock = threading.Lock()

    def models(self, refresh: bool = False) -> list[AgyModel]:
        """Cached in memory, a failure ([]) too: callers sit on the UI thread. refresh=True asks agy again."""
        if not refresh and self._models is not None:
            return self._models
        with self._lock:
            if self._models is None or refresh:
                try:
                    r = self._run([self._agy_path(), "models"], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    self._models = parse_agy_models(r.stdout) if r.returncode == 0 else []
                except (OSError, subprocess.SubprocessError):
                    self._models = []
            return self._models


def default_choice(store: Store, agent: Agent) -> Choice:
    """Settings → Agents; an empty value is Default."""
    return Choice(store.get_setting(f"{agent}_model", "") or None, store.get_setting(f"{agent}_effort", "") or None)


AGY_CATALOG = AgyCatalog()  # one per app: the startup check fills the cache the threads then use


def fix_choice(agent: Agent, choice: Choice, agy: list[AgyModel]) -> tuple[Choice, str | None]:
    """A saved choice the agent would reject becomes Default, with the reason for the thread."""
    if agent == "claude":  # a model outside CLAUDE_MODELS may be a full name: the SDK accepts it
        if choice.effort is not None and choice.effort not in EFFORTS:
            return Choice(choice.model, None), f"Effort {choice.effort} is not available: using Default."
        return choice, None
    if not agy:  # agy models failed this time: keep the choice rather than drop it
        return choice, None
    if choice.model is not None and all(m.slug != choice.model for m in agy):
        return Choice(), f"Model {choice.model} is no longer available: using Default."
    if choice.effort is not None and choice.effort not in agy_efforts(choice.model, agy):
        where = f" for {choice.model}" if choice.model else ""
        return Choice(choice.model, None), f"Effort {choice.effort} is not available{where}: using Default."
    return choice, None
