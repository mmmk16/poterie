"""モデルに渡すツールの定義と、呼び出しの実行。"""

import difflib
from dataclasses import dataclass

from poterie.executor import Executor, ExecutorUnavailable, ExecResult
from poterie.memory import Memory, MemoryTooLarge

# パスは引数（$1）として渡す。モデルが渡した文字列から、シェルの文を組み立てない。
WRITE_SCRIPT = 'mkdir -p -- "$(dirname -- "$1")" && cat > "$1"'


@dataclass(frozen=True)
class ToolResult:
    """ツールを 1 回実行した結果。output はモデルに返し、log は操作の記録に残す。"""

    ok: bool
    output: str
    log: str


ASK_USER = "ask_user"
MEMORY_UPDATE = "memory_update"
ASKED = "質問を利用者に伝えた。答えは利用者の次の発言で届く。それまで作業を進めないこと。"


def _failure(reason: str) -> ToolResult:
    return ToolResult(ok=False, output=reason, log=reason)


def _definition(name: str, description: str, parameters: dict[str, str]) -> dict:
    """OpenAI 互換のツール定義を作る。引数はすべて必須の文字列。"""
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
                "required": list(parameters),
            },
        },
    }


class Tools:
    """エージェントが使えるツールの一覧。コマンドとファイル操作は executor の中で行う。

    memory は、このツールが書く覚え書き。None なら（シークレットなプロジェクト）、memory_update はない。
    """

    def __init__(
        self,
        memory: Memory | None,
        executor: Executor,
        cwd: str | None = None,
        timeout: float = 60,
        output_limit: int = 20000,
    ):
        self.memory = memory
        self._executor = executor
        self._cwd = cwd
        self._timeout = timeout
        self._output_limit = output_limit
        self._handlers = {
            MEMORY_UPDATE: (self._memory_update, ["text"]),
            "shell": (self._shell, ["command"]),
            "read_file": (self._read_file, ["path"]),
            "write_file": (self._write_file, ["path", "content"]),
            ASK_USER: (self._ask_user, ["question"]),
        }

    def definitions(self) -> list[dict]:
        """OpenAI 互換の形式でツール定義を返す。覚え書きがなければ、memory_update を除く。"""
        return ([] if self.memory is None else [self._memory_definition()]) + [
            _definition(
                "shell",
                "隔離されたコンテナの中で、シェルのコマンドを 1 つ実行する。"
                f"制限時間は {self._timeout} 秒。",
                {"command": "sh -c に渡すコマンド"},
            ),
            _definition("read_file", "ファイルの中身を読む。", {"path": "読むファイルのパス"}),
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

    def call(self, name: str, arguments: dict) -> ToolResult:
        """ツールを実行する。失敗は例外にせず、結果としてモデルに返す。

        覚え書きがなければ、渡していない memory_update をモデルが呼んでも、断る。
        """
        if self.memory is None and name == MEMORY_UPDATE:
            return _failure("このチャットには覚え書きがないので、memory_update は使えない。")
        if name not in self._handlers:
            return _failure(f"{name} というツールはない。")
        handler, required = self._handlers[name]
        for key in required:
            if not isinstance(arguments.get(key), str):
                return _failure(f"引数 {key}（文字列）が必要。")
        try:
            return handler(**{key: arguments[key] for key in required})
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

    def _shell(self, command: str) -> ToolResult:
        result = self._run(["sh", "-c", command])
        output = self._describe(result)
        return ToolResult(ok=_succeeded(result), output=output, log=f"$ {command}\n{output}")

    def _read_file(self, path: str) -> ToolResult:
        result = self._run(["cat", "--", path])
        if not _succeeded(result):
            return _failure(self._describe(result))
        return ToolResult(ok=True, output=self._shorten(result.stdout), log=f"{path} を読んだ。")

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

    def _shorten(self, text: str) -> str:
        """長すぎる出力は中ほどを省く。先頭と末尾に手がかりが多いため。"""
        if len(text) <= self._output_limit:
            return text
        half = max(self._output_limit // 2, 1)
        omitted = len(text) - half * 2
        return f"{text[:half]}\n…（{omitted} 文字を省いた）…\n{text[-half:]}"


def _succeeded(result: ExecResult) -> bool:
    return result.exit_code == 0 and not result.timed_out
