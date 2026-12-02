def test_data_dir_override(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_PANEL_DATA", str(tmp_path / "d"))
    import importlib, agent_panel.paths as p; importlib.reload(p)
    p.ensure_dirs()
    assert p.DATA_DIR == tmp_path / "d" and p.DATA_DIR.is_dir()
    assert (p.APP_ROOT / "pyproject.toml").exists()


def _reload_with_appdata(tmp_path, monkeypatch):
    monkeypatch.delenv("BABELDECK_DATA", raising=False)
    monkeypatch.delenv("AGENT_PANEL_DATA", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import importlib, agent_panel.paths as p; importlib.reload(p)
    return p


def test_babeldeck_data_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BABELDECK_DATA", str(tmp_path / "b"))
    import importlib, agent_panel.paths as p; importlib.reload(p)
    assert p.DATA_DIR == tmp_path / "b"


def test_default_is_babeldeck(tmp_path, monkeypatch):
    assert _reload_with_appdata(tmp_path, monkeypatch).DATA_DIR == tmp_path / "BabelDeck"


def test_legacy_agentpanel_renamed_once(tmp_path, monkeypatch):
    (tmp_path / "AgentPanel").mkdir()
    (tmp_path / "AgentPanel" / "panel.db").write_text("x")
    p = _reload_with_appdata(tmp_path, monkeypatch)
    assert p.DATA_DIR == tmp_path / "BabelDeck"
    assert (tmp_path / "BabelDeck" / "panel.db").read_text() == "x"
    assert not (tmp_path / "AgentPanel").exists()


def test_existing_babeldeck_wins(tmp_path, monkeypatch):
    (tmp_path / "AgentPanel").mkdir()
    (tmp_path / "BabelDeck").mkdir()
    assert _reload_with_appdata(tmp_path, monkeypatch).DATA_DIR == tmp_path / "BabelDeck"
    assert (tmp_path / "AgentPanel").exists()  # never touched when the new folder is already there
