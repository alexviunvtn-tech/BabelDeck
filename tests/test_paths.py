def test_data_dir_override(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_PANEL_DATA", str(tmp_path / "d"))
    import importlib, agent_panel.paths as p; importlib.reload(p)
    p.ensure_dirs()
    assert p.DATA_DIR == tmp_path / "d" and p.DATA_DIR.is_dir()
    assert (p.APP_ROOT / "pyproject.toml").exists()
