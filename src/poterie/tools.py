"""モデルに渡すツールの定義と、呼び出しの実行。"""

import difflib
import re
from dataclasses import dataclass
from typing import Protocol

from poterie import pdf
from poterie.executor import Executor, ExecutorUnavailable, ExecResult
from poterie.memory import Memory, MemoryTooLarge
from poterie.search import SearchError, SearchResult

# パスは引数（$1）として渡す。モデルが渡した文字列から、シェルの文を組み立てない。
WRITE_SCRIPT = 'mkdir -p -- "$(dirname -- "$1")" && cat > "$1"'


@dataclass(frozen=True)
class ToolResult:
    """ツールを 1 回実行した結果。output はモデルに返し、log は操作の記録に残す。"""

    ok: bool
    output: str
    log: str


class Search(Protocol):
    """Web 検索。WebSearch が満たす。"""

    def search(self, query: str) -> list[SearchResult]: ...


ASK_USER = "ask_user"
MEMORY_UPDATE = "memory_update"
WEB_SEARCH = "web_search"
WEB_FETCH = "web_fetch"
# コンテナの中で、ページを取って本文だけを出すコマンド。URL は引数として渡す。
# -I：作業フォルダにある同名のファイル（re.py など）を、読み込ませない。
FETCH_COMMAND = ["python", "-I", "-m", "poterie.webpage"]
# コンテナの中で、PDF を文章にして出すコマンド。あとに、パス・ページ・文字数の上限を続ける。
PDF_COMMAND = ["python", "-I", "-m", "poterie.pdf"]
OLD_IMAGE = "ツール用コンテナのイメージが古い。`poterie toolbox build` で作り直し、アプリを起動し直すこと。"
# 省いてよい引数。ここにないものは、すべて必須。
OPTIONAL = {"read_file": ("pages",)}
ASKED = "質問を利用者に伝えた。答えは利用者の次の発言で届く。それまで作業を進めないこと。"


def _failure(reason: str) -> ToolResult:
    return ToolResult(ok=False, output=reason, log=reason)


def _definition(name: str, description: str, parameters: dict[str, str]) -> dict:
    """OpenAI 互換のツール定義を作る。引数は文字列で、OPTIONAL にないものは必須。"""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {
                    key: {"type": "string", "description": text} for key, text in parameters.items()
                },
                "required": [key for key in parameters if key not in OPTIONAL.get(name, ())],
            },
        },
    }


class Tools:
    """エージェントが使えるツールの一覧。コマンドとファイル操作は executor の中で行う。

    memory は、このツールが書く覚え書き。None なら（シークレットなプロジェクト）、memory_update はない。
    search は Web 検索。None なら web_search はない。web が偽なら（外へ出られない）、web_fetch はない。
    """

    def __init__(
        self,
        memory: Memory | None,
        executor: Executor,
        cwd: str | None = None,
        timeout: float = 60,
        output_limit: int = 20000,
        search: Search | None = None,
        web: bool = False,
        page_limit: int = 6000,
        pdf_limit: int = 24000,
    ):
        self.memory = memory
        self._executor = executor
        self._cwd = cwd
        self._timeout = timeout
        self._output_limit = output_limit
        self._search = search
        self._web = web
        self._page_limit = page_limit
        self._pdf_limit = pdf_limit
        self._handlers = {
            MEMORY_UPDATE: (self._memory_update, ["text"]),
            "shell": (self._shell, ["command"]),
            "read_file": (self._read_file, ["path"]),
            "write_file": (self._write_file, ["path", "content"]),
            ASK_USER: (self._ask_user, ["question"]),
            WEB_SEARCH: (self._web_search, ["query"]),
            WEB_FETCH: (self._web_fetch, ["url"]),
        }

    def definitions(self) -> list[dict]:
        """OpenAI 互換の形式でツール定義を返す。このプロジェクトで使えないものは除く。"""
        return ([] if self.memory is None else [self._memory_definition()]) + self._web_definitions() + [
            _definition(
                "shell",
                "隔離されたコンテナの中で、シェルのコマンドを 1 つ実行する。"
                f"制限時間は {self._timeout} 秒。",
                {"command": "sh -c に渡すコマンド"},
            ),
            _definition(
                "read_file",
                "ファイルの中身を読む。PDF は、文章にして返す。"
                f"長い PDF は、{self._pdf_limit} 文字に収まるページの切れ目で区切る。",
                {
                    "path": "読むファイルのパス",
                    "pages": "PDF で読むページ（例：5、11-20、11-）。省くと、先頭から。",
                },
            ),
            _definition(
                "write_file",
                "ファイルを作るか、全文を書き換える。途中のフォルダがなければ作る。",
                {"path": "書くファイルのパス", "content": "ファイルの新しい全文"},
            ),
            _definition(
                ASK_USER,
                "利用者に質問して、作業を止める。進め方が決まらないときだけ使う。"
                "答えは、利用者の次の発言で届く。",
                {"question": "利用者に見せる質問の文"},
            ),
        ]

    def _memory_definition(self) -> dict:
        return _definition(
            MEMORY_UPDATE,
            "memory.md の全文を書き換える。会話をまたいで覚えておくことだけを書く。"
            f"上限は {self.memory.limit} 文字。今の内容に足す場合も、全文を渡すこと。",
            {"text": "memory.md の新しい全文"},
        )

    def _web_definitions(self) -> list[dict]:
        search = _definition(
            WEB_SEARCH,
            "Web を検索する。上位の結果の、題名・URL・抜粋を返す。"
            "本文を読むには、結果の URL を web_fetch に渡す。",
            {"query": "検索語"},
        )
        fetch = _definition(
            WEB_FETCH,
            "Web ページを取り、本文の文章を返す（HTML ではない）。"
            f"長いページは、先頭の {self._page_limit} 文字まで。",
            {"url": "読むページの URL（http か https）"},
        )
        return ([search] if self._search else []) + ([fetch] if self._web else [])

    def call(self, name: str, arguments: dict) -> ToolResult:
        """ツールを実行する。失敗は例外にせず、結果としてモデルに返す。

        渡していないツールをモデルが呼んでも、断る。
        """
        if self.memory is None and name == MEMORY_UPDATE:
            return _failure("このチャットには覚え書きがないので、memory_update は使えない。")
        if (name == WEB_SEARCH and not self._search) or (name == WEB_FETCH and not self._web):
            return _failure(f"このプロジェクトでは、{name} は使えない。")
        if name not in self._handlers:
            return _failure(f"{name} というツールはない。")
        handler, required = self._handlers[name]
        for key in required:
            if not isinstance(arguments.get(key), str):
                return _failure(f"引数 {key}（文字列）が必要。")
        # 省いてよい引数は、数で渡されても受ける（ページを 5 と書くモデルがいる）。
        given = required + [key for key in OPTIONAL.get(name, ()) if type(arguments.get(key)) in (str, int)]
        try:
            return handler(**{key: str(arguments[key]) for key in given})
        except ExecutorUnavailable as error:
            return _failure(f"実行できない：{error}")
        except Exception as error:  # 記録と会話の並びを保つため、想定外の失敗も結果として返す
            return _failure(f"{name} の実行に失敗した：{error}")

    def _memory_update(self, text: str) -> ToolResult:
        before = self.memory.read()
        try:
            self.memory.write(text)
        except MemoryTooLarge as error:
            return _failure(str(error))
        diff = difflib.unified_diff(
            before.splitlines(), text.splitlines(), "更新前", "更新後", lineterm=""
        )
        return ToolResult(
            ok=True,
            output=f"memory.md を更新した（{len(text)}/{self.memory.limit} 文字）。",
            log="\n".join(diff),
        )

    def _ask_user(self, question: str) -> ToolResult:
        """質問を受け取るだけ。人間に見せて待つのは、エージェントループの役目。"""
        if not question.strip():
            return _failure("質問の文が空。")
        return ToolResult(ok=True, output=ASKED, log=question)

    def _web_search(self, query: str) -> ToolResult:
        if not query.strip():
            return _failure("検索語が空。")
        try:
            found = self._search.search(query)
        except SearchError as error:
            return _failure(str(error))
        lines = [
            line
            for number, item in enumerate(found, start=1)
            for line in (f"{number}. {item.title}", f"   {item.url}", f"   {item.content}")
            if line.strip()
        ]
        output = "\n".join(lines) or "結果は見つからなかった。検索語を変えて試すこと。"
        return ToolResult(ok=True, output=output, log=f"検索：{query}\n{output}")

    def _web_fetch(self, url: str) -> ToolResult:
        if not re.match(r"https?://", url):
            return _failure(f"http か https の URL を渡すこと：{url}")
        result = self._run(FETCH_COMMAND + [url])
        if not _succeeded(result):
            return _failure(self._describe_own(result))
        text = result.stdout
        output = text
        if len(text) > self._page_limit:
            rest = len(text) - self._page_limit
            output = f"{text[: self._page_limit]}\n…（残りの {rest} 文字を省いた）…"
        return ToolResult(ok=True, output=output, log=f"{url} を読んだ（{len(text)} 文字）。")

    def _shell(self, command: str) -> ToolResult:
        result = self._run(["sh", "-c", command])
        output = self._describe(result)
        return ToolResult(ok=_succeeded(result), output=output, log=f"$ {command}\n{output}")

    def _read_file(self, path: str, pages: str = "") -> ToolResult:
        if pdf.is_pdf(path):
            return self._read_pdf(path, pages)
        result = self._run(["cat", "--", path])
        if not _succeeded(result):
            return _failure(self._describe(result))
        return ToolResult(ok=True, output=self._shorten(result.stdout), log=f"{path} を読んだ。")

    def _read_pdf(self, path: str, pages: str) -> ToolResult:
        """長さは、コンテナの側でページの切れ目に合わせて切る。ここでは縮めない。

        上限は 21,000 トークンほど（日本語で 1 文字が約 0.9 トークン）。コンテキストが 131,072 なら 6 分の 1。
        小さくすると、長い PDF を読み切る前に、周回の上限が来る。
        """
        result = self._run(PDF_COMMAND + [path, pages.strip(), str(self._pdf_limit)])
        if not _succeeded(result):
            return _failure(self._describe_own(result))
        summary = result.stdout.partition("\n")[0]
        return ToolResult(ok=True, output=result.stdout, log=f"{path} を読んだ（PDF、{summary}）")

    def _write_file(self, path: str, content: str) -> ToolResult:
        result = self._run(["sh", "-c", WRITE_SCRIPT, "sh", path], stdin=content)
        if not _succeeded(result):
            return _failure(self._describe(result))
        message = f"{path} に書いた（{len(content)} 文字）。"
        return ToolResult(ok=True, output=message, log=message)

    def _run(self, argv: list[str], stdin: str | None = None) -> ExecResult:
        return self._executor.run(argv, stdin=stdin, cwd=self._cwd, timeout=self._timeout)

    def _describe(self, result: ExecResult) -> str:
        """実行結果を、モデルと人間が読める文章にまとめる。"""
        lines = []
        if result.timed_out:
            lines.append(f"制限時間（{self._timeout} 秒）を超えたので止めた。")
        else:
            lines.append(f"終了コード: {result.exit_code}")
        if result.stdout:
            lines += ["標準出力:", self._shorten(result.stdout)]
        if result.stderr:
            lines += ["標準エラー:", self._shorten(result.stderr)]
        return "\n".join(lines)

    def _describe_own(self, result: ExecResult) -> str:
        """poterie 自身のコマンドの失敗。部品が見つからないのは、イメージが古いため。"""
        text = self._describe(result)
        return f"{OLD_IMAGE}\n{text}" if "No module named" in result.stderr else text

    def _shorten(self, text: str) -> str:
        """長すぎる出力は中ほどを省く。先頭と末尾に手がかりが多いため。"""
        if len(text) <= self._output_limit:
            return text
        half = max(self._output_limit // 2, 1)
        omitted = len(text) - half * 2
        return f"{text[:half]}\n…（{omitted} 文字を省いた）…\n{text[-half:]}"


def _succeeded(result: ExecResult) -> bool:
    return result.exit_code == 0 and not result.timed_out
