import os
from pathlib import Path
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
from poterie.config import Config
from poterie.sandbox import DockerError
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


class Unreachable:
    """立ったはずのコンテナ。頼むと必ず失敗する。"""

    def run(self, argv, stdin=None, cwd=None, timeout=60):
        raise RuntimeError("使われないはず")


class FakeSandbox:
    """コンテナを立てたことにする。error を渡すと、起動に失敗する。"""

    def __init__(self, error=None):
        self._error = error
        self.calls = []

    def start(self):
        self.calls.append("start")
        if self._error:
            raise self._error
        return Unreachable()

    def stop(self):
        self.calls.append("stop")

    def blocked(self):
        return ["blocked.example"]


def test_without_folders_no_container_is_started(config):
    box = FakeSandbox()

    core = server.start(config, sandbox=box)
    core.stop()

    assert box.calls == []
    assert "folders" in core.toolbox_note


def test_with_folders_container_is_started_and_removed(tmp_path):
    config = Config(data_dir=tmp_path / ".poterie", folders=(tmp_path,))
    box = FakeSandbox()

    core = server.start(config, sandbox=box)
    assert box.calls == ["start"]
    assert core.toolbox_note == ""

    core.stop()
    assert box.calls == ["start", "stop"]


def test_core_starts_even_when_container_cannot_start(tmp_path):
    config = Config(data_dir=tmp_path / ".poterie", folders=(tmp_path,))
    box = FakeSandbox(error=DockerError("Docker が動いていない"))

    core = server.start(config, sandbox=box)
    try:
        assert "Docker が動いていない" in core.toolbox_note
        target = connection.read(config.connection_path)
        client = TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})
        assert client.get("/toolbox").json() == {"available": False, "note": core.toolbox_note}
    finally:
        core.stop()


def test_missing_folder_is_reported_without_starting_a_container(tmp_path):
    config = Config(data_dir=tmp_path / ".poterie", folders=(tmp_path / "nothing",))
    box = FakeSandbox()

    core = server.start(config, sandbox=box)
    core.stop()

    assert box.calls == []
    assert "nothing" in core.toolbox_note


@pytest.mark.parametrize("folder", ["relative/path", "/work/with:colon"])
def test_unusable_folder_path_is_reported(tmp_path, folder):
    config = Config(data_dir=tmp_path / ".poterie", folders=(Path(folder),))
    box = FakeSandbox()

    core = server.start(config, sandbox=box)
    core.stop()

    assert box.calls == []
    assert folder in core.toolbox_note


def test_unexpected_container_error_still_lets_the_core_start(tmp_path):
    config = Config(data_dir=tmp_path / ".poterie", folders=(tmp_path,))

    core = server.start(config, sandbox=FakeSandbox(error=IndexError("想定外")))
    core.stop()

    assert "想定外" in core.toolbox_note


def test_container_is_removed_when_startup_fails_after_it_started(tmp_path, monkeypatch):
    config = Config(data_dir=tmp_path / ".poterie", folders=(tmp_path,))
    box = FakeSandbox()

    def fail(*args, **kwargs):
        raise OSError("書けない")

    monkeypatch.setattr(connection, "write", fail)

    with pytest.raises(OSError):
        server.start(config, sandbox=box)

    assert box.calls == ["start", "stop"]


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
    config = Config(data_dir=tmp_path / ".poterie", folders=(tmp_path,))
    core = server.start(config, sandbox=FakeSandbox())
    try:
        target = connection.read(config.connection_path)
        client = TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})
        assert client.get("/toolbox/blocked").json() == {"hosts": ["blocked.example"]}
    finally:
        core.stop()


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


def test_llm_server_loads_while_the_container_starts_and_is_stopped_at_the_end(tmp_path):
    config = Config(data_dir=tmp_path / ".poterie", folders=(tmp_path,))
    box = FakeSandbox()

    core = server.start(config, sandbox=box, llm_server=FakeLLMServer(box.calls))
    core.stop()

    assert box.calls == ["llm launch", "start", "llm wait", "stop", "llm stop"]


def test_llm_note_is_served_by_the_api(config):
    core = server.start(config, llm_server=FakeLLMServer([], note="モデルを読み込んでいる。"))
    try:
        target = connection.read(config.connection_path)
        client = TestClient(core.app, headers={"Authorization": f"Bearer {target.token}"})
        assert client.get("/llm").json() == {"available": False, "note": "モデルを読み込んでいる。"}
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
        assert client.get("/settings").json()["allowed_hosts"] == ["pypi.org"]
    finally:
        core.stop()
