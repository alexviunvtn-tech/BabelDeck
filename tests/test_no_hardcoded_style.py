import re
from pathlib import Path

ROOT = Path(__file__).parent.parent / "agent_panel"
UI = ROOT / "ui"
BANNED = [r"#[0-9a-fA-F]{3,8}\b", r"QColor\(\d", r"\.svg[\"']", r"setFont\(QFont\([\"']", r"QColor\([\"']",
          r"rgb\(", r"setStyleSheet\("]


def test_no_hardcoded_style():
    bad = []
    files = sorted(UI.glob("*.py")) + [ROOT / "app.py"]
    for f in files:
        if f.name == "theme.py":
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            bad += [f"{f.name}:{n}: {line.strip()}" for pat in BANNED if re.search(pat, line)]
    assert bad == []
