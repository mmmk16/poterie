"""作業中のチャットの途中経過。メモリに置き、完成した発言だけを記録（SQLite）に書く。"""

import threading


class Progress:
    """チャットごとの「いまできているところ」と、止める印。

    エージェントのスレッドが書き、API のスレッドが読むので、鍵をかける。
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._working: dict[int, dict[str, str]] = {}
        self._stopping: set[int] = set()

    def begin(self, chat_id: int) -> None:
        with self._lock:
            self._working[chat_id] = {"text": "", "activity": ""}

    def end(self, chat_id: int) -> None:
        """作業が終わった。途中経過と止める印を消す。"""
        with self._lock:
            self._working.pop(chat_id, None)
            self._stopping.discard(chat_id)

    def append(self, chat_id: int, text: str) -> None:
        """モデルの答えの続きを足す。"""
        with self._lock:
            if chat_id in self._working:
                self._working[chat_id]["text"] += text

    def reset_text(self, chat_id: int) -> None:
        """答えを空にする。発言として記録したあとと、次の周の前に呼ぶ。"""
        with self._lock:
            if chat_id in self._working:
                self._working[chat_id]["text"] = ""

    def set_activity(self, chat_id: int, activity: str) -> None:
        """いましていること（実行中のツールなど）を書く。していなければ空。"""
        with self._lock:
            if chat_id in self._working:
                self._working[chat_id]["activity"] = activity

    def get(self, chat_id: int) -> dict[str, str] | None:
        """途中経過を返す。作業中でなければ None。"""
        with self._lock:
            current = self._working.get(chat_id)
            return dict(current) if current else None

    def request_stop(self, chat_id: int) -> bool:
        """止める印を立てる。作業中でなければ何もせず、偽を返す。"""
        with self._lock:
            if chat_id not in self._working:
                return False
            self._stopping.add(chat_id)
            return True

    def stop_requested(self, chat_id: int) -> bool:
        with self._lock:
            return chat_id in self._stopping
