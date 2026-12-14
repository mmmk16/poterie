"""CLI。接続情報ファイルを読み、HTTP でコアと話す薄い入口。"""

import argparse
import os
import shlex
from collections.abc import Mapping
from pathlib import Path

import httpx

from poterie import config as config_module
from poterie import connection, llm_server, sandbox, server
from poterie.config import DEFAULT_PROJECT_ID, Config

STATE_LABELS = {"working": "作業中", "done": "完了", "interrupted": "中断", "failed": "失敗", "waiting": "質問待ち"}
ROLE_LABELS = {"user": "あなた", "assistant": "poterie"}
PROJECT_ROOT = Path(__file__).resolve().parents[2]  # Dockerfile のある場所
NOT_RUNNING = "コアが動いていません。`poterie core serve` で起動してください。"


class CoreNotRunning(Exception):
    """コアに繋げない。"""


def main(
    argv: list[str] | None = None,
    config: Config | None = None,
    transport: httpx.BaseTransport | None = None,
) -> int:
    """コマンドを実行し、終了コードを返す。"""
    args = _parser().parse_args(argv)
    try:
        config = config or config_module.load()
        return args.run(args, config, transport)
    except config_module.InvalidConfig as error:
        print(f"config.toml に誤りがあります。{error}")
    except CoreNotRunning:
        print(NOT_RUNNING)
    except llm_server.CannotLaunch as error:
        print(error)
    except httpx.HTTPStatusError as error:
        print(error.response.json().get("detail", error.response.text))
    return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="poterie", description="ローカル LLM のハーネス")
    groups = parser.add_subparsers(required=True, metavar="{core,chat,project,memory,toolbox,llm}")

    core = groups.add_parser("core", help="コアの起動と状態").add_subparsers(required=True)
    serve = core.add_parser("serve", help="コアを起動する")
    serve.add_argument(
        "--stop-on-stdin-close",
        action="store_true",
        help="標準入力が閉じたら止まる（アプリから起動するとき用）",
    )
    serve.set_defaults(run=_core_serve)
    core.add_parser("status", help="コアが動いているか確かめる").set_defaults(run=_core_status)

    chat = groups.add_parser("chat", help="チャット").add_subparsers(required=True)
    new = chat.add_parser("new", help="新しいチャットで依頼する")
    new.add_argument("message")
    new.add_argument(
        "--project", default=DEFAULT_PROJECT_ID, help="チャットを作るプロジェクトの id（既定は default）"
    )
    new.set_defaults(run=_chat_new)
    send = chat.add_parser("send", help="既存のチャットに発言する")
    send.add_argument("id", type=int)
    send.add_argument("message")
    send.set_defaults(run=_chat_send)
    listing = chat.add_parser("list", help="チャットの一覧と状態")
    listing.add_argument("--project", help="このプロジェクトのチャットだけを出す")
    listing.set_defaults(run=_chat_list)

    project = groups.add_parser("project", help="プロジェクト").add_subparsers(required=True)
    project.add_parser("list", help="プロジェクトと、その許可").set_defaults(run=_project_list)
    remove = project.add_parser(
        "delete", help="プロジェクトを、チャットと覚え書きごと削除する（取り消せない）"
    )
    remove.add_argument("id")
    remove.set_defaults(run=_project_delete)
    show = chat.add_parser("show", help="会話と操作の記録を見る")
    show.add_argument("id", type=int)
    show.set_defaults(run=_chat_show)
    delete = chat.add_parser("delete", help="チャットを、会話と操作の記録ごと削除する（取り消せない）")
    delete.add_argument("id", type=int)
    delete.set_defaults(run=_chat_delete)

    memory = groups.add_parser("memory", help="memory.md").add_subparsers(required=True)
    show_memory = memory.add_parser("show", help="プロジェクトの覚え書き（memory.md）の中身を見る")
    show_memory.add_argument("--project", default=DEFAULT_PROJECT_ID, metavar="ID")
    show_memory.set_defaults(run=_memory_show)

    box = groups.add_parser("toolbox", help="ツール用コンテナ").add_subparsers(required=True)
    box.add_parser("build", help="ツール用のイメージを作る").set_defaults(run=_toolbox_build)
    for name, run, text in (
        ("status", _toolbox_status, "ツールが使えるか確かめる"),
        ("blocked", _toolbox_blocked, "塞がれた宛先を見る"),
    ):
        command = box.add_parser(name, help=text)
        command.add_argument("--project", help="プロジェクトの id（既定は default）")
        command.set_defaults(run=run)

    llm = groups.add_parser("llm", help="推論サーバ（llama-server）").add_subparsers(required=True)
    llm.add_parser("serve", help="設定どおりに起動する").set_defaults(run=_llm_serve)
    llm.add_parser("command", help="起動するコマンドを見る").set_defaults(run=_llm_command)
    return parser


def _project_filter(args) -> dict | None:
    """--project が渡されていれば、問い合わせに添える。"""
    return {"project": args.project} if args.project else None


def _request(
    config: Config,
    transport,
    method: str,
    path: str,
    body: dict | None = None,
    params: dict | None = None,
):
    """コアを呼び、応答の JSON を返す。繋げなければ CoreNotRunning。"""
    target = connection.read(config.connection_path)
    if target is None:
        raise CoreNotRunning
    headers = {"Authorization": f"Bearer {target.token}"}
    try:
        with httpx.Client(base_url=target.base_url, headers=headers, transport=transport) as client:
            response = client.request(method, path, json=body, params=params)
    except httpx.ConnectError:
        raise CoreNotRunning from None
    response.raise_for_status()
    return response.json()


def _core_serve(args, config, transport) -> int:
    try:
        _request(config, transport, "GET", "/health")
    except CoreNotRunning:
        print("コアを起動します。止めるには Ctrl+C。", flush=True)
        server.serve(config, stop_on_stdin_close=args.stop_on_stdin_close)  # 終了の合図まで戻らず、片付けたらプロセスごと終わる
    print("コアはすでに動いています。")
    return 1


def _core_status(args, config, transport) -> int:
    _request(config, transport, "GET", "/health")
    port = connection.read(config.connection_path).port
    print(f"コアは動いています（ポート {port}）。")
    return 0


def _chat_new(args, config, transport) -> int:
    body = {"message": args.message, "project": args.project}
    chat = _request(config, transport, "POST", "/chats", body)
    print(f"チャット {chat['id']} で受け付けました。`poterie chat show {chat['id']}` で確認できます。")
    return 0


def _chat_send(args, config, transport) -> int:
    _request(config, transport, "POST", f"/chats/{args.id}/messages", {"message": args.message})
    print(f"チャット {args.id} で受け付けました。")
    return 0


def _chat_list(args, config, transport) -> int:
    for chat in _request(config, transport, "GET", "/chats", params=_project_filter(args)):
        mark = "（シークレット）" if chat.get("secret") else ""
        print(
            f"{chat['id']:>3} ［{STATE_LABELS[chat['state']]}］{mark} {chat['title']} — {chat['note']}"
        )
    return 0


def _project_list(args, config, transport) -> int:
    for project in _request(config, transport, "GET", "/projects"):
        mark = "（シークレット）" if project.get("secret") else ""
        print(f"{project['id']}（{project['name']}）{mark}")
        print(f"  フォルダ：{'、'.join(project['folders']) or 'なし'}")
        hosts = "すべて" if project.get("open_web") else "、".join(project["allowed_hosts"]) or "なし"
        print(f"  宛先：{hosts}")
        if project["note"]:
            print(f"  ツールは使えません。{project['note']}")
    return 0


def _chat_delete(args, config, transport) -> int:
    _request(config, transport, "DELETE", f"/chats/{args.id}")
    print(f"チャット {args.id} を削除しました。")
    return 0


def _project_delete(args, config, transport) -> int:
    _request(config, transport, "DELETE", f"/projects/{args.id}")
    print(f"プロジェクト {args.id} を削除しました。")
    return 0


def _chat_show(args, config, transport) -> int:
    chat = _request(config, transport, "GET", f"/chats/{args.id}")
    mark = "（シークレット）" if chat.get("secret") else ""
    print(f"チャット {chat['id']} ［{STATE_LABELS[chat['state']]}］{mark} {chat['note']}")
    if context := chat.get("context"):
        percent = round(100 * context["used"] / context["limit"])
        print(f"コンテキスト：{percent}%（{context['used']:,} / {context['limit']:,} トークン）")
    if trim := chat.get("trim"):
        print("コンテキストを空けるため、古い道具の結果は、モデルに渡していない。")
        if trim["notes"]:
            print(f"モデルが書いた引き継ぎ：\n{trim['notes']}")
    print()
    for message in chat["messages"]:
        # ツールとのやり取りは下の「操作の記録」にまとめるので、会話には出さない。
        if message["role"] in ROLE_LABELS and message["content"]:
            print(f"{ROLE_LABELS[message['role']]}: {message['content']}")
    if chat["operations"]:
        print()
        print("操作の記録:")
        for operation in chat["operations"]:
            print(f"  {'成功' if operation['ok'] else '失敗'} {operation['tool']}")
            for line in operation["result"].splitlines():
                print(f"      {line}")
    return 0


def _memory_show(args, config, transport) -> int:
    memory = _request(config, transport, "GET", f"/memory?project={args.project}")
    if memory["text"] is None:
        print("このプロジェクトはシークレットなので、覚え書きを持たない。")
        return 0
    print(memory["text"])
    print()
    print(f"（{len(memory['text'])}/{memory['limit']} 文字）")
    return 0


def build_context(env: Mapping[str, str] = os.environ) -> Path:
    """Dockerfile のある場所。包まれたアプリは、資材の場所を環境変数で伝えてくる。

    資材のうち、イメージを作るのに要るものは toolbox/ にまとめてある。
    """
    resources = env.get("POTERIE_RESOURCES")
    return Path(resources) / "toolbox" if resources else PROJECT_ROOT


def _toolbox_build(args, config, transport) -> int:
    try:
        sandbox.build(build_context())
    except sandbox.DockerError as error:
        print(error)
        return 1
    print("イメージを作りました。コアを起動し直すと使えます。")
    return 0


def _toolbox_status(args, config, transport) -> int:
    status = _request(config, transport, "GET", "/toolbox", params=_project_filter(args))
    if status["available"]:
        print("コンテナのツールは使えます。")
    else:
        print(f"コンテナのツールは使えません。{status['note']}")
    return 0


def _toolbox_blocked(args, config, transport) -> int:
    hosts = _request(config, transport, "GET", "/toolbox/blocked", params=_project_filter(args))[
        "hosts"
    ]
    if not hosts:
        print("塞がれた宛先はありません。")
        return 0
    print("コアを起動してから塞がれた宛先（許可するなら、プロジェクトの allowed_hosts に足す）:")
    for host in hosts:
        print(host)
    return 0


def _llm_serve(args, config, transport) -> int:
    command = llm_server.command(config.llm, config.llm_url)
    os.execv(command[0], command)  # llama-server に置き換わる。止めるには Ctrl+C
    return 0


def _llm_command(args, config, transport) -> int:
    print(shlex.join(llm_server.command(config.llm, config.llm_url)))
    return 0
