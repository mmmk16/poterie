import pytest

from poterie.config import Config, Project
from poterie.executor import ExecResult
from poterie.projects import Projects
from poterie.sandbox import DockerError


class FakeExecutor:
    def __init__(self):
        self.calls = []

    def run(self, argv, stdin=None, cwd=None, timeout=60):
        self.calls.append({"argv": argv, "cwd": cwd})
        return ExecResult("出力", "", 0, False)


class FakeSandbox:
    """コンテナを立てたことにする。error を渡すと、起動に失敗する。"""

    def __init__(self, project, error=None):
        self.project = project
        self.error = error
        self.calls = []
        self.executor = FakeExecutor()

    def start(self):
        self.calls.append("start")
        if self.error:
            raise self.error
        return self.executor

    def stop(self):
        self.calls.append("stop")

    def blocked(self):
        return [f"blocked.{self.project.id}.example"]


@pytest.fixture
def world(tmp_path):
    """フォルダのある「既定」と「履歴書」、フォルダのない「調べもの」を持つ設定。"""
    (tmp_path / "a").mkdir()
    (tmp_path / "resume").mkdir()
    config = Config(
        data_dir=tmp_path / ".poterie",
        projects=(
            Project("default", "既定", (tmp_path / "a",), ("pypi.org",)),
            Project("resume", "履歴書", (tmp_path / "resume",)),
            Project("research", "調べもの", (), ("duckduckgo.com",)),
        ),
    )
    boxes = {}

    def make_sandbox(project):
        boxes[project.id] = FakeSandbox(project)
        return boxes[project.id]

    return Projects(config, make_sandbox), boxes, tmp_path


def test_no_container_is_started_until_a_tool_is_used(world):
    projects, boxes, _ = world

    projects.workplace("default")

    assert all(box.calls == [] for box in boxes.values())


def test_first_tool_use_starts_only_the_container_of_that_project(world):
    projects, boxes, tmp_path = world
    tools = projects.workplace("resume").tools

    first = tools.call("shell", {"command": "ls"})
    tools.call("shell", {"command": "pwd"})

    assert first.ok and "出力" in first.output
    assert boxes["resume"].calls == ["start"]  # 2 回目は立て直さない
    assert boxes["default"].calls == []
    assert boxes["resume"].executor.calls[0]["cwd"] == str(tmp_path / "resume")


def test_workplace_carries_only_the_permissions_of_its_project(world):
    projects, _, tmp_path = world

    resume = projects.workplace("resume")
    default = projects.workplace("default")

    assert list(resume.folders) == [str(tmp_path / "resume")]
    assert list(resume.allowed_hosts) == []
    assert list(default.folders) == [str(tmp_path / "a")]
    assert list(default.allowed_hosts) == ["pypi.org"]


def test_project_with_hosts_but_no_folders_works_in_the_scratch_place(world):
    projects, boxes, _ = world
    place = projects.workplace("research")

    result = place.tools.call("shell", {"command": "curl https://duckduckgo.com"})

    assert result.ok
    assert place.usable and list(place.folders) == []
    assert boxes["research"].executor.calls[0]["cwd"] is None  # コンテナの既定の場所で実行する
    assert projects.note("research") == ""


def test_project_with_neither_folders_nor_hosts_cannot_run_tools_and_says_why(tmp_path):
    config = Config(data_dir=tmp_path / ".poterie", projects=(Project("default", "既定"),))
    started = []
    projects = Projects(config, started.append)
    place = projects.workplace("default")

    result = place.tools.call("shell", {"command": "ls"})

    assert not result.ok and "フォルダも宛先も設定されていない" in result.output
    assert not place.usable
    assert "フォルダも宛先も設定されていない" in projects.note("default")
    assert started == []  # コンテナは用意もしない


def test_missing_or_unusable_folder_is_reported_without_starting_a_container(tmp_path):
    config = Config(
        data_dir=tmp_path / ".poterie",
        projects=(
            Project("default", "既定", (tmp_path / "nowhere",)),
            Project("colon", "コロン", (tmp_path / "with:colon",)),
        ),
    )
    started = []
    projects = Projects(config, started.append)

    assert "フォルダがない" in projects.note("default")
    assert "「:」" in projects.note("colon")
    assert not projects.workplace("default").tools.call("shell", {"command": "ls"}).ok
    assert started == []


def test_failed_start_is_reported_and_tried_again_next_time(world):
    projects, boxes, _ = world
    tools = projects.workplace("default").tools
    boxes["default"].error = DockerError("Docker が動いていない")

    failed = tools.call("shell", {"command": "ls"})
    assert not failed.ok and "Docker が動いていない" in failed.output
    assert "Docker が動いていない" in projects.note("default")

    boxes["default"].error = None
    assert tools.call("shell", {"command": "ls"}).ok
    assert projects.note("default") == ""


def test_chat_of_an_unknown_project_can_do_nothing_and_says_why(world):
    projects, boxes, _ = world

    place = projects.workplace("gone")

    result = place.tools.call("shell", {"command": "ls"})
    assert not result.ok and "gone" in result.output
    assert list(place.folders) == [] and list(place.allowed_hosts) == [] and not place.usable
    assert not projects.exists("gone") and projects.exists("resume")


def test_stop_removes_only_started_containers_and_refuses_new_ones(world):
    projects, boxes, _ = world
    projects.workplace("resume").tools.call("shell", {"command": "ls"})
    default_tools = projects.workplace("default").tools

    projects.stop()

    assert boxes["resume"].calls == ["start", "stop"]
    assert boxes["default"].calls == []
    assert not default_tools.call("shell", {"command": "ls"}).ok  # 片付けのあとで立て直さない
    assert boxes["default"].calls == []


def test_blocked_hosts_come_from_the_started_container_of_that_project(world):
    projects, _, _ = world
    assert projects.blocked("default") == []  # まだ立てていない

    projects.workplace("default").tools.call("shell", {"command": "ls"})

    assert projects.blocked("default") == ["blocked.default.example"]
    assert projects.blocked("resume") == []


def test_list_describes_every_project(world):
    projects, _, tmp_path = world

    listed = projects.list()

    assert [project["id"] for project in listed] == ["default", "resume", "research"]
    assert listed[1] == {
        "id": "resume",
        "name": "履歴書",
        "folders": [str(tmp_path / "resume")],
        "allowed_hosts": [],
        "secret": False,
        "open_web": False,
        "note": "",
    }
    assert listed[2]["note"] == ""


def test_project_added_while_running_is_usable_without_a_restart(world):
    projects, boxes, tmp_path = world
    (tmp_path / "new").mkdir()

    projects.add(Project("pnew", "新しい仕事", (tmp_path / "new",)))

    assert projects.exists("pnew")
    assert projects.workplace("pnew").tools.call("shell", {"command": "ls"}).ok
    assert boxes["pnew"].calls == ["start"]
    assert [project["id"] for project in projects.list()][-1] == "pnew"


def test_projects_know_which_of_them_are_secret(tmp_path):
    config = Config(
        data_dir=tmp_path / ".poterie",
        projects=(Project("default", "既定"), Project("vault", "金庫", secret=True)),
    )
    projects = Projects(config, lambda project: None)

    assert [projects.secret(project_id) for project_id in ("default", "vault")] == [False, True]
    assert [project["secret"] for project in projects.list()] == [False, True]


def test_each_project_has_its_own_memory_and_secret_ones_have_none(tmp_path):
    config = Config(
        data_dir=tmp_path / ".poterie",
        projects=(
            Project("default", "既定"),
            Project("resume", "履歴書"),
            Project("vault", "金庫", secret=True),
        ),
    )
    projects = Projects(config, lambda project: None)

    projects.workplace("resume").tools.call("memory_update", {"text": "住所は東京"})
    projects.workplace("default").tools.call("memory_update", {"text": "好きな色は青"})

    assert (tmp_path / ".poterie" / "memory.md").read_text() == "好きな色は青"
    assert projects.memory("resume").read() == "住所は東京"
    assert projects.memory("vault") is None
    assert projects.workplace("vault").tools.memory is None


def test_project_that_is_not_in_the_settings_has_no_memory(tmp_path):
    config = Config(data_dir=tmp_path / ".poterie")
    projects = Projects(config, lambda project: None)
    projects.memory("default").write("好きな色は青")

    assert projects.workplace("gone").tools.memory is None  # 既定の覚え書きを見せない
    assert projects.memory("gone") is None


def test_project_added_while_running_gets_its_own_memory(tmp_path):
    projects = Projects(Config(data_dir=tmp_path / ".poterie"), lambda project: None)

    projects.add(Project("pnew", "新しい仕事"))
    projects.workplace("pnew").tools.call("memory_update", {"text": "締め切りは金曜"})

    assert (tmp_path / ".poterie" / "projects" / "pnew" / "memory.md").read_text() == "締め切りは金曜"


def test_removed_project_stops_its_container_and_leaves_no_files(world):
    projects, boxes, tmp_path = world
    place = projects.workplace("resume")
    place.tools.call("shell", {"command": "ls"})  # コンテナを立てる
    place.tools.call("memory_update", {"text": "住所は東京"})
    folder = tmp_path / ".poterie" / "projects" / "resume"
    assert folder.is_dir()

    projects.remove("resume")

    assert boxes["resume"].calls[-1] == "stop"
    assert not projects.exists("resume") and not folder.exists()
    assert [project["id"] for project in projects.list()] == ["default", "research"]


def test_open_web_project_gets_search_and_can_run_tools_without_folders_or_hosts(tmp_path):
    search = object()
    config = Config(
        data_dir=tmp_path / ".poterie",
        projects=(
            Project("open", "調べもの", open_web=True),
            Project("closed", "絞る", (), ("pypi.org",)),
        ),
    )
    projects = Projects(config, FakeSandbox, search=search)

    def names(project_id):
        tools = projects.workplace(project_id).tools
        return [definition["function"]["name"] for definition in tools.definitions()]

    assert projects.workplace("open").usable and projects.workplace("open").open_web
    assert "web_search" in names("open") and "web_fetch" in names("open")
    assert "web_search" not in names("closed") and "web_fetch" in names("closed")
    assert not projects.workplace("closed").open_web
    assert [project["open_web"] for project in projects.list()] == [True, False]


def test_project_without_any_way_out_has_no_web_tools(tmp_path):
    (tmp_path / "a").mkdir()
    config = Config(data_dir=tmp_path / ".poterie", projects=(Project("default", "既定", (tmp_path / "a",)),))
    projects = Projects(config, FakeSandbox, search=object())

    tools = projects.workplace("default").tools

    assert not {"web_search", "web_fetch"} & {d["function"]["name"] for d in tools.definitions()}
