"""プロジェクトごとの作業場。ツールの実行先（コンテナ）を、使うときに立てる。

チャットは、自分のプロジェクトのフォルダ・宛先・覚え書きにしか触れられない。
コンテナはプロジェクトごとに 1 組で、一度立てたら、コアを止めるまで置く。
"""

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from poterie.config import Config, Project
from poterie.executor import ExecResult, Executor, ExecutorUnavailable, Unavailable
from poterie.memory import Memory
from poterie.tools import Search, Tools

STOPPED = "コアが終了するところなので、実行できない。"


class Box(Protocol):
    """コンテナの組。Sandbox が満たす。"""

    def start(self) -> Executor: ...
    def stop(self) -> None: ...
    def blocked(self) -> list[str]: ...


@dataclass(frozen=True)
class Workplace:
    """1 つのチャットが使えるもの。エージェントに渡す。"""

    tools: Tools
    folders: Sequence[str]  # モデルに案内するフォルダ。ツールが使えなければ空
    allowed_hosts: Sequence[str]
    usable: bool  # コンテナのツールを頼めるか。フォルダがなくても、宛先があれば頼める
    open_web: bool = False  # どの宛先にも出られるか


class _OnDemand:
    """最初に頼まれたときにコンテナを立てる実行先。立てられなければ、理由を添えて断る。"""

    def __init__(self, box: Box):
        self._box = box
        self._lock = threading.Lock()
        self._executor: Executor | None = None
        self._stopped = False
        self.problem = ""  # 最後に立てようとして失敗した理由

    @property
    def started(self) -> bool:
        return self._executor is not None

    def run(
        self, argv: list[str], stdin: str | None = None, cwd: str | None = None, timeout: float = 60
    ) -> ExecResult:
        return self._start().run(argv, stdin=stdin, cwd=cwd, timeout=timeout)

    def stop(self) -> None:
        """立てていれば消す。以後は立て直さない。"""
        with self._lock:
            self._stopped = True
            if self._executor is not None:
                self._box.stop()
                self._executor = None

    def _start(self) -> Executor:
        # 同じプロジェクトのチャットが同時に頼んでも、立てるのは 1 回だけ。
        with self._lock:
            if self._stopped:
                raise ExecutorUnavailable(STOPPED)
            if self._executor is None:
                try:
                    self._executor = self._box.start()
                except Exception as error:  # 理由が何であれ、対話は続けられるようにする
                    self.problem = f"ツール用コンテナを起動できなかった。{error}"
                    raise ExecutorUnavailable(self.problem) from None
                self.problem = ""
            return self._executor


@dataclass
class _Room:
    """1 つのプロジェクトの作業場。"""

    project: Project
    box: Box | None  # 設定に誤りがあれば、コンテナは用意しない
    executor: _OnDemand | Unavailable
    workplace: Workplace

    def note(self) -> str:
        """ツールが使えない理由。使えるか、まだ立てていなければ空。"""
        return self.executor.reason if isinstance(self.executor, Unavailable) else self.executor.problem


class Projects:
    """設定にあるプロジェクトと、その作業場。"""

    def __init__(
        self, config: Config, make_box: Callable[[Project], Box], search: Search | None = None
    ):
        """search は Web 検索。open_web のプロジェクトにだけ渡す。"""
        self._config = config
        self._make_box = make_box
        self._search = search
        self._rooms = {project.id: self._room(project) for project in config.projects}

    def add(self, project: Project) -> None:
        """動いている間に、プロジェクトを足す。コンテナは使うときに立てるので、起動し直さなくてよい。"""
        self._rooms[project.id] = self._room(project)

    def remove(self, project_id: str) -> None:
        """動いている間に、プロジェクトを外す。コンテナを止め、覚え書きと出口の設定のファイルを消す。"""
        room = self._rooms.pop(project_id)
        if isinstance(room.executor, _OnDemand):
            room.executor.stop()
        memory = room.workplace.tools.memory
        if memory is not None:
            memory.delete()
        self._config.proxy_config_path(project_id).unlink(missing_ok=True)

    def exists(self, project_id: str) -> bool:
        return project_id in self._rooms

    def secret(self, project_id: str) -> bool:
        """そのプロジェクトのチャットを、記録に残さないか。"""
        return self._rooms[project_id].project.secret

    def memory(self, project_id: str) -> Memory | None:
        """そのプロジェクトの覚え書き。シークレットなプロジェクトと、設定にないプロジェクトにはない。"""
        room = self._rooms.get(project_id)
        return None if room is None else room.workplace.tools.memory

    def workplace(self, project_id: str) -> Workplace:
        """そのプロジェクトのチャットが使えるもの。設定にないプロジェクトなら、何もできない作業場。"""
        if project_id in self._rooms:
            return self._rooms[project_id].workplace
        reason = f"このチャットのプロジェクト（{project_id}）は、設定にない。"
        # 覚え書きも渡さない。ほかのプロジェクトのものを見せないため。
        return Workplace(self._tools(None, Unavailable(reason), cwd=None), (), (), usable=False)

    def note(self, project_id: str) -> str:
        """そのプロジェクトでツールが使えない理由。使えるか、まだ立てていなければ空。"""
        return self._rooms[project_id].note()

    def blocked(self, project_id: str) -> list[str]:
        """出口の中継が拒んだ宛先。コンテナを立ててからの分。"""
        room = self._rooms[project_id]
        started = isinstance(room.executor, _OnDemand) and room.executor.started
        return room.box.blocked() if started and room.box is not None else []

    def list(self) -> list[dict]:
        return [
            {
                "id": room.project.id,
                "name": room.project.name,
                "folders": [str(folder) for folder in room.project.folders],
                "allowed_hosts": list(room.project.allowed_hosts),
                "secret": room.project.secret,
                "open_web": room.project.open_web,
                "note": room.note(),
            }
            for room in list(self._rooms.values())  # 回している間に足されても落ちないよう、写しを回す
        ]

    def stop(self) -> None:
        """立てたコンテナをすべて消す。以後は立てない。"""
        for room in list(self._rooms.values()):
            if isinstance(room.executor, _OnDemand):
                room.executor.stop()

    def _room(self, project: Project) -> _Room:
        problem = _problem(project)
        box = None if problem else self._make_box(project)
        executor = Unavailable(problem) if box is None else _OnDemand(box)
        folders = [] if problem else [str(folder) for folder in project.folders]
        # フォルダがなければ、コンテナの中の作業用の場所（コンテナの既定の場所）で実行する。
        tools = self._tools(
            self._memory(project),
            executor,
            cwd=folders[0] if folders else None,
            search=self._search if project.open_web and not problem else None,
            web=not problem and (project.open_web or bool(project.allowed_hosts)),
        )
        place = Workplace(
            tools, folders, project.allowed_hosts, usable=not problem, open_web=project.open_web
        )
        return _Room(project, box, executor, place)

    def _memory(self, project: Project) -> Memory | None:
        """覚え書きはプロジェクトごと。シークレットなプロジェクトは、ディスクに何も残さないので持たない。"""
        if project.secret:
            return None
        return Memory(self._config.memory_path(project.id), self._config.memory_limit)

    def _tools(
        self,
        memory: Memory | None,
        executor: Executor,
        cwd: str | None,
        search: Search | None = None,
        web: bool = False,
    ) -> Tools:
        return Tools(
            memory,
            executor,
            cwd=cwd,
            timeout=self._config.exec_timeout,
            output_limit=self._config.output_limit,
            search=search,
            web=web,
        )


def _problem(project: Project) -> str:
    """コンテナを立てられない設定なら、その理由。立てられるなら空。

    フォルダがなくても、外へ出られれば立てる（調べものだけのプロジェクト）。
    """
    if not project.folders and not project.allowed_hosts and not project.open_web:
        return "フォルダも宛先も設定されていない。設定で、このプロジェクトに許すものを足すこと。"
    for folder in project.folders:
        if not folder.is_absolute() or ":" in str(folder):
            return f"フォルダは「:」を含まない絶対パスで書くこと：{folder}"
        if not folder.is_dir():
            # モデルにはフォルダを作れないので、人間がすることを書く。
            return f"設定されたフォルダがない：{folder}（フォルダを作ってから、コアを起動し直すこと）"
    return ""
