"""推論サーバ（llama-server）の起動と停止。

コアの起動時に、推論サーバが動いていなければ立てる。既に動いていれば、それを使い、止めない。
"""

import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from poterie.config import LLMSettings

EXECUTABLE = "llama-server"
FALLBACK_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin")  # アプリから起動されると PATH が通っていない
READY_TIMEOUT_SECONDS = 180  # 大きなモデルの読み込みを待つ上限
POLL_SECONDS = 0.5
STOP_WAIT_SECONDS = 10
LOG_TAIL_LINES = 5


class CannotLaunch(Exception):
    """推論サーバを起動できない。文面は人間に見せる理由。"""


def _which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidates = (Path(folder) / name for folder in FALLBACK_FOLDERS)
    return next((str(path) for path in candidates if path.exists()), None)


def command(
    settings: LLMSettings, url: str, which: Callable[[str], str | None] | None = None
) -> list[str]:
    """llama-server を起動するコマンドを組み立てる。待ち受ける場所は、コアが繋ぐ url に合わせる。"""
    if settings.model is None:
        raise CannotLaunch("モデルが設定されていない。config.toml の [llm] に model を書くこと。")
    if not settings.model.is_file():
        raise CannotLaunch(f"モデルファイルがない：{settings.model}")
    executable = (which or _which)(EXECUTABLE)
    if executable is None:
        raise CannotLaunch(f"{EXECUTABLE} が見つからない。")
    target = urlsplit(url)
    return [
        executable,
        *["--model", str(settings.model)],
        *["--host", target.hostname, "--port", str(target.port)],
        # コンテキストを指定しないと、モデルの最大長で確保されてメモリを使い切る。
        *["--ctx-size", str(settings.context), "--parallel", str(settings.parallel)],
        *["--reasoning", "on" if settings.reasoning else "off"],
        # コアは要求に温度などを入れないので、ここで渡した値がそのまま効く。
        *["--temp", str(settings.temperature), "--top-p", str(settings.top_p)],
        *["--top-k", str(settings.top_k), "--presence-penalty", str(settings.presence_penalty)],
    ]


def _spawn(argv: list[str], log_path: Path) -> subprocess.Popen:
    """出力をファイルに流して起動する。llama-server の出力は多いので、画面には出さない。"""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        return subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT
        )


class LLMServer:
    """推論サーバの面倒を見る。自分で立てたものだけを止める。"""

    def __init__(
        self,
        settings: LLMSettings,
        url: str,
        log_path: Path,
        spawn: Callable[[list[str], Path], subprocess.Popen] = _spawn,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        which: Callable[[str], str | None] | None = None,
    ):
        self._settings = settings
        self._url = url.rstrip("/")
        self._log_path = log_path
        self._spawn = spawn
        self._client = client or httpx.Client(timeout=2)
        self._sleep = sleep
        self._which = which
        self._process: subprocess.Popen | None = None
        self._problem = ""  # 起動できなかった理由
        self._context_size: int | None = None

    def launch(self) -> None:
        """動いていなければ立てる。モデルの読み込みは待たない。"""
        if self._is_ready():
            return
        try:
            self._process = self._spawn(
                command(self._settings, self._url, self._which), self._log_path
            )
        except (CannotLaunch, OSError) as error:
            self._problem = f"推論サーバを起動できなかった。{error}"

    def wait_until_ready(self, should_stop: Callable[[], bool] = lambda: False) -> None:
        """立てたサーバが応えるまで待つ。落ちた、時間切れ、止めるよう言われた、のどれかでも戻る。"""
        for _ in range(int(READY_TIMEOUT_SECONDS / POLL_SECONDS)):
            if self._process is None or self._process.poll() is not None:
                return
            if should_stop() or self._is_ready():
                return
            self._sleep(POLL_SECONDS)

    def note(self) -> str:
        """推論サーバが使えない理由。使えるなら空。そのつど確かめる。"""
        if self._is_ready():
            return ""
        if self._problem:
            return self._problem
        if self._process is None:
            return f"推論サーバに繋がらない（{self._url}）。"
        if self._process.poll() is None:
            return "モデルを読み込んでいる。"
        return f"推論サーバが終了した。{self._log_tail()}"

    def context_size(self) -> int | None:
        """実際に確保されたコンテキストの大きさ（トークン数）。まだ応えなければ None。

        設定値ではなく推論サーバに尋ねる。起動中は変わらないので、分かったら覚えておく。
        """
        if self._context_size is None:
            try:
                props = self._client.get(f"{self._url}/props").json()
                size = props["default_generation_settings"]["n_ctx"]
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                return None
            self._context_size = size if isinstance(size, int) and size > 0 else None
        return self._context_size

    def stop(self) -> None:
        """自分で立てたサーバを止める。もとから動いていたものには触らない。"""
        if self._process is None or self._process.poll() is not None:
            return
        self._process.terminate()
        try:
            self._process.wait(timeout=STOP_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            self._process.kill()

    def _is_ready(self) -> bool:
        """読み込みが済んで応えられるか。読み込み中は 503 が返る。"""
        try:
            return self._client.get(f"{self._url}/health").status_code == 200
        except httpx.HTTPError:
            return False

    def _log_tail(self) -> str:
        try:
            lines = self._log_path.read_text(errors="replace").splitlines()
        except OSError:
            return ""
        return "\n".join(lines[-LOG_TAIL_LINES:])
