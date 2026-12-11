"""エージェントループ。モデルに尋ね、ツールを実行し、答えが出るまで繰り返す。"""

import json
import threading
from collections.abc import Callable, Sequence

from poterie.llm import LLM, Stopped, ToolCall
from poterie.progress import Progress
from poterie.records import Records
from poterie.store import DONE, FAILED, INTERRUPTED, WAITING, WORKING, Store
from poterie.projects import Workplace
from poterie.tools import ASK_USER, ToolResult

SYSTEM_PROMPT = """\
あなたは poterie。利用者の Mac の中で動くアシスタントです。日本語で簡潔に答えてください。

{memory_guide}

依頼があいまいで進め方が決まらないときや、取り返しのつかない操作の前で判断に迷うときは、
ask_user で利用者に尋ねてください。自分で調べれば分かることは尋ねないでください。
尋ねたら、答えが届くまで作業を進めないでください。
{memory}
# 使えるフォルダ

{folders}
"""

MEMORY_GUIDE = """\
下の「memory.md」は、会話をまたいで覚えておくことを書いたファイルの今の内容です。
利用者について次回以降も役に立つことを知ったら、memory_update で全文を書き直してください。
上限は {limit} 文字です。超える場合は、古い内容を整理して短くしてから書いてください。"""

MEMORY_SECTION = """
# memory.md

{memory}
"""

# 覚え書きを持たないチャット（シークレットなプロジェクトなど）。道具の名前は出さない。
NO_MEMORY_GUIDE = """\
このチャットには、会話をまたいで覚えておく場所がありません。
「覚えておいて」と頼まれたら、このチャットでは覚えられないと伝えてください。"""

FOLDERS_GUIDE = """\
shell、read_file、write_file は、隔離されたコンテナの中で実行されます。
触れるのは下のフォルダだけです。コマンドは先頭のフォルダで実行されます。

{folders}

{network}"""

NETWORK_CLOSED = "コンテナから外のネットワークには繋がりません。"
NETWORK_LIMITED = """\
コンテナから外へは、次の宛先にだけ HTTP と HTTPS で繋がります：{hosts}
それ以外への通信は失敗します。失敗したら、どの宛先が塞がれていたかを利用者に伝えてください。"""

SCRATCH_GUIDE = """\
shell、read_file、write_file は、隔離されたコンテナの中で実行されます。
利用者のフォルダには触れられません。コマンドは、コンテナの中の作業用の場所で実行されます。
そこに置いたファイルは、あとで消えます。

{network}"""

NO_FOLDERS = "フォルダは設定されていないので、shell、read_file、write_file は使えません。"

NOTE_LENGTH = 80
STOPPED_NOTE = "中止しました"
INTERRUPTED_RESULT = "中断されたため、このツールは実行されなかった。"


class Agent:
    """1 つのチャットを、答えが出るか上限に達するまで進める。"""

    def __init__(
        self,
        store: Records | Store,
        llm: LLM,
        workplaces: Callable[[str], Workplace],
        max_turns: int,
        progress: Progress | None = None,
    ):
        """workplaces は、プロジェクトの id から、そのチャットが使えるもの（ツール・フォルダ・宛先）を返す。"""
        self.progress = progress or Progress()  # 途中経過と、チャットごとの止める印
        self._workplaces = workplaces
        self._stopping = threading.Event()
        self._store = store
        self._llm = llm
        self._max_turns = max_turns

    def request_stop(self) -> None:
        """コアの終了が始まったことを伝える。以後、どのチャットも「中断」で終える。"""
        self._stopping.set()

    def run(self, chat_id: int) -> None:
        """チャットの続きを進める。結果は状態と発言として保存する。"""
        if not self._stopping.is_set():
            self._store.set_state(chat_id, WORKING)
        self.progress.begin(chat_id)
        try:
            state, note = self._loop(chat_id)
        except Exception as error:  # 失敗の理由を人間が読めるように、状態に残す
            state, note = FAILED, str(error)
        finally:
            self.progress.end(chat_id)
        if self._stopping.is_set():
            # 終了の片付けで実行先が消えると、ツールは失敗して先へ進んでしまう。
            # その結果で「中断」を上書きしない。
            state, note = INTERRUPTED, ""
        self._store.set_state(chat_id, state, note)

    def _loop(self, chat_id: int) -> tuple[str, str]:
        # 触れられるのは、このチャットのプロジェクトのフォルダ・宛先・覚え書きだけ。
        place = self._workplaces(self._store.get_chat(chat_id)["project_id"])
        for _ in range(self._max_turns):
            if self._should_stop(chat_id):
                return INTERRUPTED, STOPPED_NOTE
            try:
                reply = self._llm.complete(
                    self._messages(chat_id, place),
                    place.tools.definitions(),
                    on_text=lambda text: self.progress.append(chat_id, text),
                    should_stop=lambda: self._should_stop(chat_id),
                )
            except Stopped as stopped:
                if stopped.content:  # 途中までの答えは、発言として残す
                    self._record(chat_id, stopped.content)
                return INTERRUPTED, STOPPED_NOTE
            if reply.tokens is not None:  # コンテキストの使用量として見せる
                self._store.set_context_used(chat_id, reply.tokens)
            if not reply.tool_calls:
                self._record(chat_id, reply.content)
                return DONE, _first_line(reply.content)
            self._record(chat_id, reply.content, [_dump(call) for call in reply.tool_calls])
            questions = []
            for call in reply.tool_calls:
                if self._should_stop(chat_id):
                    # 残りは実行しない。結果のない呼び出しは、次の発言のときに補われる。
                    return INTERRUPTED, STOPPED_NOTE
                if self._execute(chat_id, call, place).ok and call.name == ASK_USER:
                    questions.append(call.arguments["question"])
            if questions:
                # 質問を発言として見せ、人間の答えを待つ。答えは、次の発言として届く。
                question = "\n".join(questions)
                self._record(chat_id, question)
                return WAITING, _first_line(question)
        return FAILED, f"{self._max_turns} 周しても答えが出なかったので打ち切った。"

    def _should_stop(self, chat_id: int) -> bool:
        """コアの終了が始まったか、人間がこのチャットを中止した。"""
        return self._stopping.is_set() or self.progress.stop_requested(chat_id)

    def _record(self, chat_id: int, content: str, tool_calls: list[dict] | None = None) -> None:
        """モデルの発言を記録し、途中経過の答えを空にする。同じ文が二重に見えないようにする。"""
        self._store.add_message(chat_id, "assistant", content, tool_calls=tool_calls)
        self.progress.reset_text(chat_id)

    def _execute(self, chat_id: int, call: ToolCall, place: Workplace) -> ToolResult:
        self.progress.set_activity(chat_id, f"{_describe(call)} を実行中")
        try:
            result = place.tools.call(call.name, call.arguments)
        finally:
            self.progress.set_activity(chat_id, "")
        self._store.add_operation(chat_id, call.name, call.arguments, result.log, result.ok)
        self._store.add_message(chat_id, "tool", result.output, tool_call_id=call.id)
        return result

    def _messages(self, chat_id: int, place: Workplace) -> list[dict]:
        """システムプロンプト、memory.md、これまでの発言をモデルに渡す形に組み立てる。"""
        memory = place.tools.memory
        if memory is None:
            guide, section = NO_MEMORY_GUIDE, ""
        else:
            guide = MEMORY_GUIDE.format(limit=memory.limit)
            section = MEMORY_SECTION.format(memory=memory.read() or "（まだ何も書かれていない）")
        system = SYSTEM_PROMPT.format(
            memory_guide=guide, memory=section, folders=_folders_guide(place)
        )
        history = [_to_wire(message) for message in self._store.messages(chat_id)]
        return [{"role": "system", "content": system}] + _fill_missing_results(history)


def _folders_guide(place: Workplace) -> str:
    if not place.usable:
        return NO_FOLDERS
    if not place.folders:
        return SCRATCH_GUIDE.format(network=_network_guide(place.allowed_hosts))
    return FOLDERS_GUIDE.format(
        folders="\n".join(f"- {folder}" for folder in place.folders),
        network=_network_guide(place.allowed_hosts),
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


def _describe(call: ToolCall) -> str:
    """「shell：ls -la」のような一行。引数は、最初の文字列の 1 行目だけを出す。"""
    first = next((value for value in call.arguments.values() if isinstance(value, str)), None)
    if first is None:
        return call.name
    line, _, rest = first.partition("\n")
    if len(line) > NOTE_LENGTH:
        return f"{call.name}：{line[:NOTE_LENGTH]}…"
    return f"{call.name}：{line}{' …' if rest else ''}"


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
