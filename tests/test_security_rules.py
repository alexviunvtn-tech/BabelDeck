import re
from pathlib import Path

SRC = Path(__file__).parent.parent / "agent_panel"
BANNED = {
    "network socket": r"^\s*(import|from)\s+socket\b",
    "http server": r"http\.server",
    "url fetching": r"urllib\.request",
    "requests library": r"^\s*(import|from)\s+requests\b",
    "shell=True": r"shell\s*=\s*True",
    "skip permissions flag": r"dangerously-skip-permissions",
    "bypass permissions mode": r"bypassPermissions",
    "agent settings file": r"settings\.json",
}


def violations(root: Path) -> list[str]:
    found = []
    for f in sorted(root.rglob("*.py")):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            found += [f"{f.name}:{n}: {rule}" for rule, pat in BANNED.items() if re.search(pat, line)]
    return found


def test_security_rules():
    assert violations(SRC) == []


def test_scanner_catches_violations(tmp_path):
    (tmp_path / "bad.py").write_text("import socket\nsubprocess.run(cmd, shell=True)\nopen('settings.json')\n",
                                     encoding="utf-8")
    assert len(violations(tmp_path)) == 3
