import pytest

from poterie.executor import ExecResult, Unavailable
from poterie.memory import Memory
from poterie.tools import Tools


class FakeExecutor:
    """呼ばれ方を覚え、決まった結果を返す。"""

    def __init__(self, stdout="", stderr="", exit_code=0, timed_out=False):
        self.result = ExecResult(stdout, stderr, exit_code, timed_out)
        self.calls = []

    def run(self, argv, stdin=None, cwd=None, timeout=60):
        self.calls.append({"argv": argv, "stdin": stdin, "cwd": cwd, "timeout": timeout})
        return self.result


def make_tools(tmp_path, executor, output_limit=20000):
    memory = Memory(tmp_path / "memory.md", limit=20)
    return Tools(memory, executor, cwd="/work/a", timeout=30, output_limit=output_limit)


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "memory.md", limit=20)


@pytest.fixture
def tools(memory):
    return Tools(memory, Unavailable("実行先なし"))


def test_definitions_describe_memory_update(tools):
    definition = tools.definitions()[0]

    function = definition["function"]
    assert definition["type"] == "function"
    assert function["name"] == "memory_update"
    assert function["parameters"]["required"] == ["text"]


def test_memory_update_writes_and_reports_size(tools, memory):
    result = tools.call("memory_update", {"text": "好きな色は青"})

    assert result.ok
    assert memory.read() == "好きな色は青"
    assert "6/20" in result.output


def test_memory_update_logs_the_diff(tools, memory):
    memory.write("好きな色は赤")

    result = tools.call("memory_update", {"text": "好きな色は青"})

    assert "-好きな色は赤" in result.log
    assert "+好きな色は青" in result.log


def test_memory_update_over_limit_fails_and_keeps_file(tools, memory):
    memory.write("元の内容")

    result = tools.call("memory_update", {"text": "あ" * 21})

    assert not result.ok
    assert "上限" in result.output
    assert memory.read() == "元の内容"


def test_memory_update_without_text_fails(tools):
    result = tools.call("memory_update", {})

    assert not result.ok
    assert "text" in result.output


def test_unknown_tool_fails(tools):
    result = tools.call("rm_rf", {})

    assert not result.ok
    assert "rm_rf" in result.output


def test_unexpected_error_becomes_a_failed_result(tmp_path):
    blocked = tmp_path / "memory.md"
    blocked.mkdir()  # ファイルのはずの場所がフォルダで、読み書きできない
    tools = Tools(Memory(blocked, limit=20), Unavailable("実行先なし"))

    result = tools.call("memory_update", {"text": "青"})

    assert not result.ok
    assert "memory_update" in result.output


def test_all_tools_are_offered(tools):
    names = [d["function"]["name"] for d in tools.definitions()]

    assert names == ["memory_update", "shell", "read_file", "write_file", "ask_user"]


def test_shell_runs_through_sh_in_the_default_folder(tmp_path):
    executor = FakeExecutor(stdout="a.txt\n")
    tools = make_tools(tmp_path, executor)

    result = tools.call("shell", {"command": "ls | head"})

    assert executor.calls == [
        {"argv": ["sh", "-c", "ls | head"], "stdin": None, "cwd": "/work/a", "timeout": 30}
    ]
    assert result.ok
    assert "a.txt" in result.output and "終了コード: 0" in result.output
    assert result.log.startswith("$ ls | head\n")


def test_shell_failure_reports_code_and_stderr(tmp_path):
    tools = make_tools(tmp_path, FakeExecutor(stderr="not found\n", exit_code=2))

    result = tools.call("shell", {"command": "ls nothing"})

    assert not result.ok
    assert "終了コード: 2" in result.output and "not found" in result.output


def test_shell_timeout_is_reported(tmp_path):
    tools = make_tools(tmp_path, FakeExecutor(exit_code=-9, timed_out=True))

    result = tools.call("shell", {"command": "sleep 100"})

    assert not result.ok
    assert "制限時間" in result.output and "30" in result.output


def test_long_output_is_shortened_in_the_middle(tmp_path):
    tools = make_tools(tmp_path, FakeExecutor(stdout="A" * 500 + "B" * 500), output_limit=100)

    result = tools.call("shell", {"command": "cat big"})

    assert len(result.output) < 300
    assert "A" * 50 in result.output and "B" * 50 in result.output
    assert "900 文字を省いた" in result.output


def test_read_file_passes_the_path_as_an_argument(tmp_path):
    executor = FakeExecutor(stdout="中身\n")
    tools = make_tools(tmp_path, executor)

    result = tools.call("read_file", {"path": "notes/a b.txt"})

    assert executor.calls[0]["argv"] == ["cat", "--", "notes/a b.txt"]
    assert (result.ok, result.output) == (True, "中身\n")


def test_read_file_failure_returns_the_reason(tmp_path):
    tools = make_tools(tmp_path, FakeExecutor(stderr="cat: x: No such file\n", exit_code=1))

    result = tools.call("read_file", {"path": "x"})

    assert not result.ok
    assert "No such file" in result.output


def test_write_file_sends_content_on_stdin_and_never_builds_a_command_from_the_path(tmp_path):
    executor = FakeExecutor()
    tools = make_tools(tmp_path, executor)
    path = "out/$(rm -rf x).txt"

    result = tools.call("write_file", {"path": path, "content": "こんにちは"})

    call = executor.calls[0]
    assert call["argv"][:2] == ["sh", "-c"]
    assert path not in call["argv"][2]
    assert call["argv"][-1] == path
    assert call["stdin"] == "こんにちは"
    assert result.ok and path in result.output and "5" in result.output


def test_tools_fail_with_the_reason_when_nothing_can_execute(tools):
    result = tools.call("shell", {"command": "ls"})

    assert not result.ok
    assert "実行先なし" in result.output


def test_missing_arguments_fail(tmp_path):
    tools = make_tools(tmp_path, FakeExecutor())

    assert not tools.call("shell", {}).ok
    assert not tools.call("read_file", {}).ok
    assert not tools.call("write_file", {"path": "a"}).ok


def test_tiny_output_limit_still_shortens(tmp_path):
    tools = make_tools(tmp_path, FakeExecutor(stdout="A" * 500), output_limit=1)

    result = tools.call("read_file", {"path": "big"})

    assert len(result.output) < 100


def test_ask_user_is_offered_and_reports_that_the_question_was_passed_on(tools):
    assert "ask_user" in [d["function"]["name"] for d in tools.definitions()]

    result = tools.call("ask_user", {"question": "A と B のどちらにしますか？"})

    assert result.ok
    assert "次の発言" in result.output
    assert result.log == "A と B のどちらにしますか？"


def test_ask_user_refuses_an_empty_question(tools):
    assert not tools.call("ask_user", {"question": "  "}).ok
    assert not tools.call("ask_user", {}).ok


def test_memory_update_is_neither_offered_nor_run_without_a_memory():
    tools = Tools(None, Unavailable("実行先なし"))

    names = [d["function"]["name"] for d in tools.definitions()]
    result = tools.call("memory_update", {"text": "内緒の話"})

    assert "memory_update" not in names and "shell" in names
    assert not result.ok and "覚え書きがない" in result.output
