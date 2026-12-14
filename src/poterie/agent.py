"""エージェントループ。モデルに尋ね、ツールを実行し、答えが出るまで繰り返す。"""

import datetime
import json
import threading
from collections.abc import Callable, Sequence

from poterie import context
from poterie.llm import LLM, ContextOverflow, LLMError, Reply, Stopped, ToolCall
from poterie.loops import Repeats
from poterie.progress import Progress
from poterie.records import Records
from poterie.store import DONE, FAILED, INTERRUPTED, WAITING, WORKING, Store
from poterie.projects import Workplace
from poterie.tools import ASK_USER, ToolResult

SYSTEM_PROMPT = """\
あなたは poterie。利用者の Mac の中で動くアシスタントです。日本語で簡潔に答えてください。
今日は {today} です。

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

NETWORK_OPEN = """\
コンテナから外へは、HTTP と HTTPS で、どこへでも繋がります。
調べものには、web_search で検索し、web_fetch でページの本文を読んでください。"""

SCRATCH_GUIDE = """\
shell、read_file、write_file は、隔離されたコンテナの中で実行されます。
利用者のフォルダには触れられません。コマンドは、コンテナの中の作業用の場所で実行されます。
そこに置いたファイルは、あとで消えます。

{network}"""

NO_FOLDERS = "フォルダは設定されていないので、shell、read_file、write_file は使えません。"

# 同じ呼び出しがこの回数続いたら、上限を待たずに打ち切ってまとめる。2 回目には、まず注意する。
REPEATS_TO_GIVE_UP = 3
REPEAT_NOTICE = (
    "\n\n（注意：直前と同じ呼び出しで、結果も同じだった。繰り返しても変わらない。"
    "別の方法を試すか、ここまでに分かったことで答えること。）"
)
# 残りがこの回数になったら、モデルに知らせる。
TURNS_TO_WARN = 3
TURNS_LEFT = (
    "（コアからの知らせ）あと {remaining} 回で打ち切ります。"
    "新しく調べ始めず、ここまでに分かったことで答えをまとめてください。"
)
WRAP_UP_REQUEST = (
    "ここで作業を打ち切ります。もうツールは使えません。"
    "これまでに分かったことで、最初の依頼に答えてください。分からなかったことは、分からなかったと書いてください。"
)
WRAP_UP_NOTE = "\n\n※ {reason}ので、ここまでで答えました。続きは、もう一度頼んでください。"
WRAP_UP_MARK = "（途中で打ち切り）"

# 送る量の見積もりが、上限のこの割合を超えたら、古い道具の結果を省く。省くときは、TRIM_TO まで一度に減らす。
# 少しずつ省くと、送る文の先頭が毎回変わり、推論サーバのキャッシュが効かなくなる。
TRIM_AT = 0.8
TRIM_TO = 0.5
# 引き継ぎを書かせるのに空けておく、上限に対する割合。
NOTES_ROOM = 0.1
NOTES_REQUEST = """\
（コアからの知らせ）コンテキストが残り少ないので、このあと、古い道具の結果を省きます。
省いたあとも作業を続けられるように、続きを担う別の担当への引き継ぎを書いてください。道具は使えません。
前の引き継ぎがあれば、その内容も含めて書き直してください。
次の見出しで、簡潔に書いてください。数字・名前・ファイルのパスとページは、正確に写してください。

# 依頼
# 分かったこと
# 決めたこと
# 残っている作業と次の一手"""
TRIMMING = "コンテキストを整理中"
TOO_LARGE = "コンテキストに収まらない。1 回の道具の結果か、依頼が大きすぎる。{error}"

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
        today: Callable[[], datetime.date] = datetime.date.today,
        context_limit: Callable[[], int | None] = lambda: None,
    ):
        """workplaces は、プロジェクトの id から、そのチャットが使えるもの（ツール・フォルダ・宛先）を返す。

        today は今日の日付。モデルに伝える。時刻は伝えない（日が変わるまで、プロンプトの文面を同じに保つ）。
        context_limit は、コンテキストの大きさ（トークン数）を返す。分からなければ None。
        """
        self._context_limit = context_limit
        self._today = today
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
        repeats = Repeats()
        for turn in range(self._max_turns):
            if self._should_stop(chat_id):
                return INTERRUPTED, STOPPED_NOTE
            try:
                reply = self._ask(chat_id, place, remaining=self._max_turns - turn)
            except Stopped as stopped:
                return self._stopped(chat_id, stopped)
            if not reply.tool_calls:
                self._record(chat_id, reply.content)
                return DONE, _first_line(reply.content)
            self._record(chat_id, reply.content, [_dump(call) for call in reply.tool_calls])
            questions = []
            going_in_circles = False
            for call in reply.tool_calls:
                if self._should_stop(chat_id):
                    # 残りは実行しない。結果のない呼び出しは、次の発言のときに補われる。
                    return INTERRUPTED, STOPPED_NOTE
                result, repeated = self._execute(chat_id, call, place, repeats)
                going_in_circles = going_in_circles or repeated >= REPEATS_TO_GIVE_UP
                if result.ok and call.name == ASK_USER:
                    questions.append(call.arguments["question"])
            if questions:
                # 質問を発言として見せ、人間の答えを待つ。答えは、次の発言として届く。
                question = "\n".join(questions)
                self._record(chat_id, question)
                return WAITING, _first_line(question)
            if going_in_circles:
                # 上限まで同じことを続けさせない。
                return self._wrap_up(chat_id, place, "同じ操作の繰り返しになった")
        return self._wrap_up(chat_id, place, f"上限の {self._max_turns} 周に達した")

    def _ask(
        self, chat_id: int, place: Workplace, remaining: int | None = None, wrap_up: bool = False
    ) -> Reply:
        """モデルに次の返答を尋ねる。wrap_up なら、ツールを渡さず、ここまでの答えを書かせる。

        コンテキストに収まらなければ、古い道具の結果を省く。送る前の見積もりで省き、
        それでも推論サーバに断られたら、もう 1 度省いて、1 回だけやり直す。
        """
        limit = self._context_limit()
        if limit is not None:
            self._trim(chat_id, place, limit)
        try:
            return self._complete(chat_id, place, remaining, wrap_up)
        except ContextOverflow as error:
            if not self._trim(chat_id, place, limit=None):
                raise LLMError(TOO_LARGE.format(error=error)) from None
        try:
            return self._complete(chat_id, place, remaining, wrap_up)
        except ContextOverflow as error:
            raise LLMError(TOO_LARGE.format(error=error)) from None

    def _complete(self, chat_id: int, place: Workplace, remaining: int | None, wrap_up: bool) -> Reply:
        messages = self._messages(chat_id, place)
        # 添える文は、この呼び出しの末尾にだけ足す。記録には残さない。
        # 先頭のシステムプロンプトは変えない。変えると、推論サーバのキャッシュが効かなくなる。
        if wrap_up:
            messages.append({"role": "user", "content": WRAP_UP_REQUEST})
        elif remaining is not None and remaining <= TURNS_TO_WARN:
            messages.append({"role": "user", "content": TURNS_LEFT.format(remaining=remaining)})
        reply = self._llm.complete(
            messages,
            [] if wrap_up else place.tools.definitions(),
            on_text=lambda text: self.progress.append(chat_id, text),
            should_stop=lambda: self._should_stop(chat_id),
        )
        if reply.tokens is not None:  # コンテキストの使用量として見せる
            self._store.set_context_used(chat_id, reply.tokens)
        return reply

    def _trim(self, chat_id: int, place: Workplace, limit: int | None) -> bool:
        """古い道具の結果を、モデルに送らないことにする。省いたら真。記録は変えない。

        limit があれば、見積もりが TRIM_AT を超えたときだけ、TRIM_TO に収まる位置まで省く。
        なければ（推論サーバに断られたあと）、直前の結果だけを残して省く。
        余裕があれば、省く前に、モデルに引き継ぎを書かせる。
        """
        history = self._store.messages(chat_id)
        old = self._store.trim(chat_id)
        system = self._system(place)
        definitions = json.dumps(place.tools.definitions(), ensure_ascii=False)
        overhead = len(system) + len(definitions)
        used = self._store.get_chat(chat_id)["context_used"]
        rate = context.rate(used, overhead, context.view(history, old))

        def tokens(view: list[dict]) -> float:
            return rate * (overhead + context.chars(view))

        if limit is not None and tokens(context.view(history, old)) <= limit * TRIM_AT:
            return False
        until = context.cut(
            history, old, lambda view: limit is not None and tokens(view) <= limit * TRIM_TO
        )
        if until is None:
            return False
        notes = old["notes"] if old else ""
        leaving = context.view([row for row in history if row["id"] <= until], old)
        if limit is not None and tokens(leaving) + limit * NOTES_ROOM <= limit:
            notes = self._write_notes(chat_id, system, leaving) or notes
        self._store.set_trim(chat_id, until, notes)
        if used is not None:
            # 使用量の記録も減らす。古い値のままだと、次の見積もりが多く出て、また省いてしまう。
            seen = context.measured(context.view(history, {"until": until, "notes": notes}))
            self._store.set_context_used(chat_id, round(tokens(seen)))
        return True

    def _write_notes(self, chat_id: int, system: str, leaving: list[dict]) -> str:
        """省く部分の引き継ぎを、モデルに書かせる。書けなければ空文字（省くことは、それでもできる）。"""
        messages = [{"role": "system", "content": system}] + _fill_missing_results(leaving)
        messages.append({"role": "user", "content": NOTES_REQUEST})
        self.progress.set_activity(chat_id, TRIMMING)
        try:
            reply = self._llm.complete(messages, [], should_stop=lambda: self._should_stop(chat_id))
        except Stopped:
            raise Stopped("") from None  # 書きかけの引き継ぎを、答えとして残さない
        except Exception:
            return ""
        finally:
            self.progress.set_activity(chat_id, "")
        return reply.content.strip()

    def _stopped(self, chat_id: int, stopped: Stopped) -> tuple[str, str]:
        if stopped.content:  # 途中までの答えは、発言として残す
            self._record(chat_id, stopped.content)
        return INTERRUPTED, STOPPED_NOTE

    def _wrap_up(self, chat_id: int, place: Workplace, reason: str) -> tuple[str, str]:
        """打ち切る。ツールなしでもう 1 回だけ尋ね、ここまでに分かったことを答えとして出す。

        調べた結果を捨てないため。文が返らなければ、失敗にする。
        """
        if self._should_stop(chat_id):
            return INTERRUPTED, STOPPED_NOTE
        try:
            reply = self._ask(chat_id, place, wrap_up=True)
        except Stopped as stopped:
            return self._stopped(chat_id, stopped)
        except Exception as error:  # どこで失敗したかを、あとで読めるようにする
            return FAILED, f"{reason}ので打ち切ったが、まとめの呼び出しに失敗した。{error}"
        if not reply.content.strip():
            return FAILED, f"{reason}ので打ち切った。まとめの答えも出なかった。"
        self._record(chat_id, reply.content.rstrip() + WRAP_UP_NOTE.format(reason=reason))
        return DONE, WRAP_UP_MARK + _first_line(reply.content)

    def _should_stop(self, chat_id: int) -> bool:
        """コアの終了が始まったか、人間がこのチャットを中止した。"""
        return self._stopping.is_set() or self.progress.stop_requested(chat_id)

    def _record(self, chat_id: int, content: str, tool_calls: list[dict] | None = None) -> None:
        """モデルの発言を記録し、途中経過の答えを空にする。同じ文が二重に見えないようにする。"""
        self._store.add_message(chat_id, "assistant", content, tool_calls=tool_calls)
        self.progress.reset_text(chat_id)

    def _execute(
        self, chat_id: int, call: ToolCall, place: Workplace, repeats: Repeats
    ) -> tuple[ToolResult, int]:
        """ツールを実行して記録する。結果と、同じ呼び出しが続いた回数を返す。"""
        self.progress.set_activity(chat_id, f"{_describe(call)} を実行中")
        try:
            result = place.tools.call(call.name, call.arguments)
        finally:
            self.progress.set_activity(chat_id, "")
        self._store.add_operation(chat_id, call.name, call.arguments, result.log, result.ok)
        repeated = repeats.count(call.name, call.arguments, result.output)
        # 繰り返しに気づかせる。モデルは、同じ結果をもう一度見ても、同じことを続けやすい。
        output = result.output + (REPEAT_NOTICE if repeated > 1 else "")
        self._store.add_message(chat_id, "tool", output, tool_call_id=call.id)
        return result, repeated

    def _messages(self, chat_id: int, place: Workplace) -> list[dict]:
        """システムプロンプト、memory.md、これまでの発言をモデルに渡す形に組み立てる。

        古い道具の結果は、覚えている位置まで省く。
        """
        history = context.view(self._store.messages(chat_id), self._store.trim(chat_id))
        return [{"role": "system", "content": self._system(place)}] + _fill_missing_results(history)

    def _system(self, place: Workplace) -> str:
        memory = place.tools.memory
        if memory is None:
            guide, section = NO_MEMORY_GUIDE, ""
        else:
            guide = MEMORY_GUIDE.format(limit=memory.limit)
            section = MEMORY_SECTION.format(memory=memory.read() or "（まだ何も書かれていない）")
        return SYSTEM_PROMPT.format(
            today=self._today().isoformat(),
            memory_guide=guide,
            memory=section,
            folders=_folders_guide(place),
        )


def _folders_guide(place: Workplace) -> str:
    if not place.usable:
        return NO_FOLDERS
    if not place.folders:
        return SCRATCH_GUIDE.format(network=_network_guide(place))
    return FOLDERS_GUIDE.format(
        folders="\n".join(f"- {folder}" for folder in place.folders),
        network=_network_guide(place),
    )


def _network_guide(place: Workplace) -> str:
    if place.open_web:
        return NETWORK_OPEN
    if not place.allowed_hosts:
        return NETWORK_CLOSED
    return NETWORK_LIMITED.format(hosts="、".join(place.allowed_hosts))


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
