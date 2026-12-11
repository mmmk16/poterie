import tomllib

import pytest

from poterie import settings
from poterie.settings import InvalidSettings


@pytest.fixture
def path(tmp_path):
    return tmp_path / "config.toml"


def valid(tmp_path, **changes):
    """検証を通る値の一式。changes で一部を差し替える。llm_ で始まるものは llm の中に入る。"""
    values = settings.read(tmp_path / "nothing.toml")
    for key, value in changes.items():
        if key.startswith("llm_"):
            values["llm"][key.removeprefix("llm_")] = value
        else:
            values[key] = value
    return values


def test_missing_file_reads_as_defaults(path):
    assert settings.read(path) == {
        "folders": [],
        "allowed_hosts": [],
        "llm": {
            "model": "",
            "context": 32768,
            "temperature": 0.7,
            "top_p": 0.8,
            "top_k": 20,
            "presence_penalty": 1.5,
            "reasoning": False,
        },
    }


def test_file_values_are_read(path):
    path.write_text('folders = ["/work"]\nallowed_hosts = ["pypi.org"]\n[llm]\ncontext = 8192\n')

    values = settings.read(path)

    assert values["folders"] == ["/work"]
    assert values["allowed_hosts"] == ["pypi.org"]
    assert values["llm"]["context"] == 8192
    assert values["llm"]["temperature"] == 0.7


def test_written_values_are_read_back(tmp_path, path):
    model = tmp_path / "m.gguf"
    model.write_text("")
    work = tmp_path / "work"
    work.mkdir()
    values = valid(tmp_path, folders=[str(work)], allowed_hosts=[".github.com"], llm_model=str(model))

    settings.write(path, values)

    assert settings.read(path) == values


def test_items_the_screen_does_not_handle_are_kept(tmp_path, path):
    path.write_text('max_turns = 5\nllm_url = "http://127.0.0.1:1"\n[llm]\nparallel = 2\n')

    settings.write(path, valid(tmp_path, llm_context=4096))

    written = tomllib.loads(path.read_text())
    assert written["max_turns"] == 5
    assert written["llm_url"] == "http://127.0.0.1:1"
    assert written["llm"]["parallel"] == 2
    assert written["llm"]["context"] == 4096
    assert "model" not in written["llm"]


def test_original_file_is_backed_up_only_the_first_time(tmp_path, path):
    path.write_text("# 手で書いたコメント\nmax_turns = 5\n")

    settings.write(path, valid(tmp_path))
    settings.write(path, valid(tmp_path, llm_context=4096))

    assert path.with_name("config.toml.bak").read_text() == "# 手で書いたコメント\nmax_turns = 5\n"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"folders": ["relative/path"]}, "絶対パス"),
        ({"folders": ["/work/with:colon"]}, "絶対パス"),
        ({"folders": ["/no/such/folder"]}, "/no/such/folder"),
        ({"folders": "/work"}, "folders"),
        ({"allowed_hosts": ["bad host"]}, "bad host"),
        ({"allowed_hosts": [1]}, "allowed_hosts"),
        ({"llm_model": "/no/such/model.gguf"}, "model.gguf"),
        ({"llm_context": 512}, "context"),
        ({"llm_context": "多め"}, "context"),
        ({"llm_context": True}, "context"),
        ({"llm_temperature": -1}, "temperature"),
        ({"llm_top_p": 0}, "top_p"),
        ({"llm_top_k": 1.5}, "top_k"),
        ({"llm_presence_penalty": None}, "presence_penalty"),
        ({"llm_reasoning": "off"}, "reasoning"),
    ],
)
def test_wrong_values_are_refused_with_a_reason_and_nothing_is_written(
    tmp_path, path, changes, reason
):
    with pytest.raises(InvalidSettings, match=reason):
        settings.write(path, valid(tmp_path, **changes))

    assert not path.exists()


def test_missing_items_are_refused(path):
    with pytest.raises(InvalidSettings):
        settings.write(path, {"folders": []})


def test_duplicates_are_written_once(tmp_path, path):
    settings.write(path, valid(tmp_path, allowed_hosts=["pypi.org", "pypi.org"]))

    assert settings.read(path)["allowed_hosts"] == ["pypi.org"]


def test_folder_that_holds_the_data_dir_is_refused(tmp_path):
    """データ置き場に触れると、モデルが config.toml を書き換えて許可を広げられる。"""
    data = tmp_path / "home" / ".poterie"
    data.mkdir(parents=True)
    path = data / "config.toml"

    for folder in (tmp_path / "home", data, tmp_path):
        with pytest.raises(settings.InvalidSettings, match="データ置き場"):
            settings.write(path, settings.read(path) | {"folders": [str(folder)]})


def test_folder_next_to_the_data_dir_is_accepted(tmp_path):
    data = tmp_path / "home" / ".poterie"
    work = tmp_path / "home" / "work"
    data.mkdir(parents=True)
    work.mkdir()
    path = data / "config.toml"

    settings.write(path, settings.read(path) | {"folders": [str(work)]})

    assert settings.read(path)["folders"] == [str(work)]
