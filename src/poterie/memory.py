"""memory.md の読み書き。毎回モデルに渡す文脈なので、大きさに上限がある。"""

from pathlib import Path

from poterie.files import write_atomically


class MemoryTooLarge(ValueError):
    """上限を超える内容を書こうとした。"""


class Memory:
    """会話をまたいで覚えておくことを書いた 1 つの Markdown ファイル。"""

    def __init__(self, path: Path, limit: int):
        self._path = Path(path)
        self.limit = limit

    def read(self) -> str:
        """中身を返す。ファイルがなければ空文字列。"""
        return self._path.read_text(encoding="utf-8") if self._path.exists() else ""

    def delete(self) -> None:
        """ファイルを消す。プロジェクトを削除するときに使う。空になった置き場のフォルダも消す。"""
        self._path.unlink(missing_ok=True)
        try:
            self._path.parent.rmdir()
        except OSError:
            pass  # ほかのファイルがある（「既定」の置き場はデータ置き場そのもの）か、もともとない

    def write(self, text: str) -> None:
        """全文を書き換える。上限を超える場合は拒否し、ファイルは変えない。"""
        if len(text) > self.limit:
            raise MemoryTooLarge(
                f"{len(text)} 文字あり、上限の {self.limit} 文字を超えている。"
                "内容を整理して短くしてから書き直すこと。"
            )
        write_atomically(self._path, text)
