"""CLI。接続情報ファイルを読み、HTTP でコアと話す薄い入口。"""

import argparse
import os
import shlex
from collections.abc import Mapping
from pathlib import Path

import httpx

from poterie import config as config_module
from poterie import connection, llm_server, sandbox, server
from poterie.config import Config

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
    config = config or config_module.load()
    try:
        return args.run(args, config, transport)
    except CoreNotRunning:
        print(NOT_RUNNING)
    except llm_server.CannotLaunch as error:
        print(error)
    except httpx.HTTPStatusError as error:
        print(error.response.json().get("detail", error.response.text))
    return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="poterie", description="ローカル LLM のハーネス")
    groups = parser.add_subparsers(required=True, metavar="{core,chat,memory,toolbox,llm}")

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
    new.set_defaults(run=_chat_new)
    send = chat.add_parser("send", help="既存のチャットに発言する")
    send.add_argument("id", type=int)
    send.add_argument("message")
    send.set_defaults(run=_chat_send)
    chat.add_parser("list", help="チャットの一覧と状態").set_defaults(run=_chat_list)
    show = chat.add_parser("show", help="会話と操作の記録を見る")
    show.add_argument("id", type=int)
    show.set_defaults(run=_chat_show)
    delete = chat.add_parser("delete", help="チャットを、会話と操作の記録ごと削除する（取り消せない）")
    delete.add_argument("id", type=int)
    delete.set_defaults(run=_chat_delete)

    memory = groups.add_parser("memory", help="memory.md").add_subparsers(required=True)
    memory.add_parser("show", help="memory.md の中身を見る").set_defaults(run=_memory_show)

    box = groups.add_parser("toolbox", help="ツール用コンテナ").add_subparsers(required=True)
    box.add_parser("build", help="ツール用のイメージを作る").set_defaults(run=_toolbox_build)
    box.add_parser("status", help="ツールが使えるか確かめる").set_defaults(run=_toolbox_status)
    box.add_parser("blocked", help="塞がれた宛先を見る").set_defaults(run=_toolbox_blocked)

    llm = groups.add_parser("llm", help="推論サーバ（llama-server）").add_subparsers(required=True)
    llm.add_parser("serve", help="設定どおりに起動する").set_defaults(run=_llm_serve)
    llm.add_parser("command", help="起動するコマンドを見る").set_defaults(run=_llm_command)
    return parser


def _request(config: Config, transport, method: str, path: str, body: dict | None = None):
    """コアを呼び、応答の JSON を返す。繋げなければ CoreNotRunning。"""
    target = connection.read(config.connection_path)
    if target is None:
        raise CoreNotRunning
    headers = {"Authorization": f"Bearer {target.token}"}
    try:
        with httpx.Client(base_url=target.base_url, headers=headers, transport=transport) as client:
            response = client.request(method, path, json=body)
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
    chat = _request(config, transport, "POST", "/chats", {"message": args.message})
    print(f"チャット {chat['id']} で受け付けました。`poterie chat show {chat['id']}` で確認できます。")
    return 0


def _chat_send(args, config, transport) -> int:
    _request(config, transport, "POST", f"/chats/{args.id}/messages", {"message": args.message})
    print(f"チャット {args.id} で受け付けました。")
    return 0


def _chat_list(args, config, transport) -> int:
    for chat in _request(config, transport, "GET", "/chats"):
        print(f"{chat['id']:>3} ［{STATE_LABELS[chat['state']]}］ {chat['title']} — {chat['note']}")
    return 0


def _chat_delete(args, config, transport) -> int:
    _request(config, transport, "DELETE", f"/chats/{args.id}")
    print(f"チャット {args.id} を削除しました。")
    return 0


def _chat_show(args, config, transport) -> int:
    chat = _request(config, transport, "GET", f"/chats/{args.id}")
    print(f"チャット {chat['id']} ［{STATE_LABELS[chat['state']]}］ {chat['note']}")
    if context := chat.get("context"):
        percent = round(100 * context["used"] / context["limit"])
        print(f"コンテキスト：{percent}%（{context['used']:,} / {context['limit']:,} トークン）")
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
    memory = _request(config, transport, "GET", "/memory")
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
    status = _request(config, transport, "GET", "/toolbox")
    if status["available"]:
        print("コンテナのツールは使えます。")
    else:
        print(f"コンテナのツールは使えません。{status['note']}")
    return 0


def _toolbox_blocked(args, config, transport) -> int:
    hosts = _request(config, transport, "GET", "/toolbox/blocked")["hosts"]
    if not hosts:
        print("塞がれた宛先はありません。")
        return 0
    print("コアを起動してから塞がれた宛先（許可するなら config.toml の allowed_hosts に足す）:")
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
