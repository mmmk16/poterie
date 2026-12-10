from pathlib import Path

from poterie import config


def test_defaults(tmp_path):
    cfg = config.load(env={}, home=tmp_path)

    assert cfg.data_dir == tmp_path / ".poterie"
    assert cfg.llm_url == "http://127.0.0.1:9931"
    assert cfg.memory_limit == 2200
    assert cfg.max_turns == 20
    assert cfg.db_path == cfg.data_dir / "poterie.db"
    assert cfg.memory_path == cfg.data_dir / "memory.md"
    assert cfg.connection_path == cfg.data_dir / "connection.json"


def test_config_file_overrides_defaults(tmp_path):
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text('llm_url = "http://127.0.0.1:1234"\n')

    cfg = config.load(env={}, home=tmp_path)

    assert cfg.llm_url == "http://127.0.0.1:1234"


def test_env_overrides_config_file(tmp_path):
    custom = tmp_path / "elsewhere"
    custom.mkdir()
    (custom / "config.toml").write_text('llm_url = "http://127.0.0.1:1234"\n')
    env = {"POTERIE_HOME": str(custom), "POTERIE_LLM_URL": "http://127.0.0.1:5678"}

    cfg = config.load(env=env, home=Path("/unused"))

    assert cfg.data_dir == custom
    assert cfg.llm_url == "http://127.0.0.1:5678"


def test_limits_can_be_set_in_config_file(tmp_path):
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text("memory_limit = 500\nmax_turns = 5\n")

    cfg = config.load(env={}, home=tmp_path)

    assert (cfg.memory_limit, cfg.max_turns) == (500, 5)


def test_tool_settings_have_defaults(tmp_path):
    cfg = config.load(env={}, home=tmp_path)

    assert cfg.folders == ()
    assert cfg.exec_timeout == 60
    assert cfg.output_limit == 20000


def test_folders_and_tool_limits_come_from_config_file(tmp_path):
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text(
        'folders = ["/work/a", "/work/b"]\nexec_timeout = 5\noutput_limit = 100\n'
    )

    cfg = config.load(env={}, home=tmp_path)

    assert cfg.folders == (Path("/work/a"), Path("/work/b"))
    assert (cfg.exec_timeout, cfg.output_limit) == (5, 100)


def test_home_in_folders_is_expanded(tmp_path):
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text('folders = ["~/work/a"]\n')

    cfg = config.load(env={}, home=tmp_path)

    assert cfg.folders == (Path.home() / "work" / "a",)


def test_allowed_hosts_default_to_none_and_come_from_config_file(tmp_path):
    assert config.load(env={}, home=tmp_path).allowed_hosts == ()
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text('allowed_hosts = ["pypi.org", ".github.com"]\n')

    cfg = config.load(env={}, home=tmp_path)

    assert cfg.allowed_hosts == ("pypi.org", ".github.com")
