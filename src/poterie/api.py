"""コアの HTTP API。アプリと CLI はここだけを通してコアと話す。"""

from collections.abc import Callable
from pathlib import Path

from fastapi import BackgroundTasks, Body, Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from poterie import pdf, settings
from poterie.agent import Agent
from poterie.auth import bearer_guard
from poterie.config import DEFAULT_PROJECT_ID, Project
from poterie.progress import Progress
from poterie.projects import Projects
from poterie.records import Records
from poterie.store import WORKING

TITLE_LENGTH = 40


class MessageIn(BaseModel):
    """人間の発言。"""

    message: str = Field(min_length=1)


class ProjectIn(BaseModel):
    """新しいプロジェクト。宛先は、あとから設定で足す。足した直後は、外へ出られない。

    secret なら、そのプロジェクトのチャットを記録に残さない。あとから変えられない。
    """

    name: str = Field(min_length=1)
    folders: list[str] = []
    secret: bool = False


class ChatIn(MessageIn):
    """新しいチャットの最初の発言。

    project は、チャットが属するプロジェクトの id。作ったあとは変えられない。
    記録に残すかどうかは、プロジェクトが決める。
    """

    project: str = DEFAULT_PROJECT_ID


def create_app(
    store: Records,
    agent: Agent,
    token: str,
    projects: Projects,
    llm_note: Callable[[], str] = str,
    settings_path: Path | None = None,
    progress: Progress | None = None,
    context_limit: Callable[[], int | None] = lambda: None,
) -> FastAPI:
    """API を組み立てる。すべての呼び出しで Bearer トークンを確かめる。

    projects は、設定にあるプロジェクトと、その作業場。
    llm_note は、推論サーバが使えない理由を返す関数。使えるなら空を返す。
    progress は、作業中のチャットの途中経過と止める印。エージェントと同じものを渡す。
    context_limit は、コンテキストの大きさ（トークン数）を返す関数。分からなければ None を返す。
    settings_path は config.toml の場所。渡すと、設定を読み書きする口ができる。
    """

    progress = progress or Progress()

    def existing_chat(chat_id: int) -> dict:
        chat = store.get_chat(chat_id)
        if chat is None:
            raise HTTPException(status_code=404, detail="そのチャットはない。")
        return chat

    def existing_project(project_id: str) -> str:
        if not projects.exists(project_id):
            raise HTTPException(status_code=404, detail="そのプロジェクトはない。")
        return project_id

    def context_usage(chat: dict) -> dict | None:
        """コンテキストの使用量。使った量か上限のどちらかが分からなければ None。"""
        used = chat["context_used"]
        if used is None:  # まだモデルを呼んでいない。上限を尋ねるまでもない
            return None
        limit = context_limit()
        return None if limit is None else {"used": used, "limit": limit}

    def accept(chat_id: int, text: str, background: BackgroundTasks) -> None:
        """発言を保存し、返答を待たせずにエージェントを裏で回す。"""
        store.add_message(chat_id, "user", text)
        background.add_task(agent.run, chat_id)

    # 仕様のページはトークンの確認を通らないので、出さない。
    app = FastAPI(
        title="poterie",
        dependencies=[Depends(bearer_guard(token))],
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/chats")
    def list_chats(project: str | None = None) -> list[dict]:
        """project を渡すと、そのプロジェクトのチャットだけを返す。"""
        return store.list_chats(project)

    @app.get("/projects")
    def list_projects() -> list[dict]:
        return projects.list()

    @app.post("/chats")
    def create_chat(body: ChatIn, background: BackgroundTasks) -> dict:
        project_id = existing_project(body.project)
        chat_id = store.create_chat(
            body.message[:TITLE_LENGTH],
            state=WORKING,
            secret=projects.secret(project_id),  # シークレットなプロジェクトのチャットは、メモリにだけ置く
            project_id=project_id,
        )
        accept(chat_id, body.message, background)
        return {"id": chat_id}

    @app.get("/chats/{chat_id}")
    def get_chat(chat_id: int) -> dict:
        chat = existing_chat(chat_id)
        # 発言を先に読む。逆だと、記録された直後の答えが、途中経過と二重に見えることがある。
        messages = store.messages(chat_id)
        return chat | {
            "messages": messages,
            "operations": [_with_pages(operation) for operation in store.operations(chat_id)],
            "progress": progress.get(chat_id),
            "context": context_usage(chat),
            "trim": store.trim(chat_id),
        }

    @app.delete("/chats/{chat_id}")
    def delete_chat(chat_id: int) -> dict:
        """チャットを、発言と操作の記録ごと消す。取り消せない。"""
        existing_chat(chat_id)
        if not store.delete_chat(chat_id):
            raise HTTPException(status_code=409, detail="作業中。中止してから削除すること。")
        return {"id": chat_id}

    @app.post("/chats/{chat_id}/stop")
    def stop_chat(chat_id: int) -> dict:
        """作業を止めるよう伝える。止まるのは、モデルの次の 1 行か、実行中のツールが終わったとき。"""
        existing_chat(chat_id)
        if not progress.request_stop(chat_id):
            raise HTTPException(status_code=409, detail="作業中ではない。")
        return {"id": chat_id}

    @app.post("/chats/{chat_id}/messages")
    def send_message(chat_id: int, body: MessageIn, background: BackgroundTasks) -> dict:
        existing_chat(chat_id)
        if not store.begin_work(chat_id):
            raise HTTPException(status_code=409, detail="まだ作業中。終わってから送ること。")
        accept(chat_id, body.message, background)
        return {"id": chat_id}

    @app.get("/memory")
    def get_memory(project: str = DEFAULT_PROJECT_ID) -> dict:
        """そのプロジェクトの覚え書き。持たない（シークレットな）プロジェクトなら、text は null。"""
        memory = projects.memory(existing_project(project))
        if memory is None:
            return {"text": None, "limit": 0}
        return {"text": memory.read(), "limit": memory.limit}

    @app.get("/llm")
    def get_llm() -> dict:
        note = llm_note()
        return {"available": not note, "note": note}

    @app.get("/toolbox")
    def get_toolbox(project: str = DEFAULT_PROJECT_ID) -> dict:
        """そのプロジェクトで、コンテナのツールが使えるか。コンテナは使うときに立てるので、立てる前は「使える」。"""
        note = projects.note(existing_project(project))
        return {"available": not note, "note": note}

    @app.get("/toolbox/blocked")
    def get_blocked(project: str = DEFAULT_PROJECT_ID) -> dict:
        return {"hosts": projects.blocked(existing_project(project))}

    if settings_path is not None:

        @app.get("/settings")
        def get_settings() -> dict:
            return settings.read(settings_path)

        @app.post("/projects")
        def create_project(body: ProjectIn) -> dict:
            """プロジェクトを足す。config.toml に書き、動いているコアにも足すので、起動し直さなくてよい。"""
            values = settings.read(settings_path)
            new = {
                "id": "",
                "name": body.name,
                "folders": body.folders,
                "allowed_hosts": [],
                "secret": body.secret,
                "open_web": True,  # 作ってすぐ、調べものができるようにする。絞るのは設定画面で
            }
            values["projects"].append(new)
            try:
                settings.write(settings_path, values)
            except settings.InvalidSettings as error:
                raise HTTPException(status_code=422, detail=str(error)) from None
            created = settings.read(settings_path)["projects"][-1]  # id はここで振られている
            folders = tuple(Path(folder).expanduser() for folder in created["folders"])
            projects.add(
                Project(
                    created["id"], created["name"], folders, secret=created["secret"], open_web=True
                )
            )
            return created

        @app.delete("/projects/{project_id}")
        def delete_project(project_id: str) -> dict:
            """プロジェクトを、チャットと覚え書きごと消す。取り消せない。コアを起動し直さなくてよい。"""
            existing_project(project_id)
            if any(chat["state"] == WORKING for chat in store.list_chats(project_id)):
                raise HTTPException(
                    status_code=409,
                    detail="作業中のチャットがあるプロジェクトは削除できない。中止してから削除すること。",
                )
            try:
                settings.remove_project(settings_path, project_id)
            except settings.InvalidSettings as error:
                raise HTTPException(status_code=409, detail=str(error)) from None
            store.delete_chats_of(project_id)
            projects.remove(project_id)  # コンテナを止め、覚え書きを消す
            return {"id": project_id}

        @app.put("/settings")
        def put_settings(values: dict = Body()) -> dict:
            """検証して config.toml に書く。反映はコアの起動し直しで行う。プロジェクトは、ここでは消せない。"""
            try:
                settings.write(settings_path, values)
            except settings.InvalidSettings as error:
                raise HTTPException(status_code=422, detail=str(error)) from None
            return settings.read(settings_path)

    return app


def _with_pages(operation: dict) -> dict:
    """PDF を読めた操作に、読んだページの範囲を付ける。画面が、どこまで読んだかを出すのに使う。"""
    if operation["tool"] != "read_file" or not operation["ok"]:
        return operation
    if not pdf.is_pdf(str(operation["args"].get("path", ""))):
        return operation
    pages = pdf.pages_of(operation["result"])
    return operation | {"pages": pages} if pages else operation
