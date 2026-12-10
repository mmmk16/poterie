"""ツール用コンテナの中で動く HTTP サーバ。頼まれたコマンドを 1 つ実行して結果を返す。"""

import os
import signal
import subprocess
import threading

import uvicorn
from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from poterie.auth import bearer_guard

PORT = 8000
TOKEN_VARIABLE = "POTERIE_TOOLBOX_TOKEN"
COMMAND_NOT_RUNNABLE = 127
OUTPUT_LIMIT_BYTES = 1_000_000  # 標準出力・標準エラーそれぞれの上限。メモリを使い切らないため
READ_SIZE = 65536
DRAIN_SECONDS = 0.5


class ExecIn(BaseModel):
    """実行の依頼。コマンドはシェルの文ではなく、引数の並びで受ける。"""

    argv: list[str] = Field(min_length=1)
    stdin: str | None = None
    cwd: str | None = None
    timeout: float = 60


def create_app(token: str) -> FastAPI:
    """サーバを組み立てる。すべての呼び出しで Bearer トークンを確かめる。"""
    app = FastAPI(
        title="poterie toolbox",
        dependencies=[Depends(bearer_guard(token))],
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/exec")
    def execute(body: ExecIn) -> dict:
        return run(body.argv, body.stdin, body.cwd, body.timeout)

    return app


def run(argv: list[str], stdin: str | None, cwd: str | None, timeout: float) -> dict:
    """コマンドを実行する。制限時間を超えたら、子や孫のプロセスごと止める。"""
    data = stdin.encode("utf-8", errors="replace") if stdin is not None else b""
    try:
        process = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            bufsize=0,
            start_new_session=True,  # 孫までまとめて止められるよう、専用のプロセスグループにする
        )
    except (OSError, ValueError) as error:
        return _result("", f"{argv[0]} を実行できない：{error}", COMMAND_NOT_RUNNABLE, False)
    stdout, stderr = _Capture(process.stdout), _Capture(process.stderr)
    threading.Thread(target=_feed, args=(process.stdin, data), daemon=True).start()
    try:
        process.wait(timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        _kill_group(process)
        process.wait()
        timed_out = True
    return _result(stdout.finish(), stderr.finish(), process.returncode, timed_out)


class _Capture:
    """出力を別スレッドで読み、上限までだけ溜める。上限を超えた分は読み捨てる。"""

    def __init__(self, pipe):
        self._pipe = pipe
        self._chunks: list[bytes] = []
        self._kept = 0
        self._dropped = 0
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()

    def _pump(self) -> None:
        while chunk := self._pipe.read(READ_SIZE):
            keep = chunk[: OUTPUT_LIMIT_BYTES - self._kept]
            self._chunks.append(keep)
            self._kept += len(keep)
            self._dropped += len(chunk) - len(keep)

    def finish(self) -> str:
        """読み終わりを少しだけ待って、溜めた分を返す。

        グループの外へ逃げたプロセスが出力の口を掴んでいると、読み終わりは来ない。
        その場合は待たずに打ち切る。読み手のスレッドは、そのプロセスが終わるまで残る。
        """
        self._thread.join(DRAIN_SECONDS)
        text = b"".join(list(self._chunks)).decode("utf-8", errors="replace")
        if self._dropped:
            text += f"\n…（以降の {self._dropped} バイトを省いた）…"
        return text


def _feed(pipe, data: bytes) -> None:
    """標準入力を渡して閉じる。相手が読まずに終わっても構わない。"""
    try:
        pipe.write(data)
        pipe.close()
    except OSError:
        pass


def _kill_group(process: subprocess.Popen) -> None:
    for kill in (lambda: os.killpg(process.pid, signal.SIGKILL), process.kill):
        try:
            kill()
        except OSError:  # すでに終わっている
            pass


def _result(stdout: str, stderr: str, exit_code: int, timed_out: bool) -> dict:
    return {"stdout": stdout, "stderr": stderr, "exit_code": exit_code, "timed_out": timed_out}


def main() -> None:
    """コンテナの起動時に呼ばれる。トークンは環境変数で受け取る。"""
    uvicorn.run(create_app(os.environ[TOKEN_VARIABLE]), host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()
