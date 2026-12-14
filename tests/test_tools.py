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


def test_read_file_turns_a_pdf_into_text_in_the_container(tmp_path):
    executor = FakeExecutor(stdout="全 3 ページ。\n\n--- 1 ページ ---\n本文\n")
    tools = Tools(Memory(tmp_path / "m.md", limit=20), executor, pdf_limit=500)

    result = tools.call("read_file", {"path": "docs/a b.PDF"})

    # -I：作業フォルダにある同名のファイル（re.py など）を、読み込ませない。
    assert executor.calls[0]["argv"] == ["python", "-I", "-m", "poterie.pdf", "docs/a b.PDF", "", "500"]
    assert result.ok and result.output.startswith("全 3 ページ。")
    assert result.log == "docs/a b.PDF を読んだ（PDF、全 3 ページ。）"


@pytest.mark.parametrize(("given", "passed"), [("11-20", "11-20"), (" 5 ", "5"), ("", ""), (5, "5")])
def test_read_file_passes_the_pages_of_a_pdf(tmp_path, given, passed):
    executor = FakeExecutor(stdout="全 30 ページのうち 11〜20 ページ。\n")
    tools = make_tools(tmp_path, executor)

    tools.call("read_file", {"path": "a.pdf", "pages": given})

    assert executor.calls[0]["argv"][-2] == passed


def test_read_file_offers_pages_as_an_optional_argument(tools):
    function = next(d["function"] for d in tools.definitions() if d["function"]["name"] == "read_file")

    assert "PDF" in function["description"]
    assert list(function["parameters"]["properties"]) == ["path", "pages"]
    assert function["parameters"]["required"] == ["path"]


def test_read_file_ignores_pages_for_other_files(tmp_path):
    executor = FakeExecutor(stdout="中身")
    tools = make_tools(tmp_path, executor)

    result = tools.call("read_file", {"path": "a.txt", "pages": "2", "extra": 1})

    assert executor.calls[0]["argv"] == ["cat", "--", "a.txt"] and result.ok


def test_read_file_returns_the_reason_a_pdf_cannot_be_read(tmp_path):
    reason = "全 2 ページのうち 1〜2 ページには、文字が入っていない。"
    tools = make_tools(tmp_path, FakeExecutor(stderr=reason, exit_code=1))

    result = tools.call("read_file", {"path": "scan.pdf"})

    assert not result.ok and reason in result.output


@pytest.mark.parametrize(
    "stderr",
    [
        "/usr/local/bin/python: No module named poterie.pdf",
        "Traceback…\nModuleNotFoundError: No module named 'pypdfium2'",
    ],
)
def test_read_file_of_a_pdf_with_an_old_image_tells_how_to_rebuild(tmp_path, stderr):
    tools = make_tools(tmp_path, FakeExecutor(stderr=stderr, exit_code=1))

    result = tools.call("read_file", {"path": "a.pdf"})

    assert not result.ok and "poterie toolbox build" in result.output and "起動し直す" in result.output
    assert stderr.splitlines()[-1] in result.output  # 実際のエラーも添える


def test_missing_module_in_a_shell_command_is_not_blamed_on_the_image(tmp_path):
    tools = make_tools(tmp_path, FakeExecutor(stderr="ModuleNotFoundError: No module named 'requests'", exit_code=1))

    result = tools.call("shell", {"command": "python a.py"})

    assert "toolbox build" not in result.output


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


class FakeSearch:
    def __init__(self, found=(), error=None):
        self.queries = []
        self._found = list(found)
        self._error = error

    def search(self, query):
        self.queries.append(query)
        if self._error:
            raise self._error
        return self._found


def names(tools):
    return [definition["function"]["name"] for definition in tools.definitions()]


def test_web_tools_are_offered_only_when_the_project_has_them(memory):
    executor = FakeExecutor()

    assert "web_search" not in names(Tools(memory, executor)) and "web_fetch" not in names(Tools(memory, executor))
    assert "web_fetch" in names(Tools(memory, executor, web=True))
    assert "web_search" not in names(Tools(memory, executor, web=True))
    assert "web_search" in names(Tools(memory, executor, search=FakeSearch(), web=True))


def test_web_search_returns_titles_urls_and_excerpts(memory):
    from poterie.search import SearchResult

    search = FakeSearch([SearchResult("題名A", "https://a.example/1", "抜粋A"), SearchResult("題名B", "https://b.example/2", "")])
    tools = Tools(memory, FakeExecutor(), search=search)

    result = tools.call("web_search", {"query": "東京 天気"})

    assert search.queries == ["東京 天気"]
    assert result.ok
    assert result.output == "1. 題名A\n   https://a.example/1\n   抜粋A\n2. 題名B\n   https://b.example/2"
    assert result.log.startswith("検索：東京 天気\n")


def test_web_search_reports_no_results_and_failures(memory):
    from poterie.search import SearchError

    empty = Tools(memory, FakeExecutor(), search=FakeSearch()).call("web_search", {"query": "x"})
    failed = Tools(memory, FakeExecutor(), search=FakeSearch(error=SearchError("検索サーバを起動できなかった。"))).call("web_search", {"query": "x"})
    blank = Tools(memory, FakeExecutor(), search=FakeSearch()).call("web_search", {"query": "  "})

    assert empty.ok and "見つからなかった" in empty.output
    assert not failed.ok and "検索サーバを起動できなかった" in failed.output
    assert not blank.ok


def test_web_tools_that_were_not_offered_are_refused(memory):
    tools = Tools(memory, FakeExecutor())

    for name, arguments in (("web_search", {"query": "x"}), ("web_fetch", {"url": "https://example.com"})):
        result = tools.call(name, arguments)
        assert not result.ok and "使えない" in result.output


def test_web_fetch_runs_the_reader_in_the_container_with_the_url_as_an_argument(tmp_path):
    executor = FakeExecutor(stdout="# 題名\n\n本文")
    tools = Tools(Memory(tmp_path / "m.md", limit=20), executor, cwd="/work/a", timeout=30, web=True)

    result = tools.call("web_fetch", {"url": "https://example.com/a?b=c"})

    # -I：作業フォルダにある同名のファイル（re.py など）を、読み込ませない。
    assert executor.calls[0]["argv"] == ["python", "-I", "-m", "poterie.webpage", "https://example.com/a?b=c"]
    assert result.ok and result.output == "# 題名\n\n本文"
    assert result.log == "https://example.com/a?b=c を読んだ（8 文字）。"


def test_web_fetch_cuts_long_pages_and_says_so(memory):
    tools = Tools(memory, FakeExecutor(stdout="あ" * 100), web=True, page_limit=40)

    result = tools.call("web_fetch", {"url": "https://example.com"})

    assert result.output.startswith("あ" * 40 + "\n")
    assert "60 文字" in result.output and "あ" * 41 not in result.output


def test_web_fetch_failure_is_returned_with_the_reason(memory):
    tools = Tools(memory, FakeExecutor(stderr="ページを取れなかった：Tunnel connection failed: 403 Forbidden", exit_code=1), web=True)

    result = tools.call("web_fetch", {"url": "https://blocked.example"})

    assert not result.ok and "403" in result.output


def test_web_fetch_with_an_old_image_tells_how_to_rebuild(memory):
    tools = Tools(memory, FakeExecutor(stderr="/usr/local/bin/python: No module named poterie.webpage", exit_code=1), web=True)

    result = tools.call("web_fetch", {"url": "https://example.com"})

    assert not result.ok and "poterie toolbox build" in result.output and "起動し直す" in result.output
    assert "No module named poterie.webpage" in result.output  # 実際のエラーも添える


def test_web_fetch_refuses_urls_that_are_not_http(memory):
    executor = FakeExecutor()

    result = Tools(memory, executor, web=True).call("web_fetch", {"url": "file:///etc/passwd"})

    assert not result.ok and executor.calls == []
