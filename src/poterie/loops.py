"""同じツールの呼び出しが続いているかを数える。モデルが同じところを回っているのを見つけるため。"""

import json


class Repeats:
    """直前と同じ呼び出し（同じ道具・同じ引数・同じ結果）が、何回続いたかを覚える。"""

    def __init__(self) -> None:
        self._last: str | None = None
        self._count = 0

    def count(self, tool: str, arguments: dict, output: str) -> int:
        """この呼び出しを数に入れ、続いた回数を返す。前と違えば 1 に戻る。"""
        key = json.dumps([tool, arguments, output], sort_keys=True, ensure_ascii=False)
        self._count = self._count + 1 if key == self._last else 1
        self._last = key
        return self._count
