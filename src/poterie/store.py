"""SQLite への保存。チャット、発言、操作の記録を全量残す。人間が削除したチャットの分だけ消える。

メモリ上にも開ける。シークレットのチャットを、ディスクに書かずに置くために使う。
"""

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from poterie.config import DEFAULT_PROJECT_ID

WORKING = "working"
DONE = "done"
INTERRUPTED = "interrupted"
WAITING = "waiting"  # モデルが人間に尋ねて、答えを待っている
FAILED = "failed"

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    state TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    context_used INTEGER,  -- 直前のモデル呼び出しで使ったトークン数。まだ呼んでいなければ NULL
    project_id TEXT NOT NULL DEFAULT 'default'  -- 属するプロジェクト。作ったあとは変えない
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES chats(id),
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    tool_calls TEXT,
    tool_call_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES chats(id),
    tool TEXT NOT NULL,
    args TEXT NOT NULL,
    result TEXT NOT NULL,
    ok INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
-- モデルに送るとき、どこまでの道具の結果を省くか。記録そのものは消さない。
CREATE TABLE IF NOT EXISTS trims (
    chat_id INTEGER PRIMARY KEY REFERENCES chats(id),
    until INTEGER NOT NULL,  -- この id の発言までを省く
    notes TEXT NOT NULL,     -- 省く前にモデルが書いた引き継ぎ。なければ空
    created_at TEXT NOT NULL
);
"""


def _add_missing_columns(db: sqlite3.Connection) -> None:
    """古い版が作った表に、あとから増えた列を足す。"""
    columns = {row[1] for row in db.execute("PRAGMA table_info(chats)")}
    if "context_used" not in columns:
        db.execute("ALTER TABLE chats ADD COLUMN context_used INTEGER")
    if "project_id" not in columns:
        # プロジェクトができる前のチャットは、すべて「既定」に属する。
        db.execute("ALTER TABLE chats ADD COLUMN project_id TEXT NOT NULL DEFAULT 'default'")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Store:
    """会話と操作の記録の置き場。スレッドをまたいで使える。

    ディスクの置き場は、呼び出しごとに接続を開く。
    メモリ上の置き場（in_memory）は、接続を閉じると中身が消えるので、1 つを開いたまま鍵をかけて使う。
    """

    def __init__(self, path: Path | None, first_id: int = 1):
        self._path = path and Path(path)
        self._kept: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        if self._path is None:
            self._kept = sqlite3.connect(":memory:", check_same_thread=False)
            self._kept.row_factory = sqlite3.Row
            self._kept.execute("PRAGMA temp_store = MEMORY")  # 並べ替えなどの一時領域も、ディスクに出さない
        else:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._write(lambda db: db.executescript(SCHEMA))
        self._write(_add_missing_columns)
        if first_id > 1:
            self._write(
                lambda db: db.execute(
                    "INSERT INTO sqlite_sequence (name, seq) VALUES ('chats', ?)", (first_id - 1,)
                )
            )

    @classmethod
    def in_memory(cls, first_id: int = 1) -> "Store":
        """ディスクに書かない置き場を作る。チャットの番号は first_id から振る。プロセスが終わると消える。"""
        return cls(None, first_id)

    @property
    def secret(self) -> bool:
        """ディスクに残らない置き場か。"""
        return self._path is None

    def create_chat(
        self, title: str, state: str = DONE, project_id: str = DEFAULT_PROJECT_ID
    ) -> int:
        """チャットを作り、その id を返す。"""
        now = _now()
        return self._write(
            lambda db: db.execute(
                "INSERT INTO chats (title, state, project_id, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (title, state, project_id, now, now),
            ).lastrowid
        )

    def get_chat(self, chat_id: int) -> dict | None:
        rows = self._read("SELECT * FROM chats WHERE id = ?", (chat_id,))
        return self._marked(rows[0]) if rows else None

    def list_chats(self, project_id: str | None = None) -> list[dict]:
        """新しいチャットから順に返す。project_id を渡すと、そのプロジェクトのものだけ。"""
        rows = self._read(
            "SELECT * FROM chats WHERE ?1 IS NULL OR project_id = ?1 ORDER BY id DESC",
            (project_id,),
        )
        return [self._marked(row) for row in rows]

    def _marked(self, chat: dict) -> dict:
        return chat | {"secret": self.secret}

    def set_state(self, chat_id: int, state: str, note: str = "") -> None:
        """状態と、それを説明する一行を更新する。"""
        self._write(
            lambda db: db.execute(
                "UPDATE chats SET state = ?, note = ?, updated_at = ? WHERE id = ?",
                (state, note, _now(), chat_id),
            )
        )

    def set_context_used(self, chat_id: int, tokens: int) -> None:
        """直前のモデル呼び出しで使ったトークン数を覚える。更新時刻は変えない。"""
        self._write(
            lambda db: db.execute(
                "UPDATE chats SET context_used = ? WHERE id = ?", (tokens, chat_id)
            )
        )

    def set_trim(self, chat_id: int, until: int, notes: str) -> None:
        """モデルに送るとき、until の発言までの道具の結果を省くことにする。前の位置は置き換える。"""
        self._write(
            lambda db: db.execute(
                "INSERT OR REPLACE INTO trims (chat_id, until, notes, created_at) VALUES (?, ?, ?, ?)",
                (chat_id, until, notes, _now()),
            )
        )

    def trim(self, chat_id: int) -> dict | None:
        """省いている位置と、そのときの引き継ぎ。省いていなければ None。"""
        rows = self._read("SELECT until, notes FROM trims WHERE chat_id = ?", (chat_id,))
        return rows[0] if rows else None

    def begin_work(self, chat_id: int) -> bool:
        """「作業中」に変える。すでに作業中なら何もせず False を返す。

        確認と更新を 1 文で行うので、同時に呼ばれても成功するのは 1 つだけ。
        """
        return self._write(
            lambda db: db.execute(
                "UPDATE chats SET state = ?, note = '', updated_at = ? WHERE id = ? AND state != ?",
                (WORKING, _now(), chat_id, WORKING),
            ).rowcount
            == 1
        )

    def interrupt_working(self) -> int:
        """「作業中」のチャットをすべて「中断」にし、その数を返す。"""
        return self._write(
            lambda db: db.execute(
                "UPDATE chats SET state = ?, updated_at = ? WHERE state = ?",
                (INTERRUPTED, _now(), WORKING),
            ).rowcount
        )

    def delete_chat(self, chat_id: int) -> bool:
        """チャットを、発言と操作の記録ごと消す。作業中なら何も消さず False を返す。

        確認と削除を 1 つのトランザクションで行うので、消している間に作業が始まることはない。
        """

        def delete(db: sqlite3.Connection) -> bool:
            deleted = db.execute(
                "DELETE FROM chats WHERE id = ? AND state != ?", (chat_id, WORKING)
            ).rowcount
            if deleted:
                db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
                db.execute("DELETE FROM operations WHERE chat_id = ?", (chat_id,))
                db.execute("DELETE FROM trims WHERE chat_id = ?", (chat_id,))
            return deleted == 1

        return self._write(delete)

    def delete_chats_of(self, project_id: str) -> int:
        """そのプロジェクトのチャットを、状態によらず記録ごと消し、その数を返す。プロジェクトを消すときに使う。"""

        def delete(db: sqlite3.Connection) -> int:
            chats = "SELECT id FROM chats WHERE project_id = ?"
            db.execute(f"DELETE FROM messages WHERE chat_id IN ({chats})", (project_id,))
            db.execute(f"DELETE FROM operations WHERE chat_id IN ({chats})", (project_id,))
            db.execute(f"DELETE FROM trims WHERE chat_id IN ({chats})", (project_id,))
            return db.execute("DELETE FROM chats WHERE project_id = ?", (project_id,)).rowcount

        return self._write(delete)

    def add_message(
        self,
        chat_id: int,
        role: str,
        content: str,
        tool_calls: list[dict] | None = None,
        tool_call_id: str | None = None,
    ) -> None:
        calls = json.dumps(tool_calls, ensure_ascii=False) if tool_calls else None
        self._write(
            lambda db: db.execute(
                "INSERT INTO messages (chat_id, role, content, tool_calls, tool_call_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (chat_id, role, content, calls, tool_call_id, _now()),
            )
        )

    def messages(self, chat_id: int) -> list[dict]:
        rows = self._read("SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))
        for row in rows:
            row["tool_calls"] = json.loads(row["tool_calls"]) if row["tool_calls"] else None
        return rows

    def add_operation(self, chat_id: int, tool: str, args: dict, result: str, ok: bool) -> None:
        """ツールを 1 回実行した記録を残す。"""
        self._write(
            lambda db: db.execute(
                "INSERT INTO operations (chat_id, tool, args, result, ok, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (chat_id, tool, json.dumps(args, ensure_ascii=False), result, int(ok), _now()),
            )
        )

    def operations(self, chat_id: int) -> list[dict]:
        rows = self._read("SELECT * FROM operations WHERE chat_id = ? ORDER BY id", (chat_id,))
        for row in rows:
            row["args"] = json.loads(row["args"])
            row["ok"] = bool(row["ok"])
        return rows

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        if self._kept is not None:
            with self._lock:
                yield self._kept
            return
        with closing(sqlite3.connect(self._path)) as db:
            db.row_factory = sqlite3.Row
            yield db

    def _write(self, action):
        with self._open() as db, db:
            return action(db)

    def _read(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._open() as db:
            return [dict(row) for row in db.execute(sql, params)]
