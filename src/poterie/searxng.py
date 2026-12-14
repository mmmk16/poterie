"""検索サーバ（SearXNG）のコンテナ。コアだけが、ホストの 127.0.0.1 から呼ぶ。

全プロジェクトで 1 つを共用する。保存場所を付けないので、検索語はコンテナに残らない。
"""

import secrets
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from poterie.files import write_atomically
from poterie.sandbox import DockerError, Runner, run_docker

NAME = "poterie-searxng"
IMAGE = "docker.io/searxng/searxng:latest"
PORT = 8080
SETTINGS_PATH_IN_CONTAINER = "/etc/searxng/settings.yml"
# JSON の出力は、既定では無効。limiter は、続けて検索するエージェントを弾くので切る。
SETTINGS = """\
use_default_settings: true
server:
  secret_key: "{key}"
  limiter: false
search:
  formats:
    - html
    - json
"""
WAIT_INTERVAL = 0.5


def _answers(url: str) -> bool:
    try:
        return httpx.get(url, timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


class Searxng:
    """検索サーバのコンテナを立てる・消す。"""

    def __init__(
        self,
        settings_path: Path,
        runner: Runner = run_docker,
        is_ready: Callable[[str], bool] = _answers,
        wait_seconds: float = 30,
    ):
        self._settings_path = settings_path
        self._run = runner
        self._is_ready = is_ready
        self._wait_seconds = wait_seconds

    def start(self) -> str:
        """コンテナを立て、繋ぐ先の URL を返す。前回の残りは先に消す。応答しなければ DockerError。

        イメージが手元になければ、docker が取りに行く。初回は時間がかかる。
        """
        self._remove()
        write_atomically(self._settings_path, SETTINGS.format(key=secrets.token_hex(32)))
        mount = f"{self._settings_path}:{SETTINGS_PATH_IN_CONTAINER}:ro"
        self._run(["run", "-d", "--name", NAME, "-p", f"127.0.0.1::{PORT}", "-v", mount, IMAGE])
        try:
            url = f"http://{self._published_address()}"
            self._wait(url)
        except BaseException:
            self._remove()
            raise
        return url

    def stop(self) -> None:
        """コンテナと設定ファイルを消す。もともと無くても構わない。"""
        self._remove()
        self._settings_path.unlink(missing_ok=True)

    def _remove(self) -> None:
        try:
            self._run(["rm", "-f", NAME])
        except DockerError:
            pass

    def _published_address(self) -> str:
        lines = self._run(["port", NAME, f"{PORT}/tcp"]).split()
        if not lines:
            raise DockerError("検索サーバの公開ポートを読み取れない。")
        return lines[0]

    def _wait(self, url: str) -> None:
        deadline = time.monotonic() + self._wait_seconds
        while not self._is_ready(url):
            if time.monotonic() >= deadline:
                raise DockerError("検索サーバ（SearXNG）が応答しなかった。")
            time.sleep(WAIT_INTERVAL)
