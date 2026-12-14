import os
import signal
import stat
import subprocess
import sys
import time

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from poterie import connection, server
from poterie.config import Config, Project
from poterie.executor import ExecResult
from poterie.store import DONE, INTERRUPTED, WORKING, Store


@pytest.fixture
def config(tmp_path):
    return Config(data_dir=tmp_path / ".poterie")


def test_connection_file_roundtrip_and_owner_only(tmp_path):
    path = tmp_path / "sub" / "connection.json"

    connection.write(path, port=12345, token="abc")

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert connection.read(path) == connection.Connection(port=12345, token="abc")


def test_loosely_permitted_old_file_is_replaced(tmp_path):
    path = tmp_path / "connection.json"
    path.write_text("{}")
    path.chmod(0o666)

    connection.write(path, port=1, token="new")

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert connection.read(path).token == "new"
    assert [p.name for p in tmp_path.iterdir()] == ["connection.json"]


def test_reading_missing_connection_file_returns_none(tmp_path):
    assert connection.read(tmp_path / "nothing.json") is None


def test_start_publishes_port_and_token(config):
    core = server.start(config)
    try:
        published = connection.read(config.connection_path)
        assert published.port == core.socket.getsockname()[1]
        assert core.socket.getsockname()[0] == "127.0.0.1"
        client = TestClient(core.app, headers={"Authorization": f"Bearer {published.token}"})
        assert client.get("/health").status_code == 200
    finally:
        core.stop()


def test_start_marks_leftover_working_chats_interrupted(config):
    store = Store(config.db_path)
    working = store.create_chat("前回の途中")
    finished = store.create_chat("前回の完了")
    store.set_state(working, WORKING)

    server.start(config).stop()

    assert store.get_chat(working)["state"] == INTERRUPTED
    assert store.get_chat(finished)["state"] == DONE


@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGINT])
def test_serve_cleans_up_when_told_to_stop(tmp_path, stop_signal):
    """実際にプロセスとして起動し、終了の合図で片付けてから終わることを確かめる。"""
    home = tmp_path / ".poterie"
    process = subprocess.Popen(
        [sys.executable, "-c", "from poterie import config, server; server.serve(config.load())"],
        env=os.environ | {"POTERIE_HOME": str(home)},
    )
    try:
        deadline = time.monotonic() + 10
        while connection.read(home / "connection.json") is None:
            assert time.monotonic() < deadline, "コアが起動しなかった"
            time.sleep(0.05)
        store = Store(home / "poterie.db")
        chat_id = store.create_chat("作業中に終了")
        store.set_state(chat_id, WORKING)

        process.send_signal(stop_signal)

        assert process.wait(timeout=10) == 0
        assert not (home / "connection.json").exists()
        assert store.get_chat(chat_id)["state"] == INTERRUPTED
    finally:
        process.kill()


def test_serve_cleans_up_when_stdin_closes(tmp_path):
    """親（アプリ）がいなくなると標準入力が閉じる。それを合図に片付けて終わる。"""
    home = tmp_path / ".poterie"
    code = "from poterie import config, server; server.serve(config.load(), stop_on_stdin_close=True)"
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        env=os.environ | {"POTERIE_HOME": str(home)},
        stdin=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 10
        while connection.read(home / "connection.json") is None:
            assert time.monotonic() < deadline, "コアが起動しなかった"
            time.sleep(0.05)

        process.stdin.close()

        assert process.wait(timeout=10) == 0
        assert not (home / "connection.json").exists()
    finally:
        process.kill()


@pytest.fixture
def stuck_llm():
    """要求を受けたまま返事をしない推論サーバ。URL と、要求が届いた合図を返す。"""
    arrived, release = threading.Event(), threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            arrived.set()
            release.wait(30)

        def log_message(self, *args):
            pass

    llm = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=llm.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{llm.server_port}", arrived
    release.set()
    llm.shutdown()


def test_serve_stops_promptly_while_waiting_for_the_model(tmp_path, stuck_llm):
    """モデルの返事を待っている最中でも、すぐに終わり、チャットは「中断」で残る。"""
    llm_url, arrived = stuck_llm
    home = tmp_path / ".poterie"
    process = subprocess.Popen(
        [sys.executable, "-c", "from poterie import config, server; server.serve(config.load())"],
        env=os.environ | {"POTERIE_HOME": str(home), "POTERIE_LLM_URL": llm_url},
    )
    try:
        deadline = time.monotonic() + 10
        while (target := connection.read(home / "connection.json")) is None:
            assert time.monotonic() < deadline, "コアが起動しなかった"
            time.sleep(0.05)
        headers = {"Authorization": f"Bearer {target.token}"}
        chat_id = httpx.post(
            f"{target.base_url}/chats", json={"message": "考えて"}, headers=headers
        ).json()["id"]
        assert arrived.wait(10), "モデルが呼ばれなかった"

        process.send_signal(signal.SIGTERM)

        assert process.wait(timeout=5) == 0
        assert Store(home / "poterie.db").get_chat(chat_id)["state"] == INTERRUPTED
    finally:
        process.kill()


def test_stop_interrupts_working_chats_and_removes_connection_file(config):
    core = server.start(config)
    store = Store(config.db_path)
    chat_id = store.create_chat("作業中に終了")
    store.set_state(chat_id, WORKING)

    core.stop()

    assert store.get_chat(chat_id)["state"] == INTERRUPTED
    assert not config.connection_path.exists()


class FakeExecutor:
    def run(self, argv, stdin=None, cwd=None, timeout=60):
        return ExecResult("出力", "", 0, False)


class FakeSandbox:
    """コンテナを立てたことにする。呼ばれた順を calls に足す。"""

    def __init__(self, calls):
        self.calls = calls

    def start(self):
        self.calls.append("start")
        return FakeExecutor()

    def stop(self):
        self.calls.append("stop")

    def blocked(self):
        return ["blocked.example"]


def start_with_folder(tmp_path, calls, llm_server=None):
    """フォルダのある「既定」だけの設定で、偽のコンテナを使ってコアを立てる。"""
    config = Config(data_dir=tmp_path / ".poterie", projects=(Project("default", "既定", (tmp_path,)),))
    core = server.start(config, make_box=lambda project: FakeSandbox(calls), llm_server=llm_server)
    target = connection.read(config.connection_path)
    return core, TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})


def use_a_tool(core):
    return core.projects.workplace("default").tools.call("shell", {"command": "ls"})


def test_no_container_is_started_until_a_tool_is_used(tmp_path):
    calls = []

    core, _ = start_with_folder(tmp_path, calls)
    core.stop()

    assert calls == []


def test_container_started_by_a_tool_is_removed_at_stop(tmp_path):
    calls = []
    core, _ = start_with_folder(tmp_path, calls)

    assert use_a_tool(core).ok
    core.stop()

    assert calls == ["start", "stop"]
    assert not use_a_tool(core).ok  # 片付けのあとで立て直さない


def test_project_without_folders_says_why_tools_are_unavailable(config):
    core = server.start(config)
    try:
        target = connection.read(config.connection_path)
        client = TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})
        status = client.get("/toolbox").json()
        assert status["available"] is False and "フォルダも宛先も設定されていない" in status["note"]
    finally:
        core.stop()


def test_after_stop_the_agent_no_longer_overwrites_interrupted(tmp_path):
    """片付けでコンテナを消している間に、残ったスレッドが状態を書き換えないこと。"""
    config = Config(data_dir=tmp_path / ".poterie")
    core = server.start(config)
    store = Store(config.db_path)
    chat_id = store.create_chat("作業中に終了")
    store.add_message(chat_id, "user", "依頼")
    store.set_state(chat_id, WORKING)

    core.stop()
    core.agent.run(chat_id)

    assert store.get_chat(chat_id)["state"] == INTERRUPTED


def test_blocked_hosts_come_from_the_started_container(tmp_path):
    core, client = start_with_folder(tmp_path, [])
    try:
        assert client.get("/toolbox/blocked").json() == {"hosts": []}
        use_a_tool(core)
        assert client.get("/toolbox/blocked").json() == {"hosts": ["blocked.example"]}
    finally:
        core.stop()


def test_each_project_gets_its_own_named_container_and_proxy_file(tmp_path, monkeypatch):
    made = []

    class Recording:
        def __init__(self, folders, token, allowed_hosts, proxy_config, open_web, name):
            made.append((name, tuple(folders), tuple(allowed_hosts), proxy_config.name))

    monkeypatch.setattr(server, "Sandbox", Recording)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    config = Config(
        data_dir=tmp_path / ".poterie",
        projects=(
            Project("default", "既定", (tmp_path / "a",), ("pypi.org",)),
            Project("resume", "履歴書", (tmp_path / "b",)),
        ),
    )

    server.start(config, llm_server=FakeLLMServer([])).stop()

    assert made == [
        ("poterie-default", (tmp_path / "a",), ("pypi.org",), "squid-default.conf"),
        ("poterie-resume", (tmp_path / "b",), (), "squid-resume.conf"),
    ]


class FakeLLMServer:
    """推論サーバの面倒を見たことにする。呼ばれた順を覚える。"""

    def __init__(self, calls, note=""):
        self.calls = calls
        self._note = note

    def launch(self):
        self.calls.append("llm launch")

    def wait_until_ready(self, should_stop):
        self.calls.append("llm wait")

    def note(self):
        return self._note

    def context_size(self):
        return 4096

    def stop(self):
        self.calls.append("llm stop")


def test_llm_server_is_launched_at_startup_and_stopped_after_the_containers(tmp_path):
    calls = []
    core, _ = start_with_folder(tmp_path, calls, llm_server=FakeLLMServer(calls))
    use_a_tool(core)

    core.stop()

    assert calls == ["llm launch", "llm wait", "start", "stop", "llm stop"]


def test_llm_note_is_served_by_the_api(config):
    core = server.start(config, llm_server=FakeLLMServer([], note="モデルを読み込んでいる。"))
    try:
        target = connection.read(config.connection_path)
        client = TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})
        assert client.get("/llm").json() == {"available": False, "note": "モデルを読み込んでいる。"}
    finally:
        core.stop()


def test_chats_of_a_secret_project_live_only_as_long_as_the_core(tmp_path):
    config = Config(
        data_dir=tmp_path / ".poterie",
        projects=(Project("default", "既定"), Project("vault", "金庫", secret=True)),
    )

    def start_core():
        core = server.start(config, llm_server=FakeLLMServer([]))
        target = connection.read(config.connection_path)
        return core, TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})

    core, client = start_core()
    try:
        saved = client.post("/chats", json={"message": "ふつう"}).json()["id"]
        client.post("/chats", json={"message": "内緒の話", "project": "vault"})
        assert len(client.get("/chats").json()) == 2
    finally:
        core.stop()

    core, client = start_core()
    try:
        assert [chat["id"] for chat in client.get("/chats").json()] == [saved]
    finally:
        core.stop()
    assert "内緒の話".encode() not in config.db_path.read_bytes()


def test_chats_are_made_in_the_asked_project_and_unknown_projects_are_refused(config):
    core = server.start(config, llm_server=FakeLLMServer([]))
    try:
        target = connection.read(config.connection_path)
        client = TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})
        assert [project["id"] for project in client.get("/projects").json()] == ["default"]
        assert client.post("/chats", json={"message": "x", "project": "nowhere"}).status_code == 404
    finally:
        core.stop()


def test_context_limit_comes_from_the_llm_server(config):
    core = server.start(config, llm_server=FakeLLMServer([]))
    try:
        target = connection.read(config.connection_path)
        client = TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})
        store = Store(config.db_path)
        chat_id = store.create_chat("依頼")
        store.set_context_used(chat_id, 1024)
        assert client.get(f"/chats/{chat_id}").json()["context"] == {"used": 1024, "limit": 4096}
    finally:
        core.stop()


def test_settings_api_reads_the_config_file_of_the_data_folder(config):
    config.data_dir.mkdir(parents=True)
    (config.data_dir / "config.toml").write_text('allowed_hosts = ["pypi.org"]\n')
    core = server.start(config, llm_server=FakeLLMServer([]))
    try:
        target = connection.read(config.connection_path)
        client = TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})
        assert client.get("/settings").json()["projects"][0]["allowed_hosts"] == ["pypi.org"]
    finally:
        core.stop()


def test_stop_also_stops_the_search_server(tmp_path):
    class FakeSearch:
        stopped = False

        def stop(self):
            self.stopped = True

    search = FakeSearch()
    config = Config(data_dir=tmp_path / ".poterie", projects=(Project("open", "調べもの", open_web=True),))
    core = server.start(config, make_box=lambda project: FakeSandbox([]), llm_server=FakeLLMServer([]), search=search)
    tools = core.projects.workplace("open").tools

    core.stop()

    assert search.stopped
    assert "web_search" in [d["function"]["name"] for d in tools.definitions()]


def test_sandbox_of_an_open_project_is_made_open(tmp_path):
    config = Config(data_dir=tmp_path / ".poterie")

    box = server._sandbox(config, Project("open", "調べもの", open_web=True))

    from poterie import egress

    assert box._proxy_settings() == egress.open_config()
