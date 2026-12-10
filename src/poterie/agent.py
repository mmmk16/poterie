"""エージェントループ。モデルに尋ね、ツールを実行し、答えが出るまで繰り返す。"""

import json
import threading
from collections.abc import Sequence

from poterie.llm import LLM, ToolCall
from poterie.memory import Memory
from poterie.store import DONE, FAILED, INTERRUPTED, WORKING, Store
from poterie.tools import Tools

SYSTEM_PROMPT = """\
あなたは poterie。利用者の Mac の中で動くアシスタントです。日本語で簡潔に答えてください。

下の「memory.md」は、会話をまたいで覚えておくことを書いたファイルの今の内容です。
利用者について次回以降も役に立つことを知ったら、memory_update で全文を書き直してください。
上限は {limit} 文字です。超える場合は、古い内容を整理して短くしてから書いてください。

# memory.md

{memory}

# 使えるフォルダ

{folders}
"""

FOLDERS_GUIDE = """\
shell、read_file、write_file は、隔離されたコンテナの中で実行されます。
触れるのは下のフォルダだけです。コマンドは先頭のフォルダで実行されます。

{folders}

{network}"""

NETWORK_CLOSED = "コンテナから外のネットワークには繋がりません。"
NETWORK_LIMITED = """\
コンテナから外へは、次の宛先にだけ HTTP と HTTPS で繋がります：{hosts}
それ以外への通信は失敗します。失敗したら、どの宛先が塞がれていたかを利用者に伝えてください。"""

NO_FOLDERS = "フォルダは設定されていないので、shell、read_file、write_file は使えません。"

NOTE_LENGTH = 80
INTERRUPTED_RESULT = "中断されたため、このツールは実行されなかった。"


class Agent:
    """1 つのチャットを、答えが出るか上限に達するまで進める。"""

    def __init__(
        self,
        store: Store,
        memory: Memory,
        llm: LLM,
        tools: Tools,
        max_turns: int,
        folders: Sequence[str] = (),
        allowed_hosts: Sequence[str] = (),
    ):
        self._folders = folders
        self._allowed_hosts = allowed_hosts
        self._stopping = threading.Event()
        self._store = store
        self._memory = memory
        self._llm = llm
        self._tools = tools
        self._max_turns = max_turns

    def request_stop(self) -> None:
        """コアの終了が始まったことを伝える。以後、どのチャットも「中断」で終える。"""
        self._stopping.set()

    def run(self, chat_id: int) -> None:
        """チャットの続きを進める。結果は状態と発言として保存する。"""
        if not self._stopping.is_set():
            self._store.set_state(chat_id, WORKING)
        try:
            state, note = self._loop(chat_id)
        except Exception as error:  # 失敗の理由を人間が読めるように、状態に残す
            state, note = FAILED, str(error)
        if self._stopping.is_set():
            # 終了の片付けで実行先が消えると、ツールは失敗して先へ進んでしまう。
            # その結果で「中断」を上書きしない。
            state, note = INTERRUPTED, ""
        self._store.set_state(chat_id, state, note)

    def _loop(self, chat_id: int) -> tuple[str, str]:
        for _ in range(self._max_turns):
            if self._stopping.is_set():
                return INTERRUPTED, ""
            reply = self._llm.complete(self._messages(chat_id), self._tools.definitions())
            if not reply.tool_calls:
                self._store.add_message(chat_id, "assistant", reply.content)
                return DONE, _first_line(reply.content)
            self._store.add_message(
                chat_id, "assistant", reply.content, tool_calls=[_dump(c) for c in reply.tool_calls]
            )
            for call in reply.tool_calls:
                self._execute(chat_id, call)
        return FAILED, f"{self._max_turns} 周しても答えが出なかったので打ち切った。"

    def _execute(self, chat_id: int, call: ToolCall) -> None:
        result = self._tools.call(call.name, call.arguments)
        self._store.add_operation(chat_id, call.name, call.arguments, result.log, result.ok)
        self._store.add_message(chat_id, "tool", result.output, tool_call_id=call.id)

    def _messages(self, chat_id: int) -> list[dict]:
        """システムプロンプト、memory.md、これまでの発言をモデルに渡す形に組み立てる。"""
        system = SYSTEM_PROMPT.format(
            limit=self._memory.limit,
            memory=self._memory.read() or "（まだ何も書かれていない）",
            folders=self._folders_guide(),
        )
        history = [_to_wire(message) for message in self._store.messages(chat_id)]
        return [{"role": "system", "content": system}] + _fill_missing_results(history)

    def _folders_guide(self) -> str:
        if not self._folders:
            return NO_FOLDERS
        return FOLDERS_GUIDE.format(
            folders="\n".join(f"- {folder}" for folder in self._folders),
            network=_network_guide(self._allowed_hosts),
        )


def _network_guide(allowed_hosts: Sequence[str]) -> str:
    if not allowed_hosts:
        return NETWORK_CLOSED
    return NETWORK_LIMITED.format(hosts="、".join(allowed_hosts))


def _to_wire(message: dict) -> dict:
    wire = {"role": message["role"], "content": message["content"]}
    if message["tool_calls"]:
        wire["tool_calls"] = message["tool_calls"]
    if message["tool_call_id"] is not None:
        wire["tool_call_id"] = message["tool_call_id"]
    return wire


def _fill_missing_results(history: list[dict]) -> list[dict]:
    """結果のないツール呼び出しに、中断を伝える結果を補う。

    ツールの実行中にコアが止まると、呼び出しだけが記録に残る。
    呼び出しと結果が対になっていない並びはモデルに渡せない。
    """
    filled, waiting = [], []
    for message in history + [None]:
        if waiting and (message is None or message["role"] != "tool"):
            filled += [
                {"role": "tool", "tool_call_id": call_id, "content": INTERRUPTED_RESULT}
                for call_id in waiting
            ]
            waiting = []
        if message is None:
            break
        if message["role"] == "tool" and message["tool_call_id"] in waiting:
            waiting.remove(message["tool_call_id"])
        waiting += [call["id"] for call in message.get("tool_calls", [])]
        filled.append(message)
    return filled


def _dump(call: ToolCall) -> dict:
    return {
        "id": call.id,
        "type": "function",
        "function": {
            "name": call.name,
            "arguments": json.dumps(call.arguments, ensure_ascii=False),
        },
    }


def _first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[0][:NOTE_LENGTH] if lines else ""
