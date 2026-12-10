"""ツール用コンテナの起動と破棄。docker コマンドを呼んで、隔離された実行環境を用意する。

                          ┌─ 入口の中継（Caddy）◄── 127.0.0.1:<port> ◄── コア
    ツール用コンテナ ◄──────┤
    （内部ネットワークのみ）   └─ 出口の中継（Squid）──► 許可した宛先だけ

ツール用コンテナは内部ネットワークにしか繋がないので、自分では外へ出られない。
許可リストが空なら、出口の中継は立てない。
"""

import os
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from poterie import egress, toolbox
from poterie.executor import Executor, HTTPExecutor
from poterie.files import write_atomically

IMAGE = "poterie-toolbox"
RELAY_IMAGE = "caddy:2"
PROXY_IMAGE = "ubuntu/squid"
TOOL = "poterie-toolbox"
RELAY = "poterie-relay"
PROXY = "poterie-proxy"
INNER = "poterie-inner"
OUTER = "poterie-outer"
MEMORY_LIMIT = "2g"
PIDS_LIMIT = "512"
PROXY_WAIT_TRIES = 40
PROXY_WAIT_INTERVAL = 0.5
FALLBACK_DOCKER = "/usr/local/bin/docker"  # アプリから起動されると PATH が通っていないことがある

# ツール用コンテナの中から、出口の中継に繋がるかを確かめる。
PROXY_PROBE = f"import socket; socket.create_connection(('{PROXY}', {egress.PROXY_PORT}), 2)"


class DockerError(Exception):
    """docker コマンドが失敗した。"""


Runner = Callable[..., str]


def run_docker(
    args: list[str], env: dict[str, str] | None = None, merge: bool = False, capture: bool = True
) -> str:
    """docker を実行して標準出力を返す。失敗したら DockerError。

    merge を真にすると、標準エラーも標準出力に混ぜて返す（docker logs 用）。
    """
    docker = shutil.which("docker") or FALLBACK_DOCKER
    try:
        done = subprocess.run(
            [docker, *args],
            stdout=subprocess.PIPE if capture else None,
            stderr=(subprocess.STDOUT if merge else subprocess.PIPE) if capture else None,
            text=True,
            env=os.environ | (env or {}),
        )
    except OSError as error:
        raise DockerError(f"docker コマンドを実行できない：{error}") from None
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip() or f"終了コード {done.returncode}"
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
        allowed_hosts: Sequence[str] = (),
        proxy_config: Path | None = None,
        runner: Runner = run_docker,
        connect: Callable[[str, str], Executor] = _connect,
    ):
        self._folders = folders
        self._token = token
        self._allowed_hosts = allowed_hosts
        self._proxy_config = proxy_config
        self._run = runner
        self._connect = connect

    def start(self) -> Executor:
        """コンテナを立て、そこへ繋がる実行先を返す。前回の残りは先に消す。"""
        proxy_settings = egress.squid_config(self._allowed_hosts) if self._allowed_hosts else None
        try:
            self._run(["image", "inspect", IMAGE])
        except DockerError as error:
            raise DockerError(
                f"イメージ {IMAGE} を確かめられない。"
                f"まだ作っていなければ `poterie toolbox build` で作ること。（{error}）"
            ) from None
        self.stop()
        try:
            self._create(proxy_settings)
            executor = self._connect(f"http://{self._published_address()}", self._token)
            if proxy_settings:
                self._wait_for_proxy(executor)
            return executor
        except BaseException:
            self.stop()
            raise

    def stop(self) -> None:
        """コンテナとネットワークを消す。もともと無くても構わない。"""
        for args in (["rm", "-f", TOOL, RELAY, PROXY], ["network", "rm", INNER, OUTER]):
            try:
                self._run(args)
            except DockerError:
                pass

    def blocked(self) -> list[str]:
        """出口の中継が拒んだ宛先を返す。コンテナを立ててからの分。"""
        if not self._allowed_hosts:
            return []
        return egress.blocked_hosts(self._run(["logs", PROXY], merge=True))

    def _published_address(self) -> str:
        lines = self._run(["port", RELAY, f"{toolbox.PORT}/tcp"]).split()
        if not lines:
            raise DockerError("中継コンテナの公開ポートを読み取れない。")
        return lines[0]

    def _create(self, proxy_settings: str | None) -> None:
        self._run(["network", "create", "--internal", INNER])
        self._run(["network", "create", OUTER])
        if proxy_settings:
            self._create_proxy(proxy_settings)
        self._create_tool(use_proxy=bool(proxy_settings))
        self._run(
            ["run", "-d", "--name", RELAY, "--network", OUTER]
            + ["-p", f"127.0.0.1::{toolbox.PORT}", RELAY_IMAGE]
            + ["caddy", "reverse-proxy", "--from", f":{toolbox.PORT}"]
            + ["--to", f"{TOOL}:{toolbox.PORT}"]
        )
        self._run(["network", "connect", INNER, RELAY])

    def _create_proxy(self, settings: str) -> None:
        """出口の中継を立てる。外側のネットワークで起動し、内側にも繋ぐ。"""
        write_atomically(self._proxy_config, settings)
        mount = f"{self._proxy_config}:{egress.CONFIG_PATH_IN_CONTAINER}:ro"
        self._run(["run", "-d", "--name", PROXY, "--network", OUTER, "-v", mount, PROXY_IMAGE])
        self._run(["network", "connect", INNER, PROXY])

    def _create_tool(self, use_proxy: bool) -> None:
        mounts = [word for folder in self._folders for word in ("-v", f"{folder}:{folder}")]
        address = f"http://{PROXY}:{egress.PROXY_PORT}"
        # 大文字と小文字の両方を渡す。どちらを読むかは道具によって違う。
        names = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy") if use_proxy else ()
        proxy = [word for name in names for word in ("-e", f"{name}={address}")]
        self._run(
            ["run", "-d", "--name", TOOL, "--network", INNER]
            + ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
            # --init は、親を失ったプロセスの後始末のため。残りは暴走したコマンドの歯止め。
            + ["--init", "--memory", MEMORY_LIMIT, "--pids-limit", PIDS_LIMIT]
            # 値を書かずに名前だけ渡し、中身は環境変数から引き継がせる。コマンドラインに秘密を出さない。
            + ["-e", toolbox.TOKEN_VARIABLE]
            + proxy
            + mounts
            + ["-w", str(self._folders[0]), IMAGE],
            env={toolbox.TOKEN_VARIABLE: self._token},
        )

    def _wait_for_proxy(self, executor: Executor) -> None:
        """出口の中継が待ち受けを始めるまで待つ。始める前の通信が失敗に見えないようにする。"""
        for _ in range(PROXY_WAIT_TRIES):
            if executor.run(["python", "-c", PROXY_PROBE], timeout=5).exit_code == 0:
                return
            time.sleep(PROXY_WAIT_INTERVAL)
        raise DockerError("出口の中継（Squid）が待ち受けを始めなかった。")
