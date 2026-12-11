"""SQLite への保存。チャット、発言、操作の記録を全量残す。人間が削除したチャットの分だけ消える。"""

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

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
    context_used INTEGER  -- 直前のモデル呼び出しで使ったトークン数。まだ呼んでいなければ NULL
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
"""


def _add_missing_columns(db: sqlite3.Connection) -> None:
    """古い版が作った表に、あとから増えた列を足す。"""
    columns = {row[1] for row in db.execute("PRAGMA table_info(chats)")}
    if "context_used" not in columns:
        db.execute("ALTER TABLE chats ADD COLUMN context_used INTEGER")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Store:
    """会話と操作の記録の置き場。呼び出しごとに接続を開くので、スレッドをまたいで使える。"""

    def __init__(self, path: Path):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._write(lambda db: db.executescript(SCHEMA))
        self._write(_add_missing_columns)

    def create_chat(self, title: str, state: str = DONE) -> int:
        """チャットを作り、その id を返す。"""
        now = _now()
        return self._write(
            lambda db: db.execute(
                "INSERT INTO chats (title, state, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (title, state, now, now),
            ).lastrowid
        )

    def get_chat(self, chat_id: int) -> dict | None:
        rows = self._read("SELECT * FROM chats WHERE id = ?", (chat_id,))
        return rows[0] if rows else None

    def list_chats(self) -> list[dict]:
        """新しいチャットから順に返す。"""
        return self._read("SELECT * FROM chats ORDER BY id DESC")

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
            return deleted == 1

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

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path)
        db.row_factory = sqlite3.Row
        return db

    def _write(self, action):
        with closing(self._connect()) as db, db:
            return action(db)

    def _read(self, sql: str, params: tuple = ()) -> list[dict]:
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute(sql, params)]
