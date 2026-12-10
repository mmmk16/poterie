import pytest

from poterie.memory import Memory
from poterie.tools import Tools


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "memory.md", limit=20)


@pytest.fixture
def tools(memory):
    return Tools(memory)


def test_definitions_describe_memory_update(tools):
    (definition,) = tools.definitions()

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
    tools = Tools(Memory(blocked, limit=20))

    result = tools.call("memory_update", {"text": "青"})

    assert not result.ok
    assert "memory_update" in result.output
