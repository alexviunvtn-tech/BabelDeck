from agent_panel.translate.engines import ENGINES, RoutedTranslator
from conftest import FakeTranslator


class Labeled(FakeTranslator):
    def __init__(self, label, granularity="sentence"):
        self.label, self.granularity = label, granularity

    def translate(self, text, src, dst):
        return f"{self.label}:{text}"


def test_routed_uses_engine_per_direction():
    tr = RoutedTranslator({("ru", "en"): Labeled("A"), ("en", "ru"): Labeled("B", "line")})
    assert tr.translate("x", "ru", "en") == "A:x"
    assert tr.translate("x", "en", "ru") == "B:x"
    assert tr.granularity("ru", "en") == "sentence"
    assert tr.granularity("en", "ru") == "line"


def test_engines_registry():
    assert set(ENGINES) == {"opus", "tcbig", "tgemma4b", "hymt2"}
    assert ENGINES["opus"].dirs[("ru", "en")] == "opus-mt-ru-en"
    assert ENGINES["tcbig"].target_token == {("en", "ru"): ">>rus<<"}
    assert ENGINES["tgemma4b"].kind == "llama"


def test_report_speeds(tmp_path):
    from agent_panel.translate.engines import report_speeds
    (tmp_path / "r.md").write_text("| Engine | Direction | Placeholders intact | Avg ms | Max ms | Lost sentences |\n"
                                   "|---|---|---|---|---|---|\n| opus-mt | ru → en | 8/8 | 269 | 610 | 0 |\n"
                                   "| TranslateGemma 4B | en → ru | 8/8 | 6546 | 8777 | 0 |\n", encoding="utf-8")
    assert report_speeds(tmp_path / "r.md") == {("opus", "ru → en"): 269, ("tgemma4b", "en → ru"): 6546}
    assert report_speeds(tmp_path / "missing.md") == {}
