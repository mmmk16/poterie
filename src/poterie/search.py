"""Web 検索。検索サーバ（SearXNG）を、最初に使うときに立てて呼ぶ。"""

import threading
from dataclasses import dataclass
from typing import Protocol

import httpx

MAX_RESULTS = 5
EXCERPT_LIMIT = 300
TIMEOUT_SECONDS = 30
STOPPED = "コアが終了するところなので、検索できない。"


class SearchError(Exception):
    """検索できなかった。文面は、モデルと人間に見せる理由。"""


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    content: str  # 検索エンジンが返した抜粋


class Server(Protocol):
    """検索サーバ。Searxng が満たす。"""

    def start(self) -> str: ...
    def stop(self) -> None: ...


class WebSearch:
    """検索語を渡すと、上位の結果を返す。繋ぐ先は検索サーバだけで、モデルは選べない。"""

    def __init__(self, server: Server, client: httpx.Client | None = None):
        self._server = server
        self._client = client or httpx.Client()
        self._lock = threading.Lock()
        self._url: str | None = None
        self._stopped = False

    def search(self, query: str) -> list[SearchResult]:
        """検索する。失敗は SearchError。"""
        url = self._start()
        try:
            response = self._client.get(
                f"{url}/search", params={"q": query, "format": "json"}, timeout=TIMEOUT_SECONDS
            )
            response.raise_for_status()
            found = response.json()["results"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise SearchError(f"検索サーバから結果を受け取れなかった：{error}") from None
        return [
            SearchResult(
                title=str(item.get("title") or ""),
                url=str(item.get("url") or ""),
                content=str(item.get("content") or "")[:EXCERPT_LIMIT],
            )
            for item in found[:MAX_RESULTS]
        ]

    def stop(self) -> None:
        """立てていれば消す。以後は立て直さない。"""
        with self._lock:
            self._stopped = True
            if self._url is not None:
                self._server.stop()
                self._url = None

    def _start(self) -> str:
        # 複数のチャットが同時に検索しても、立てるのは 1 回だけ。
        with self._lock:
            if self._stopped:
                raise SearchError(STOPPED)
            if self._url is None:
                try:
                    self._url = self._server.start()
                except Exception as error:  # 理由が何であれ、対話は続けられるようにする
                    raise SearchError(f"検索サーバを起動できなかった。{error}") from None
            return self._url
