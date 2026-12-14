import pytest
from pathlib import Path

from poterie import config


def test_defaults(tmp_path):
    cfg = config.load(env={}, home=tmp_path)

    assert cfg.data_dir == tmp_path / ".poterie"
    assert cfg.llm_url == "http://127.0.0.1:9931"
    assert cfg.memory_limit == 2200
    assert cfg.max_turns == 20
    assert cfg.db_path == cfg.data_dir / "poterie.db"
    assert cfg.memory_path("default") == cfg.data_dir / "memory.md"  # 以前からの置き場のまま
    assert cfg.memory_path("resume") == cfg.data_dir / "projects" / "resume" / "memory.md"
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

    assert cfg.projects[0].folders == ()
    assert cfg.exec_timeout == 60
    assert cfg.output_limit == 20000


def test_folders_and_tool_limits_come_from_config_file(tmp_path):
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text(
        'folders = ["/work/a", "/work/b"]\nexec_timeout = 5\noutput_limit = 100\n'
    )

    cfg = config.load(env={}, home=tmp_path)

    assert cfg.projects[0].folders == (Path("/work/a"), Path("/work/b"))
    assert (cfg.exec_timeout, cfg.output_limit) == (5, 100)


def test_home_in_folders_is_expanded(tmp_path):
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text('folders = ["~/work/a"]\n')

    cfg = config.load(env={}, home=tmp_path)

    assert cfg.projects[0].folders == (Path.home() / "work" / "a",)


def test_allowed_hosts_default_to_none_and_come_from_config_file(tmp_path):
    assert config.load(env={}, home=tmp_path).projects[0].allowed_hosts == ()
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text('allowed_hosts = ["pypi.org", ".github.com"]\n')

    cfg = config.load(env={}, home=tmp_path)

    assert cfg.projects[0].allowed_hosts == ("pypi.org", ".github.com")


def test_llm_settings_default_to_the_recommended_values(tmp_path):
    llm = config.load(env={}, home=tmp_path).llm

    assert llm.model is None
    assert (llm.context, llm.parallel, llm.reasoning) == (32768, 1, False)
    assert (llm.temperature, llm.top_p, llm.top_k, llm.presence_penalty) == (0.7, 0.8, 20, 1.5)


def test_llm_section_is_read_and_model_path_is_expanded(tmp_path):
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text(
        '[llm]\nmodel = "~/models/a.gguf"\ncontext = 16384\npresence_penalty = 0.5\nunknown = 1\n'
    )

    llm = config.load(env={}, home=tmp_path).llm

    assert llm.model == Path("~/models/a.gguf").expanduser()
    assert llm.context == 16384
    assert llm.presence_penalty == 0.5
    assert llm.temperature == 0.7


def write_config(tmp_path, text):
    data_dir = tmp_path / ".poterie"
    data_dir.mkdir(exist_ok=True)
    (data_dir / "config.toml").write_text(text)
    return config.load(env={}, home=tmp_path)


def test_without_projects_the_old_permissions_become_the_default_project(tmp_path):
    cfg = write_config(tmp_path, 'folders = ["/work/a"]\nallowed_hosts = ["pypi.org"]\n')

    assert cfg.projects == (
        config.Project("default", "既定", (Path("/work/a"),), ("pypi.org",)),
    )


def test_projects_are_read_and_replace_the_old_permissions(tmp_path):
    cfg = write_config(
        tmp_path,
        """
folders = ["/work/old"]

[[projects]]
id = "default"
name = "既定"
folders = ["~/work/a"]

[[projects]]
id = "research"
name = "調べもの"
allowed_hosts = ["duckduckgo.com"]
""",
    )

    assert [project.id for project in cfg.projects] == ["default", "research"]
    assert cfg.projects[0].folders == (Path.home() / "work" / "a",)
    assert cfg.projects[1] == config.Project("research", "調べもの", (), ("duckduckgo.com",))
    assert cfg.project("research").name == "調べもの"
    assert cfg.project("unknown") is None


@pytest.mark.parametrize(
    "text, reason",
    [
        ('[[projects]]\nid = "Bad Id"\nname = "x"\n', "id"),
        ('[[projects]]\nid = "a"\nname = "x"\n[[projects]]\nid = "a"\nname = "y"\n', "重なって"),
        ('[[projects]]\nid = "a"\n', "name"),
    ],
)
def test_wrong_projects_are_refused_with_the_reason(tmp_path, text, reason):
    with pytest.raises(config.InvalidConfig, match=reason):
        write_config(tmp_path, text)


def test_broken_toml_is_refused_with_the_reason(tmp_path):
    with pytest.raises(config.InvalidConfig, match="TOML"):
        write_config(tmp_path, 'folders = ["/work/a"\n')


def test_project_can_be_secret(tmp_path):
    cfg = write_config(
        tmp_path,
        '[[projects]]\nid = "default"\nname = "既定"\n'
        '[[projects]]\nid = "vault"\nname = "金庫"\nsecret = true\n',
    )

    assert [project.secret for project in cfg.projects] == [False, True]


def test_project_can_open_the_whole_web(tmp_path):
    cfg = write_config(
        tmp_path,
        '[[projects]]\nid = "default"\nname = "既定"\n'
        '[[projects]]\nid = "research"\nname = "調べもの"\nopen_web = true\n',
    )

    assert [project.open_web for project in cfg.projects] == [False, True]
