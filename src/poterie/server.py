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
from poterie.config import Config, Project
from poterie.llm import LLM
from poterie.llm_server import LLMServer
from poterie.projects import Box, Projects
from poterie.sandbox import Sandbox
from poterie.search import WebSearch
from poterie.searxng import Searxng
from poterie.records import SECRET_FIRST_ID, Records
from poterie.store import Store

SHUTDOWN_WAIT_SECONDS = 1
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)


@dataclass
class Core:
    """起動済みのコア。待ち受け用のソケットと API を持つ。"""

    app: FastAPI
    socket: socket.socket
    agent: Agent
    projects: Projects
    _store: Records
    _connection_path: Path
    _llm_server: LLMServer
    _search: WebSearch

    def llm_note(self) -> str:
        """推論サーバが使えない理由。使えるなら空。"""
        return self._llm_server.note()

    def stop(self) -> None:
        """片付ける。作業中のチャットは「中断」として残し、立てたコンテナと推論サーバは止める。"""
        self.socket.close()
        self.agent.request_stop()  # 以後、残ったスレッドが「中断」を書き換えないようにする
        self._store.interrupt_working()
        self._connection_path.unlink(missing_ok=True)
        self.projects.stop()
        self._search.stop()
        self._llm_server.stop()


def start(
    config: Config,
    make_box: Callable[[Project], Box] | None = None,
    llm_server: LLMServer | None = None,
    should_stop: Callable[[], bool] = lambda: False,
    search: WebSearch | None = None,
) -> Core:
    """コアを組み立てる。前回「作業中」のまま残ったチャットは「中断」に直す。

    推論サーバが動いていなければ立てる。should_stop が真を返したら、モデルの読み込みを待つのをやめる。
    ツール用コンテナはここでは立てない。プロジェクトごとに、最初に使うときに立てる。
    make_box は、プロジェクトからコンテナの組を作る関数。
    """
    # シークレットのチャットはメモリにだけ置く。コアを止めると消える。
    store = Records(Store(config.db_path), Store.in_memory(first_id=SECRET_FIRST_ID))
    store.interrupt_working()
    # 検索サーバも、最初に検索するときに立てる。
    search = search or WebSearch(Searxng(config.search_config_path))
    projects = Projects(config, make_box or (lambda project: _sandbox(config, project)), search)
    llm_server = llm_server or LLMServer(config.llm, config.llm_url, config.llm_log_path)
    llm_server.launch()
    llm_server.wait_until_ready(should_stop)
    agent = Agent(
        store,
        LLM(config.llm_url),
        projects.workplace,
        config.max_turns,
        context_limit=llm_server.context_size,
    )

    try:
        token = secrets.token_urlsafe(32)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        connection.write(config.connection_path, listener.getsockname()[1], token)
    except BaseException:
        llm_server.stop()
        raise
    return Core(
        app=create_app(
            store,
            agent,
            token,
            projects,
            llm_note=llm_server.note,
            settings_path=config.config_path,
            progress=agent.progress,
            context_limit=llm_server.context_size,
        ),
        socket=listener,
        agent=agent,
        projects=projects,
        _store=store,
        _connection_path=config.connection_path,
        _llm_server=llm_server,
        _search=search,
    )


def _sandbox(config: Config, project: Project) -> Sandbox:
    """そのプロジェクトのコンテナの組。名前と設定ファイルに id を付けて、ほかの組と分ける。"""
    return Sandbox(
        project.folders,
        secrets.token_urlsafe(32),
        project.allowed_hosts,
        config.proxy_config_path(project.id),
        open_web=project.open_web,
        name=f"poterie-{project.id}",
    )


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
        for project in core.projects.list():
            if project["note"]:
                print(
                    f"プロジェクト「{project['name']}」では、コンテナのツールは使えません。{project['note']}",
                    flush=True,
                )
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
