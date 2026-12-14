"""ツール用コンテナの起動と破棄。docker コマンドを呼んで、隔離された実行環境を用意する。

                          ┌─ 入口の中継（Caddy）◄── 127.0.0.1:<port> ◄── コア
    ツール用コンテナ ◄──────┤
    （内部ネットワークのみ）   └─ 出口の中継（Squid）──► 許可した宛先だけ（open_web なら、どこでも）

ツール用コンテナは内部ネットワークにしか繋がないので、自分では外へ出られない。
許可リストが空で、open_web でもなければ、出口の中継は立てない。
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
SCRATCH = "/home/poterie"  # フォルダのないプロジェクトが作業する場所。コンテナの中にあり、消すと一緒に消える
MEMORY_LIMIT = "2g"
PIDS_LIMIT = "512"
PROXY_WAIT_TRIES = 40
PROXY_WAIT_INTERVAL = 0.5
FALLBACK_DOCKER = "/usr/local/bin/docker"  # アプリから起動されると PATH が通っていないことがある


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
    """ツール用コンテナと中継コンテナの組。プロジェクトごとに 1 組を立てる。

    name は、コンテナとネットワークの名前の頭に付ける。組どうしが混ざらないようにする。
    """

    def __init__(
        self,
        folders: Sequence[Path],
        token: str,
        allowed_hosts: Sequence[str] = (),
        proxy_config: Path | None = None,
        open_web: bool = False,
        name: str = "poterie",
        runner: Runner = run_docker,
        connect: Callable[[str, str], Executor] = _connect,
    ):
        self._folders = folders
        self._token = token
        self._allowed_hosts = allowed_hosts
        self._proxy_config = proxy_config
        self._open_web = open_web
        self._tool = f"{name}-toolbox"
        self._relay = f"{name}-relay"
        self._proxy = f"{name}-proxy"
        self._inner = f"{name}-inner"
        self._outer = f"{name}-outer"
        self._run = runner
        self._connect = connect

    def start(self) -> Executor:
        """コンテナを立て、そこへ繋がる実行先を返す。前回の残りは先に消す。"""
        proxy_settings = self._proxy_settings()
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
        for args in (
            ["rm", "-f", self._tool, self._relay, self._proxy],
            ["network", "rm", self._inner, self._outer],
        ):
            try:
                self._run(args)
            except DockerError:
                pass

    def blocked(self) -> list[str]:
        """出口の中継が拒んだ宛先を返す。コンテナを立ててからの分。"""
        if self._proxy_settings() is None:
            return []
        return egress.blocked_hosts(self._run(["logs", self._proxy], merge=True))

    def _proxy_settings(self) -> str | None:
        """出口の中継の設定文。外へ出さないなら None。"""
        if self._open_web:
            return egress.open_config()
        return egress.squid_config(self._allowed_hosts) if self._allowed_hosts else None

    def _published_address(self) -> str:
        lines = self._run(["port", self._relay, f"{toolbox.PORT}/tcp"]).split()
        if not lines:
            raise DockerError("中継コンテナの公開ポートを読み取れない。")
        return lines[0]

    def _create(self, proxy_settings: str | None) -> None:
        self._run(["network", "create", "--internal", self._inner])
        self._run(["network", "create", self._outer])
        if proxy_settings:
            self._create_proxy(proxy_settings)
        self._create_tool(use_proxy=bool(proxy_settings))
        self._run(
            ["run", "-d", "--name", self._relay, "--network", self._outer]
            + ["-p", f"127.0.0.1::{toolbox.PORT}", RELAY_IMAGE]
            + ["caddy", "reverse-proxy", "--from", f":{toolbox.PORT}"]
            + ["--to", f"{self._tool}:{toolbox.PORT}"]
        )
        self._run(["network", "connect", self._inner, self._relay])

    def _create_proxy(self, settings: str) -> None:
        """出口の中継を立てる。外側のネットワークで起動し、内側にも繋ぐ。"""
        write_atomically(self._proxy_config, settings)
        mount = f"{self._proxy_config}:{egress.CONFIG_PATH_IN_CONTAINER}:ro"
        self._run(
            ["run", "-d", "--name", self._proxy, "--network", self._outer, "-v", mount, PROXY_IMAGE]
        )
        self._run(["network", "connect", self._inner, self._proxy])

    def _create_tool(self, use_proxy: bool) -> None:
        mounts = [word for folder in self._folders for word in ("-v", f"{folder}:{folder}")]
        address = f"http://{self._proxy}:{egress.PROXY_PORT}"
        # 大文字と小文字の両方を渡す。どちらを読むかは道具によって違う。
        names = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy") if use_proxy else ()
        proxy = [word for name in names for word in ("-e", f"{name}={address}")]
        self._run(
            ["run", "-d", "--name", self._tool, "--network", self._inner]
            + ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
            # --init は、親を失ったプロセスの後始末のため。残りは暴走したコマンドの歯止め。
            + ["--init", "--memory", MEMORY_LIMIT, "--pids-limit", PIDS_LIMIT]
            # 値を書かずに名前だけ渡し、中身は環境変数から引き継がせる。コマンドラインに秘密を出さない。
            + ["-e", toolbox.TOKEN_VARIABLE]
            + proxy
            + mounts
            + ["-w", str(self._folders[0]) if self._folders else SCRATCH, IMAGE],
            env={toolbox.TOKEN_VARIABLE: self._token},
        )

    def _wait_for_proxy(self, executor: Executor) -> None:
        """出口の中継が待ち受けを始めるまで待つ。始める前の通信が失敗に見えないようにする。"""
        # ツール用コンテナの中から、出口の中継に繋がるかを確かめる。
        probe = f"import socket; socket.create_connection(('{self._proxy}', {egress.PROXY_PORT}), 2)"
        for _ in range(PROXY_WAIT_TRIES):
            if executor.run(["python", "-c", probe], timeout=5).exit_code == 0:
                return
            time.sleep(PROXY_WAIT_INTERVAL)
        raise DockerError("出口の中継（Squid）が待ち受けを始めなかった。")
