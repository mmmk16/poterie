import json

import httpx
import pytest

from poterie import cli, connection
from poterie.config import Config, LLMSettings

CHAT = {
    "id": 3,
    "title": "好きな色は青だと覚えて",
    "state": "done",
    "note": "覚えました",
    "messages": [
        {"role": "user", "content": "好きな色は青だと覚えて", "tool_calls": None},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1"}]},
        {"role": "tool", "content": "memory.md を更新した（6/2200 文字）。", "tool_calls": None},
        {"role": "assistant", "content": "覚えました", "tool_calls": None},
    ],
    "operations": [
        {"tool": "memory_update", "ok": True, "result": "+好きな色は青"},
    ],
}


@pytest.fixture
def config(tmp_path):
    return Config(data_dir=tmp_path)


@pytest.fixture
def core(config):
    """偽のコア。受けたリクエストを覚え、決まった応答を返す。"""
    connection.write(config.connection_path, port=4321, token="tok")
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        routes = {
            ("GET", "/health"): {"status": "ok"},
            ("GET", "/chats"): [
                {"id": 3, "state": "done", "title": "好きな色は青だと覚えて", "note": "覚えました"},
                {"id": 2, "state": "working", "title": "調べもの", "note": ""},
                {"id": 1000000001, "state": "done", "title": "内緒", "note": "", "secret": True},
            ],
            ("POST", "/chats"): {"id": 3},
            ("GET", "/chats/3"): CHAT,
            ("POST", "/chats/3/messages"): {"id": 3},
            ("DELETE", "/chats/3"): {"id": 3},
            ("DELETE", "/projects/research"): {"id": "research"},
            ("GET", "/memory"): {"text": "好きな色は青", "limit": 2200},
            ("GET", "/toolbox"): {"available": False, "note": "Docker が動いていない"},
            ("GET", "/toolbox/blocked"): {"hosts": ["example.com", "www.python.org"]},
            ("GET", "/projects"): [
                {"id": "default", "name": "既定", "folders": ["/work/a"], "allowed_hosts": ["pypi.org"], "note": ""},
                {"id": "research", "name": "調べもの", "folders": [], "allowed_hosts": [], "secret": True, "open_web": True, "note": "フォルダが設定されていない。"},
            ],
        }
        body = routes.get((request.method, request.url.path))
        if body is None:
            return httpx.Response(404, json={"detail": "そのチャットはない。"})
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler), requests


def run(argv, config, transport, capsys):
    code = cli.main(argv, config=config, transport=transport)
    return code, capsys.readouterr().out


def test_requests_carry_the_token_and_port(config, core, capsys):
    transport, requests = core

    run(["chat", "list"], config, transport, capsys)

    assert requests[0].headers["Authorization"] == "Bearer tok"
    assert requests[0].url.port == 4321


def test_core_status(config, core, capsys):
    code, out = run(["core", "status"], config, core[0], capsys)

    assert code == 0
    assert "動いています" in out and "4321" in out


def test_chat_new_sends_message_and_prints_id(config, core, capsys):
    transport, requests = core

    code, out = run(["chat", "new", "好きな色は青だと覚えて"], config, transport, capsys)

    assert code == 0
    assert json.loads(requests[0].content) == {
        "message": "好きな色は青だと覚えて",
        "project": "default",
    }
    assert "3" in out


def test_chat_send(config, core, capsys):
    transport, requests = core

    code, _ = run(["chat", "send", "3", "続き"], config, transport, capsys)

    assert code == 0
    assert requests[0].url.path == "/chats/3/messages"
    assert json.loads(requests[0].content) == {"message": "続き"}


def test_chat_list_shows_state_in_japanese(config, core, capsys):
    _, out = run(["chat", "list"], config, core[0], capsys)

    lines = out.strip().splitlines()
    assert "3" in lines[0] and "完了" in lines[0] and "覚えました" in lines[0]
    assert "2" in lines[1] and "作業中" in lines[1]


def test_chat_show_prints_conversation_and_operations(config, core, capsys):
    _, out = run(["chat", "show", "3"], config, core[0], capsys)

    assert "完了" in out
    assert "あなた: 好きな色は青だと覚えて" in out
    assert "poterie: 覚えました" in out
    assert "memory_update" in out and "+好きな色は青" in out
    assert "memory.md を更新した（6/2200 文字）" not in out


def test_chat_list_marks_secret_chats(config, core, capsys):
    _, out = run(["chat", "list"], config, core[0], capsys)

    lines = out.splitlines()
    assert "（シークレット）" in next(line for line in lines if "内緒" in line)
    assert "シークレット" not in next(line for line in lines if "調べもの" in line)


def test_chat_new_and_list_can_name_a_project(config, core, capsys):
    transport, requests = core

    run(["chat", "new", "--project", "research", "調べて"], config, transport, capsys)
    run(["chat", "list", "--project", "research"], config, transport, capsys)
    run(["toolbox", "status", "--project", "research"], config, transport, capsys)
    run(["toolbox", "blocked", "--project", "research"], config, transport, capsys)

    assert json.loads(requests[0].content)["project"] == "research"
    assert [str(request.url.query, "ascii") for request in requests[1:]] == ["project=research"] * 3


def test_project_list_shows_permissions_and_problems(config, core, capsys):
    code, out = run(["project", "list"], config, core[0], capsys)

    lines = out.splitlines()
    assert code == 0
    assert "default" in lines[0] and "既定" in lines[0] and "/work/a" in out and "pypi.org" in out
    assert "フォルダが設定されていない" in out
    assert "宛先：すべて" in out and out.count("宛先：すべて") == 1
    assert "research（調べもの）（シークレット）" in out and "default（既定）（シークレット）" not in out


def test_wrong_config_file_is_reported_instead_of_a_traceback(tmp_path, capsys, monkeypatch):
    (tmp_path / "config.toml").write_text('[[projects]]\nid = "Bad Id"\nname = "x"\n')
    monkeypatch.setenv("POTERIE_HOME", str(tmp_path))

    code = cli.main(["chat", "list"])

    assert code == 1
    assert "id" in capsys.readouterr().out


def test_chat_delete(config, core, capsys):
    transport, requests = core

    code, out = run(["chat", "delete", "3"], config, transport, capsys)

    assert code == 0
    assert (requests[0].method, requests[0].url.path) == ("DELETE", "/chats/3")
    assert "チャット 3 を削除しました" in out


def test_project_delete(config, core, capsys):
    transport, requests = core

    code, out = run(["project", "delete", "research"], config, transport, capsys)

    assert code == 0
    assert (requests[0].method, requests[0].url.path) == ("DELETE", "/projects/research")
    assert "プロジェクト research を削除しました" in out


def test_chat_show_prints_context_usage_when_known(config, core, capsys):
    CHAT["context"] = {"used": 20316, "limit": 32768}
    try:
        _, out = run(["chat", "show", "3"], config, core[0], capsys)
    finally:
        del CHAT["context"]

    assert "コンテキスト：62%（20,316 / 32,768 トークン）" in out


def test_memory_show_can_name_a_project(config, core, capsys):
    transport, requests = core

    run(["memory", "show", "--project", "resume"], config, transport, capsys)

    assert str(requests[-1].url).endswith("/memory?project=resume")


def test_memory_show(config, core, capsys):
    _, out = run(["memory", "show"], config, core[0], capsys)

    assert "好きな色は青" in out
    assert "6/2200" in out


def test_error_from_core_is_shown(config, core, capsys):
    code, out = run(["chat", "show", "999"], config, core[0], capsys)

    assert code == 1
    assert "そのチャットはない" in out


def test_without_connection_file_tells_how_to_start(config, capsys):
    code, out = run(["chat", "list"], config, None, capsys)

    assert code == 1
    assert "poterie core serve" in out


def test_when_core_does_not_answer_tells_how_to_start(config, capsys):
    connection.write(config.connection_path, port=4321, token="tok")

    def refuse(request):
        raise httpx.ConnectError("refused")

    code, out = run(["chat", "list"], config, httpx.MockTransport(refuse), capsys)

    assert code == 1
    assert "poterie core serve" in out


def test_serve_refuses_when_core_is_already_running(config, core, capsys):
    code, out = run(["core", "serve"], config, core[0], capsys)

    assert code == 1
    assert "すでに動いています" in out


def test_toolbox_status_shows_why_tools_are_unavailable(config, core, capsys):
    _, out = run(["toolbox", "status"], config, core[0], capsys)

    assert "使えません" in out and "Docker が動いていない" in out


def test_toolbox_build_builds_from_the_project_root(config, capsys, monkeypatch):
    built = []
    monkeypatch.setattr(cli.sandbox, "build", lambda context: built.append(context))

    code, _ = run(["toolbox", "build"], config, None, capsys)

    assert code == 0
    assert (built[0] / "pyproject.toml").exists() and (built[0] / "Dockerfile").exists()


def test_toolbox_build_failure_is_reported(config, capsys, monkeypatch):
    def fail(context):
        raise cli.sandbox.DockerError("docker コマンドが見つからない")

    monkeypatch.setattr(cli.sandbox, "build", fail)

    code, out = run(["toolbox", "build"], config, None, capsys)

    assert code == 1
    assert "docker コマンドが見つからない" in out


def test_toolbox_blocked_lists_hosts(config, core, capsys):
    code, out = run(["toolbox", "blocked"], config, core[0], capsys)

    assert code == 0
    assert out.strip().splitlines()[-2:] == ["example.com", "www.python.org"]


def test_serve_passes_the_stdin_option_to_the_server(config, capsys, monkeypatch):
    served = []
    monkeypatch.setattr(
        "poterie.server.serve", lambda config, stop_on_stdin_close: served.append(stop_on_stdin_close)
    )

    cli.main(["core", "serve", "--stop-on-stdin-close"], config=config)
    cli.main(["core", "serve"], config=config)

    assert served == [True, False]


def test_llm_command_shows_what_would_be_launched(tmp_path, capsys, monkeypatch):
    model = tmp_path / "m.gguf"
    model.write_text("")
    config = Config(data_dir=tmp_path, llm=LLMSettings(model=model, context=8192))
    monkeypatch.setattr("poterie.llm_server._which", lambda name: f"/opt/bin/{name}")

    code = cli.main(["llm", "command"], config=config)

    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("/opt/bin/llama-server --model ")
    assert "--ctx-size 8192" in out and "--port 9931" in out


def test_llm_serve_replaces_itself_with_llama_server(tmp_path, monkeypatch):
    model = tmp_path / "m.gguf"
    model.write_text("")
    config = Config(data_dir=tmp_path, llm=LLMSettings(model=model))
    monkeypatch.setattr("poterie.llm_server._which", lambda name: f"/opt/bin/{name}")
    executed = []
    monkeypatch.setattr("os.execv", lambda path, argv: executed.append((path, argv)))

    cli.main(["llm", "serve"], config=config)

    assert executed[0][0] == "/opt/bin/llama-server"
    assert executed[0][1][:2] == ["/opt/bin/llama-server", "--model"]


def test_llm_commands_explain_a_missing_model(config, capsys):
    code = cli.main(["llm", "command"], config=config)

    assert code == 1
    assert "model" in capsys.readouterr().out


def test_image_is_built_from_the_bundled_resources_when_the_app_says_where(tmp_path):
    """包まれたアプリでは、Dockerfile はソースの並びではなく、アプリの資材の中にある。"""
    assert cli.build_context({"POTERIE_RESOURCES": str(tmp_path)}) == tmp_path / "toolbox"
    assert cli.build_context({}) == cli.PROJECT_ROOT


def test_cli_runs_as_a_module():
    """包まれたアプリは、python -m poterie でコアを立てる。"""
    import subprocess
    import sys

    done = subprocess.run([sys.executable, "-m", "poterie", "--help"], capture_output=True, text=True)

    assert done.returncode == 0
    assert "core" in done.stdout


def test_chat_show_tells_that_old_tool_results_are_not_sent(config, core, capsys):
    CHAT["trim"] = {"until": 9, "notes": "# 依頼\nPDF の要約"}
    try:
        _, out = run(["chat", "show", "3"], config, core[0], capsys)
    finally:
        del CHAT["trim"]

    assert "古い道具の結果は、モデルに渡していない" in out and "PDF の要約" in out
