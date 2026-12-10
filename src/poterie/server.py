"""コアの起動と終了。部品を組み立て、接続情報を公開し、HTTP で待ち受ける。"""

import os
import secrets
import signal
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

import uvicorn
from fastapi import FastAPI

from poterie import connection
from poterie.agent import Agent
from poterie.api import create_app
from poterie.config import Config
from poterie.llm import LLM
from poterie.memory import Memory
from poterie.store import Store
from poterie.tools import Tools

SHUTDOWN_WAIT_SECONDS = 1
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)


@dataclass
class Core:
    """起動済みのコア。待ち受け用のソケットと API を持つ。"""

    app: FastAPI
    socket: socket.socket
    _store: Store
    _connection_path: Path

    def stop(self) -> None:
        """片付ける。作業中のチャットは「中断」として残す。"""
        self.socket.close()
        self._store.interrupt_working()
        self._connection_path.unlink(missing_ok=True)


def start(config: Config) -> Core:
    """コアを組み立てる。前回「作業中」のまま残ったチャットは「中断」に直す。"""
    store = Store(config.db_path)
    store.interrupt_working()
    memory = Memory(config.memory_path, config.memory_limit)
    agent = Agent(store, memory, LLM(config.llm_url), Tools(memory), config.max_turns)

    token = secrets.token_urlsafe(32)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    connection.write(config.connection_path, listener.getsockname()[1], token)
    return Core(create_app(store, memory, agent, token), listener, store, config.connection_path)


class _StopRequested(Exception):
    """終了の合図を受けた。"""


def _request_stop(signum, frame) -> None:
    raise _StopRequested


def serve(config: Config) -> NoReturn:
    """コアを起動し、終了の合図（Ctrl+C か SIGTERM）まで待ち受ける。片付けたらプロセスを終える。"""
    # uvicorn は待ち受けを終えたあと、受けた合図を元のハンドラへ送り直す。
    # 既定のままだとそこでプロセスが即死し、片付けが走らない。
    for stop_signal in STOP_SIGNALS:
        signal.signal(stop_signal, _request_stop)
    core = None
    try:
        core = start(config)
        uvicorn.Server(
            uvicorn.Config(
                core.app, log_level="warning", timeout_graceful_shutdown=SHUTDOWN_WAIT_SECONDS
            )
        ).run(sockets=[core.socket])
    except _StopRequested:
        pass
    finally:
        # 片付けの途中で合図が重なっても、最後までやり切る。
        for stop_signal in STOP_SIGNALS:
            signal.signal(stop_signal, signal.SIG_IGN)
        if core is not None:
            core.stop()
    # モデルの返事を待っているスレッドは外から止められず、待つとプロセスが終わらない。
    # 片付けは済んでいるので、ここで打ち切る。残ったスレッドが「中断」を上書きすることもなくなる。
    os._exit(0)
