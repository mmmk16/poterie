"""接続情報ファイル。コアが決めたポートとトークンを、アプリと CLI に伝える。"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from poterie.files import write_atomically


@dataclass(frozen=True)
class Connection:
    """コアへの繋ぎ方。"""

    port: int
    token: str

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def write(path: Path, port: int, token: str) -> None:
    """持ち主だけが読めるファイルとして書く。"""
    write_atomically(path, json.dumps(asdict(Connection(port, token))), mode=0o600)


def read(path: Path) -> Connection | None:
    """接続情報を読む。ファイルがなければ None。"""
    if not path.exists():
        return None
    return Connection(**json.loads(path.read_text()))
