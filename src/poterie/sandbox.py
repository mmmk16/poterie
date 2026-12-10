"""ツール用コンテナの起動と破棄。docker コマンドを呼んで、隔離された実行環境を用意する。

    コア ─► 127.0.0.1:<port> ─► 中継コンテナ ─► ツール用コンテナ
                              （外側と内側に接続）  （内部ネットワークのみ）

ツール用コンテナは内部ネットワークにしか繋がないので、外へは出られない。
"""

import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from poterie import toolbox
from poterie.executor import Executor, HTTPExecutor

IMAGE = "poterie-toolbox"
RELAY_IMAGE = "caddy:2"
TOOL = "poterie-toolbox"
RELAY = "poterie-relay"
INNER = "poterie-inner"
OUTER = "poterie-outer"
MEMORY_LIMIT = "2g"
PIDS_LIMIT = "512"
FALLBACK_DOCKER = "/usr/local/bin/docker"  # アプリから起動されると PATH が通っていないことがある


class DockerError(Exception):
    """docker コマンドが失敗した。"""


Runner = Callable[..., str]


def run_docker(args: list[str], env: dict[str, str] | None = None, capture: bool = True) -> str:
    """docker を実行して標準出力を返す。失敗したら DockerError。"""
    docker = shutil.which("docker") or FALLBACK_DOCKER
    try:
        done = subprocess.run(
            [docker, *args], capture_output=capture, text=True, env=os.environ | (env or {})
        )
    except OSError as error:
        raise DockerError(f"docker コマンドを実行できない：{error}") from None
    if done.returncode != 0:
        detail = (done.stderr or "").strip() or f"終了コード {done.returncode}"
        raise DockerError(f"docker {args[0]} が失敗した：{detail}")
    return done.stdout or ""


def _run_docker_visibly(args: list[str]) -> str:
    return run_docker(args, capture=False)


def build(context: Path, runner: Runner = _run_docker_visibly) -> None:
    """ツール用のイメージを作る。数分かかるので、既定では docker の出力をそのまま見せる。"""
    runner(["build", "-t", IMAGE, str(context)])


def _connect(url: str, token: str) -> Executor:
    executor = HTTPExecutor(url, token)
    executor.wait_until_ready()
    return executor


class Sandbox:
    """ツール用コンテナと中継コンテナの組。全チャットで 1 組を共有する。"""

    def __init__(
        self,
        folders: Sequence[Path],
        token: str,
        runner: Runner = run_docker,
        connect: Callable[[str, str], Executor] = _connect,
    ):
        self._folders = folders
        self._token = token
        self._run = runner
        self._connect = connect

    def start(self) -> Executor:
        """コンテナを立て、そこへ繋がる実行先を返す。前回の残りは先に消す。"""
        try:
            self._run(["image", "inspect", IMAGE])
        except DockerError as error:
            raise DockerError(
                f"イメージ {IMAGE} を確かめられない。"
                f"まだ作っていなければ `poterie toolbox build` で作ること。（{error}）"
            ) from None
        self.stop()
        try:
            self._create()
            return self._connect(f"http://{self._published_address()}", self._token)
        except BaseException:
            self.stop()
            raise

    def stop(self) -> None:
        """コンテナとネットワークを消す。もともと無くても構わない。"""
        for args in (["rm", "-f", TOOL, RELAY], ["network", "rm", INNER, OUTER]):
            try:
                self._run(args)
            except DockerError:
                pass

    def _published_address(self) -> str:
        lines = self._run(["port", RELAY, f"{toolbox.PORT}/tcp"]).split()
        if not lines:
            raise DockerError("中継コンテナの公開ポートを読み取れない。")
        return lines[0]

    def _create(self) -> None:
        self._run(["network", "create", "--internal", INNER])
        self._run(["network", "create", OUTER])
        mounts = [word for folder in self._folders for word in ("-v", f"{folder}:{folder}")]
        self._run(
            ["run", "-d", "--name", TOOL, "--network", INNER]
            + ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
            # --init は、親を失ったプロセスの後始末のため。残りは暴走したコマンドの歯止め。
            + ["--init", "--memory", MEMORY_LIMIT, "--pids-limit", PIDS_LIMIT]
            # 値を書かずに名前だけ渡し、中身は環境変数から引き継がせる。コマンドラインに秘密を出さない。
            + ["-e", toolbox.TOKEN_VARIABLE]
            + mounts
            + ["-w", str(self._folders[0]), IMAGE],
            env={toolbox.TOKEN_VARIABLE: self._token},
        )
        self._run(
            ["run", "-d", "--name", RELAY, "--network", OUTER]
            + ["-p", f"127.0.0.1::{toolbox.PORT}", RELAY_IMAGE]
            + ["caddy", "reverse-proxy", "--from", f":{toolbox.PORT}"]
            + ["--to", f"{TOOL}:{toolbox.PORT}"]
        )
        self._run(["network", "connect", INNER, RELAY])
