import re
from pathlib import Path

SRC = Path(__file__).parent.parent / "agent_panel"
BANNED = {
    "network socket": r"^\s*(import|from)\s+socket\b",
    "http server": r"http\.server",
    "url fetching": r"urllib\.request",
    "requests library": r"^\s*(import|from)\s+requests\b",
    "httpx library": r"^\s*(import|from)\s+httpx\b",
    "aiohttp library": r"^\s*(import|from)\s+aiohttp\b",
    "http client": r"^\s*(import|from)\s+http\.client\b",
    "urllib3 library": r"^\s*(import|from)\s+urllib3\b",
    "shell=True": r"shell\s*=\s*True",
    "skip permissions flag": r"dangerously-skip-permissions",
    "bypass permissions mode": r"bypassPermissions",
    "agent settings file": r"settings\.json",
    "llama.cpp server": r"llama_cpp\.server",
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


def test_scanner_catches_llama_server(tmp_path):
    (tmp_path / "bad.py").write_text("from llama_cpp.server.app import create_app\n", encoding="utf-8")
    assert violations(tmp_path) == ["bad.py:1: llama.cpp server"]
