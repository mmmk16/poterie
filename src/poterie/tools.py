"""モデルに渡すツールの定義と、呼び出しの実行。"""

import difflib
from dataclasses import dataclass

from poterie.memory import Memory, MemoryTooLarge


@dataclass(frozen=True)
class ToolResult:
    """ツールを 1 回実行した結果。output はモデルに返し、log は操作の記録に残す。"""

    ok: bool
    output: str
    log: str


def _failure(reason: str) -> ToolResult:
    return ToolResult(ok=False, output=reason, log=reason)


class Tools:
    """エージェントが使えるツールの一覧。"""

    def __init__(self, memory: Memory):
        self._memory = memory
        self._handlers = {"memory_update": self._memory_update}

    def definitions(self) -> list[dict]:
        """OpenAI 互換の形式でツール定義を返す。"""
        return [
            {
                "type": "function",
                "function": {
                    "name": "memory_update",
                    "description": (
                        "memory.md の全文を書き換える。会話をまたいで覚えておくことだけを書く。"
                        f"上限は {self._memory.limit} 文字。今の内容に足す場合も、全文を渡すこと。"
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string", "description": "memory.md の新しい全文"}
                        },
                        "required": ["text"],
                    },
                },
            }
        ]

    def call(self, name: str, arguments: dict) -> ToolResult:
        """ツールを実行する。失敗は例外にせず、結果としてモデルに返す。"""
        handler = self._handlers.get(name)
        if handler is None:
            return _failure(f"{name} というツールはない。")
        try:
            return handler(arguments)
        except Exception as error:  # 記録と会話の並びを保つため、想定外の失敗も結果として返す
            return _failure(f"{name} の実行に失敗した：{error}")

    def _memory_update(self, arguments: dict) -> ToolResult:
        text = arguments.get("text")
        if not isinstance(text, str):
            return _failure("引数 text（文字列）が必要。")
        before = self._memory.read()
        try:
            self._memory.write(text)
        except MemoryTooLarge as error:
            return _failure(str(error))
        diff = difflib.unified_diff(
            before.splitlines(), text.splitlines(), "更新前", "更新後", lineterm=""
        )
        return ToolResult(
            ok=True,
            output=f"memory.md を更新した（{len(text)}/{self._memory.limit} 文字）。",
            log="\n".join(diff),
        )
