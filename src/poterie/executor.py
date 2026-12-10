"""コマンドの実行先。隔離された環境で 1 つ実行し、結果を受け取る口。"""

import time
from dataclasses import dataclass
from typing import Protocol

import httpx

HTTP_MARGIN_SECONDS = 10


@dataclass(frozen=True)
class ExecResult:
    """コマンドを 1 つ実行した結果。"""

    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool


class ExecutorUnavailable(Exception):
    """実行先に頼めない。理由は人間とモデルの両方に見せる。"""


class Executor(Protocol):
    """コマンドの実行先。"""

    def run(
        self, argv: list[str], stdin: str | None = None, cwd: str | None = None, timeout: float = 60
    ) -> ExecResult: ...


class Unavailable:
    """実行先がないときの代役。何を頼まれても、理由を添えて断る。"""

    def __init__(self, reason: str):
        self.reason = reason

    def run(self, argv, stdin=None, cwd=None, timeout=60) -> ExecResult:
        raise ExecutorUnavailable(self.reason)


class HTTPExecutor:
    """ツール用コンテナの /exec を HTTP で呼ぶ実行先。"""

    def __init__(self, base_url: str, token: str, client: httpx.Client | None = None):
        self._base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._client = client or httpx.Client()

    def run(
        self, argv: list[str], stdin: str | None = None, cwd: str | None = None, timeout: float = 60
    ) -> ExecResult:
        """コマンドを実行する。HTTP の待ち時間は、実行の制限時間より長く取る。"""
        body = {"argv": argv, "stdin": stdin, "cwd": cwd, "timeout": timeout}
        response = self._request("POST", "/exec", json=body, timeout=timeout + HTTP_MARGIN_SECONDS)
        return ExecResult(**response.json())

    def wait_until_ready(self, seconds: float = 15, interval: float = 0.3) -> None:
        """コンテナ内のサーバが応えるまで待つ。時間切れなら ExecutorUnavailable。"""
        deadline = time.monotonic() + seconds
        while True:
            try:
                self._request("GET", "/health", timeout=2)
                return
            except ExecutorUnavailable:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(interval)

    def _request(self, method: str, path: str, **options) -> httpx.Response:
        try:
            response = self._client.request(
                method, self._base_url + path, headers=self._headers, **options
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise ExecutorUnavailable(f"ツール用コンテナに繋がらない：{error}") from None
        return response
