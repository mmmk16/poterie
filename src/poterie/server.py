"""コアの起動と終了。部品を組み立て、接続情報を公開し、HTTP で待ち受ける。"""

import os
import secrets
import signal
import socket
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Callable
from typing import NoReturn

import uvicorn
from fastapi import FastAPI

from poterie import connection
from poterie.agent import Agent
from poterie.api import create_app
from poterie.config import Config
from poterie.executor import Executor, Unavailable
from poterie.llm import LLM
from poterie.llm_server import LLMServer
from poterie.memory import Memory
from poterie.sandbox import Sandbox
from poterie.store import Store
from poterie.tools import Tools

SHUTDOWN_WAIT_SECONDS = 1
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)


@dataclass
class Core:
    """起動済みのコア。待ち受け用のソケットと API を持つ。"""

    app: FastAPI
    socket: socket.socket
    agent: Agent
    toolbox_note: str
    _store: Store
    _connection_path: Path
    _sandbox: Sandbox | None
    _llm_server: LLMServer

    def llm_note(self) -> str:
        """推論サーバが使えない理由。使えるなら空。"""
        return self._llm_server.note()

    def stop(self) -> None:
        """片付ける。作業中のチャットは「中断」として残し、立てたコンテナと推論サーバは止める。"""
        self.socket.close()
        self.agent.request_stop()  # 以後、残ったスレッドが「中断」を書き換えないようにする
        self._store.interrupt_working()
        self._connection_path.unlink(missing_ok=True)
        if self._sandbox is not None:
            self._sandbox.stop()
        self._llm_server.stop()


def start(
    config: Config,
    sandbox: Sandbox | None = None,
    llm_server: LLMServer | None = None,
    should_stop: Callable[[], bool] = lambda: False,
) -> Core:
    """コアを組み立てる。前回「作業中」のまま残ったチャットは「中断」に直す。

    推論サーバが動いていなければ立てる。should_stop が真を返したら、モデルの読み込みを待つのをやめる。
    """
    store = Store(config.db_path)
    store.interrupt_working()
    memory = Memory(config.memory_path, config.memory_limit)

    sandbox = sandbox or Sandbox(
        config.folders, secrets.token_urlsafe(32), config.allowed_hosts, config.proxy_config_path
    )
    # モデルの読み込みは時間がかかるので、先に始めておき、コンテナを立てたあとで待つ。
    llm_server = llm_server or LLMServer(config.llm, config.llm_url, config.llm_log_path)
    llm_server.launch()
    executor = _start_executor(config, sandbox)
    llm_server.wait_until_ready(should_stop)
    started = not isinstance(executor, Unavailable)
    note = "" if started else executor.reason
    tools = Tools(
        memory,
        executor,
        cwd=str(config.folders[0]) if config.folders else None,
        timeout=config.exec_timeout,
        output_limit=config.output_limit,
    )
    folders = [str(folder) for folder in config.folders] if started else []
    agent = Agent(
        store, memory, LLM(config.llm_url), tools, config.max_turns, folders, config.allowed_hosts
    )

    try:
        token = secrets.token_urlsafe(32)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        connection.write(config.connection_path, listener.getsockname()[1], token)
    except BaseException:
        if started:  # 立てたコンテナを残さない
            sandbox.stop()
        llm_server.stop()
        raise
    return Core(
        app=create_app(
            store,
            memory,
            agent,
            token,
            toolbox_note=note,
            blocked=sandbox.blocked if started else list,
            llm_note=llm_server.note,
            settings_path=config.config_path,
            progress=agent.progress,
            context_limit=llm_server.context_size,
        ),
        socket=listener,
        agent=agent,
        toolbox_note=note,
        _store=store,
        _connection_path=config.connection_path,
        _sandbox=sandbox if started else None,
        _llm_server=llm_server,
    )


def _start_executor(config: Config, sandbox: Sandbox) -> Executor:
    """ツール用コンテナを立てる。立てられなくてもコアは動かすので、理由を持つ代役を返す。"""
    if not config.folders:
        return Unavailable("フォルダが設定されていない。config.toml の folders に絶対パスを書くこと。")
    for folder in config.folders:
        if not folder.is_absolute() or ":" in str(folder):
            return Unavailable(f"フォルダは「:」を含まない絶対パスで書くこと：{folder}")
        if not folder.is_dir():
            return Unavailable(f"設定されたフォルダがない：{folder}")
    try:
        return sandbox.start()
    except Exception as error:  # 理由が何であれ、対話と memory.md は使えるようにコアは起動する
        return Unavailable(f"ツール用コンテナを起動できなかった。{error}")


def _stop_when_stdin_closes() -> None:
    """標準入力が閉じるまで読み、閉じたら自分に終了の合図を送る。"""
    while sys.stdin.buffer.read(4096):
        pass
    os.kill(os.getpid(), signal.SIGTERM)


def serve(config: Config, stop_on_stdin_close: bool = False) -> NoReturn:
    """コアを起動し、終了の合図（Ctrl+C か SIGTERM）まで待ち受ける。片付けたらプロセスを終える。

    stop_on_stdin_close を真にすると、標準入力が閉じたことも終了の合図にする。
    アプリは標準入力を握って起動するので、アプリが異常終了してもコアが取り残されない。
    """
    stop_requested = False
    web: uvicorn.Server | None = None

    def request_stop(signum, frame) -> None:
        # 例外にはしない。起動の途中で合図が来ても、組み立てを終えてから片付けられるようにする。
        nonlocal stop_requested
        stop_requested = True
        if web is not None:
            web.should_exit = True

    # uvicorn は待ち受けを終えたあと、受けた合図を元のハンドラへ送り直す。
    # 既定のままだとそこでプロセスが即死し、片付けが走らない。
    for stop_signal in STOP_SIGNALS:
        signal.signal(stop_signal, request_stop)
    if stop_on_stdin_close:
        threading.Thread(target=_stop_when_stdin_closes, daemon=True).start()
    core = None
    try:
        core = start(config, should_stop=lambda: stop_requested)
        if core.toolbox_note:
            print(f"コンテナのツールは使えません。{core.toolbox_note}", flush=True)
        if llm_note := core.llm_note():
            print(f"推論サーバは使えません。{llm_note}", flush=True)
        web = uvicorn.Server(
            uvicorn.Config(
                core.app, log_level="warning", timeout_graceful_shutdown=SHUTDOWN_WAIT_SECONDS
            )
        )
        if not stop_requested:
            web.run(sockets=[core.socket])
    finally:
        # 片付けの途中で合図が重なっても、最後までやり切る。
        for stop_signal in STOP_SIGNALS:
            signal.signal(stop_signal, signal.SIG_IGN)
        if core is not None:
            core.stop()
    # モデルの返事を待っているスレッドは外から止められず、待つとプロセスが終わらない。
    # 片付けは済んでいるので、ここで打ち切る。残ったスレッドが「中断」を上書きすることもなくなる。
    os._exit(0)
