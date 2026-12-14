import tomllib

import pytest

from poterie import settings
from poterie.settings import InvalidSettings


def project(project_id, name, folders=(), allowed_hosts=(), secret=False, open_web=False):
    return {
        "id": project_id,
        "name": name,
        "folders": list(folders),
        "allowed_hosts": list(allowed_hosts),
        "secret": secret,
        "open_web": open_web,
    }


@pytest.fixture
def path(tmp_path):
    """データ置き場は、テストで使うフォルダ（tmp_path の下）と重ならない場所にする。"""
    (tmp_path / ".poterie").mkdir()
    return tmp_path / ".poterie" / "config.toml"


def valid(tmp_path, **changes):
    """検証を通る値の一式。changes で一部を差し替える。

    llm_ で始まるものは llm の中に、folders と allowed_hosts は「既定」のプロジェクトに入る。
    """
    values = settings.read(tmp_path / "nothing.toml")
    for key, value in changes.items():
        if key.startswith("llm_"):
            values["llm"][key.removeprefix("llm_")] = value
        elif key in ("folders", "allowed_hosts"):
            values["projects"][0][key] = value
        else:
            values[key] = value
    return values


def test_missing_file_reads_as_defaults(path):
    assert settings.read(path) == {
        "projects": [
            project("default", "既定"),
        ],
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

    # [[projects]] がなければ、以前の書き方を「既定」として読む。
    assert values["projects"] == [project("default", "既定", ["/work"], ["pypi.org"])]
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
        ({"projects": []}, "1 つ以上"),
        ({"projects": "default"}, "projects"),
        ({"projects": [project("Bad Id", "x")]}, "id"),
        ({"projects": [project("a", " ")]}, "名前"),
        ({"projects": [{"id": "a", "name": "x", "secret": False, "open_web": False}]}, "folders"),
        ({"projects": [project("a", "x", secret="yes")]}, "secret"),
        ({"projects": [project("a", "x", open_web="yes")]}, "open_web"),
        ({"projects": [project("a", "x"), project("a", "y")]}, "重なって"),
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
        settings.write(path, {"projects": []})


def test_duplicates_are_written_once(tmp_path, path):
    settings.write(path, valid(tmp_path, allowed_hosts=["pypi.org", "pypi.org"]))

    assert settings.read(path)["projects"][0]["allowed_hosts"] == ["pypi.org"]


def test_folder_that_holds_the_data_dir_is_refused(tmp_path):
    """データ置き場に触れると、モデルが config.toml を書き換えて許可を広げられる。"""
    data = tmp_path / "home" / ".poterie"
    data.mkdir(parents=True)
    path = data / "config.toml"

    for folder in (tmp_path / "home", data, tmp_path):
        with pytest.raises(settings.InvalidSettings, match="データ置き場"):
            settings.write(path, valid(tmp_path, folders=[str(folder)]))


def test_folder_next_to_the_data_dir_is_accepted(tmp_path):
    data = tmp_path / "home" / ".poterie"
    work = tmp_path / "home" / "work"
    data.mkdir(parents=True)
    work.mkdir()
    path = data / "config.toml"

    settings.write(path, valid(tmp_path, folders=[str(work)]))

    assert settings.read(path)["projects"][0]["folders"] == [str(work)]


def test_projects_are_written_as_tables_and_the_old_permissions_are_removed(tmp_path, path):
    path.write_text('folders = ["/old"]\nallowed_hosts = ["old.example"]\nmax_turns = 5\n')
    work = tmp_path / "work"
    work.mkdir()
    projects = [project("default", "既定", [str(work)]), project("", "調べもの", (), ["pypi.org"])]

    settings.write(path, valid(tmp_path, projects=projects))

    written = tomllib.loads(path.read_text())
    projects[1]["id"] = written["projects"][1]["id"]  # id は書くときに振られる
    assert written["projects"] == projects
    assert "folders" not in written and "allowed_hosts" not in written  # 二重に持たない
    assert written["max_turns"] == 5
    assert settings.read(path)["projects"] == projects


def test_new_project_without_an_id_gets_one(tmp_path, path):
    projects = [project("default", "既定"), project("", "履歴書"), project("", "調べもの")]

    settings.write(path, valid(tmp_path, projects=projects))

    ids = [item["id"] for item in settings.read(path)["projects"]]
    assert ids[0] == "default"
    assert all(ids) and len(set(ids)) == 3
    assert [item["name"] for item in settings.read(path)["projects"]] == ["既定", "履歴書", "調べもの"]


def test_folder_rules_apply_to_every_project(tmp_path, path):
    projects = [project("default", "既定"), project("b", "二つ目", ["/no/such/folder"])]

    with pytest.raises(InvalidSettings, match="/no/such/folder"):
        settings.write(path, valid(tmp_path, projects=projects))


def test_file_with_the_old_permissions_is_copied_before_they_are_removed(tmp_path, path):
    """手で [[projects]] を足した人の、最上位に残った許可を、黙って捨てない。"""
    original = 'allowed_hosts = ["old.example"]\n\n[[projects]]\nid = "default"\nname = "既定"\n'
    path.write_text(original)
    path.with_name("config.toml.bak").write_text("もっと前の控え")

    settings.write(path, valid(tmp_path, projects=settings.read(path)["projects"]))
    settings.write(path, valid(tmp_path, projects=settings.read(path)["projects"]))

    assert path.with_name("config.toml.before-projects").read_text() == original
    assert "old.example" not in path.read_text()


def test_secret_is_chosen_when_a_project_is_made_and_cannot_be_changed_later(tmp_path, path):
    settings.write(path, valid(tmp_path, projects=[project("default", "既定"), project("", "金庫", secret=True)]))
    written = settings.read(path)["projects"]
    assert [item["secret"] for item in written] == [False, True]

    for index in (0, 1):  # 入れるのも、外すのも断る
        changed = [dict(item) for item in written]
        changed[index]["secret"] = not changed[index]["secret"]
        with pytest.raises(InvalidSettings, match="あとから変えられない"):
            settings.write(path, valid(tmp_path, projects=changed))

    assert settings.read(path)["projects"] == written


def test_folder_inside_the_data_directory_is_refused(tmp_path, path):
    # データ置き場の中には、ほかのプロジェクトの覚え書きがある。
    inside = path.parent / "projects"
    inside.mkdir()

    with pytest.raises(InvalidSettings, match="データ置き場"):
        settings.write(path, valid(tmp_path, projects=[project("default", "既定", [str(inside)])]))


def test_project_is_removed_from_the_file_without_checking_the_others(tmp_path, path):
    work = tmp_path / "work"
    work.mkdir()
    settings.write(
        path,
        valid(tmp_path, projects=[project("default", "既定", [str(work)]), project("", "仕事")]),
    )
    gone = settings.read(path)["projects"][1]["id"]
    work.rmdir()  # ほかのプロジェクトのフォルダがなくなっていても、消せる

    settings.remove_project(path, gone)

    assert [item["id"] for item in settings.read(path)["projects"]] == ["default"]


def test_the_last_project_and_unknown_ones_cannot_be_removed(tmp_path, path):
    settings.write(path, valid(tmp_path))

    for project_id in ("default", "nowhere"):
        with pytest.raises(InvalidSettings):
            settings.remove_project(path, project_id)

    assert [item["id"] for item in settings.read(path)["projects"]] == ["default"]


def test_writing_settings_neither_removes_projects_nor_brings_removed_ones_back(tmp_path, path):
    settings.write(path, valid(tmp_path, projects=[project("default", "既定"), project("", "仕事")]))
    written = settings.read(path)["projects"]

    for changed in ([written[0]], written + [project("pgone", "消したはず")]):
        with pytest.raises(InvalidSettings, match="増減"):
            settings.write(path, valid(tmp_path, projects=changed))

    assert settings.read(path)["projects"] == written


def test_open_web_is_written_and_can_be_changed_later(tmp_path, path):
    settings.write(path, valid(tmp_path, projects=[project("default", "既定", open_web=True)]))
    assert settings.read(path)["projects"][0]["open_web"] is True

    settings.write(path, valid(tmp_path, projects=[project("default", "既定", open_web=False)]))
    assert settings.read(path)["projects"][0]["open_web"] is False
