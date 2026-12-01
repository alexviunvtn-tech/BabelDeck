import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
from eval_translation import compare  # noqa: E402

from agent_panel.translate.engines import RoutedTranslator, engine_translators  # noqa: E402
from conftest import FakeTranslator  # noqa: E402


class Tagged(FakeTranslator):
    def __init__(self, tag, drop=False):
        self.tag, self.drop = tag, drop

    def translate(self, text, src, dst):
        return f"{self.tag} " + (text.split(".")[0] if self.drop else text)


def routed(tr):
    return RoutedTranslator({("ru", "en"): tr, ("en", "ru"): tr})


def test_compare_report_shape():
    sets = [("ru → en", ["Почини `a.py`. Срочно.", "Привет."], "ru", "en"),
            ("en → ru", ["Done. Bye."], "en", "ru")]
    report = compare(sets, {"opus-mt": routed(Tagged("A")), "Hy-MT2 1.8B": routed(Tagged("B", drop=True))})
    assert "| Engine | Direction | Placeholders intact | Avg ms | Max ms | Lost sentences |" in report
    assert "| opus-mt | ru → en | 2/2 |" in report and "| Hy-MT2 1.8B | en → ru | 1/1 |" in report
    assert report.count("| Original | opus-mt | Hy-MT2 1.8B |") == 2  # one table per direction
    assert "A Done. A Bye." in report and "B Done B Bye" in report
    lost = [ln for ln in report.splitlines() if ln.startswith("| Hy-MT2 1.8B | ru → en |")][0]
    assert lost.endswith("| 3 |")  # B drops every sentence end: 2 + 1
    assert "- opus-mt: load (first call) " in report and "- Hy-MT2 1.8B: load (first call) " in report


def test_engine_translators_share_one_llm(tmp_path):
    tr = engine_translators("hymt2", tmp_path)
    assert tr[("ru", "en")] is tr[("en", "ru")] and tr[("ru", "en")].granularity == "line"
    big = engine_translators("tcbig", tmp_path)
    assert big[("en", "ru")]._token == ">>rus<<" and big[("ru", "en")]._token is None
