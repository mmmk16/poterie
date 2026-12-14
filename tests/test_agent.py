import pytest

from poterie.agent import Agent
from poterie.executor import Unavailable
from poterie.llm import ContextOverflow, LLMError, Reply, Stopped, ToolCall
from poterie.progress import Progress
from poterie.projects import Workplace
from poterie.memory import Memory
from poterie.store import DONE, FAILED, INTERRUPTED, WAITING, Store
from poterie.tools import Tools


class FakeLLM:
    """用意した返答を順に返す。尽きたら最後の返答を繰り返す。"""

    def __init__(self, *replies):
        self._replies = list(replies)
        self.requests = []

    def complete(self, messages, tools, on_text=None, should_stop=None):
        self.requests.append(messages)
        reply = self._replies[0]
        if len(self._replies) > 1:
            self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):  # 逐次の途中で何かをしたいテスト用
            return reply(on_text, should_stop)
        if on_text and reply.content:
            on_text(reply.content)
        return reply


class WatchingLLM(FakeLLM):
    """渡されたツールの名前も覚える。"""

    def __init__(self, *replies):
        super().__init__(*replies)
        self.tool_names = []

    def complete(self, messages, tools, on_text=None, should_stop=None):
        self.tool_names.append([tool["function"]["name"] for tool in tools])
        return super().complete(messages, tools, on_text, should_stop)


def place(tools, folders=(), allowed_hosts=()):
    """どのプロジェクトのチャットにも、同じ作業場を渡す。"""
    usable = bool(folders or allowed_hosts)
    return lambda project_id: Workplace(tools, folders, allowed_hosts, usable)


def update_memory(text, call_id="c1"):
    return Reply(content="", tool_calls=[ToolCall(call_id, "memory_update", {"text": text})])


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "poterie.db")


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "memory.md", limit=2200)


def start(store, memory, llm, text="こんにちは", max_turns=20):
    """依頼を 1 つ持つチャットを作り、エージェントを最後まで回す。"""
    chat_id = store.create_chat(text)
    store.add_message(chat_id, "user", text)
    Agent(store, llm, place(Tools(memory, Unavailable("実行先なし"))), max_turns=max_turns).run(chat_id)
    return chat_id


def test_immediate_answer(store, memory):
    llm = FakeLLM(Reply("やあ、どうも\n二行目"))

    chat_id = start(store, memory, llm)

    chat = store.get_chat(chat_id)
    assert (chat["state"], chat["note"]) == (DONE, "やあ、どうも")
    assert [m["role"] for m in store.messages(chat_id)] == ["user", "assistant"]
    assert store.messages(chat_id)[-1]["content"] == "やあ、どうも\n二行目"


def test_tool_call_then_answer(store, memory):
    llm = FakeLLM(update_memory("好きな色は青"), Reply("覚えました"))

    chat_id = start(store, memory, llm, "好きな色は青だと覚えて")

    assert memory.read() == "好きな色は青"
    assert store.get_chat(chat_id)["state"] == DONE
    messages = store.messages(chat_id)
    assert [m["role"] for m in messages] == ["user", "assistant", "tool", "assistant"]
    assert messages[1]["tool_calls"][0]["function"]["name"] == "memory_update"
    assert messages[2]["tool_call_id"] == "c1"
    (op,) = store.operations(chat_id)
    assert (op["tool"], op["args"], op["ok"]) == ("memory_update", {"text": "好きな色は青"}, True)
    assert "+好きな色は青" in op["result"]


def test_second_request_carries_tool_call_and_result(store, memory):
    llm = FakeLLM(update_memory("青"), Reply("覚えました"))

    start(store, memory, llm)

    second = llm.requests[1]
    assert second[-2]["role"] == "assistant"
    assert second[-2]["tool_calls"][0]["id"] == "c1"
    assert second[-1] == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": "memory.md を更新した（1/2200 文字）。",
    }


def test_failed_tool_is_reported_to_model_and_recorded(store, memory):
    llm = FakeLLM(update_memory("あ" * 2201), Reply("長すぎました"))

    chat_id = start(store, memory, llm)

    assert "上限" in llm.requests[1][-1]["content"]
    assert store.operations(chat_id)[0]["ok"] is False
    assert store.get_chat(chat_id)["state"] == DONE


def run_with(store, memory, llm, max_turns):
    chat_id = store.create_chat("調べて")
    store.add_message(chat_id, "user", "調べて")
    Agent(store, llm, place(Tools(memory, Unavailable("実行先なし"))), max_turns=max_turns).run(chat_id)
    return chat_id


def test_reaching_the_limit_asks_once_more_for_an_answer_without_tools(store, memory):
    llm = WatchingLLM(update_memory("一"), update_memory("二"), update_memory("三"), Reply("ここまでのまとめ"))

    chat_id = run_with(store, memory, llm, max_turns=3)

    chat = store.get_chat(chat_id)
    answer = store.messages(chat_id)[-1]["content"]
    assert chat["state"] == DONE and chat["note"] == "（途中で打ち切り）ここまでのまとめ"
    assert answer.startswith("ここまでのまとめ") and "上限の 3 周" in answer
    assert len(llm.requests) == 4 and llm.tool_names[-1] == []  # 最後は、文を書くしかない
    assert llm.requests[-1][-1]["role"] == "user" and "打ち切" in llm.requests[-1][-1]["content"]
    # まとめを頼む文は、その呼び出しにだけ付ける。記録には残さない。
    assert [m["content"] for m in store.messages(chat_id) if m["role"] == "user"] == ["調べて"]


def test_limit_without_a_final_answer_is_a_failure(store, memory):
    llm = FakeLLM(update_memory("一"), update_memory("二"), update_memory("三"), Reply(""))

    chat_id = run_with(store, memory, llm, max_turns=3)

    chat = store.get_chat(chat_id)
    assert chat["state"] == FAILED and "3 周" in chat["note"]


def test_the_same_call_three_times_in_a_row_ends_the_work_early(store, memory):
    same = update_memory("同じことの繰り返し")
    llm = WatchingLLM(same, same, same, Reply("分かったこと"))

    chat_id = run_with(store, memory, llm, max_turns=20)

    results = [m["content"] for m in store.messages(chat_id) if m["role"] == "tool"]
    answer = store.messages(chat_id)[-1]["content"]
    assert len(llm.requests) == 4 and llm.tool_names[-1] == []  # 20 周を待たない
    assert "繰り返し" not in results[0] and "繰り返し" in results[1]  # 2 回目で、まず注意する
    assert store.get_chat(chat_id)["state"] == DONE
    assert answer.startswith("分かったこと") and "同じ操作" in answer


def test_calls_that_differ_are_not_counted_as_a_repeat(store, memory):
    llm = FakeLLM(update_memory("一"), update_memory("二"), update_memory("一"), update_memory("二"), Reply("答え"))

    chat_id = run_with(store, memory, llm, max_turns=20)

    messages = store.messages(chat_id)
    assert store.get_chat(chat_id)["note"] == "答え"
    assert all("繰り返し" not in m["content"] for m in messages if m["role"] == "tool")
    assert messages[-1]["content"] == "答え"


def test_the_model_is_told_when_few_turns_are_left(store, memory):
    replies = [update_memory(str(n)) for n in range(4)]
    llm = FakeLLM(*replies, Reply("答え"))

    chat_id = run_with(store, memory, llm, max_turns=6)

    # 知らせは、その呼び出しの末尾にだけ足す。先頭のシステムプロンプトを変えると、
    # 推論サーバのキャッシュが効かなくなり、打ち切りの間際がいちばん遅くなる。
    last = [request[-1] for request in llm.requests]
    assert all("あと" not in request[0]["content"] for request in llm.requests)
    assert ["あと" in message["content"] for message in last] == [False, False, False, True, True]
    assert "あと 3 回" in last[3]["content"] and "あと 2 回" in last[4]["content"]
    assert all("あと" not in m["content"] for m in store.messages(chat_id))  # 記録には残さない


def test_system_prompt_comes_first_and_contains_memory(store, memory):
    memory.write("好きな色は青")
    llm = FakeLLM(Reply("青です"))

    start(store, memory, llm, "好きな色は？")

    first, second = llm.requests[0]
    assert first["role"] == "system"
    assert "好きな色は青" in first["content"]
    assert second == {"role": "user", "content": "好きな色は？"}


def test_llm_error_marks_chat_failed(store, memory):
    llm = FakeLLM(ConnectionError("推論サーバに繋がらない"))

    chat_id = start(store, memory, llm)

    chat = store.get_chat(chat_id)
    assert chat["state"] == FAILED
    assert "推論サーバに繋がらない" in chat["note"]


def test_tool_call_left_without_result_is_patched_on_resume(store, memory):
    """ツール実行の途中でコアが止まると、結果のない呼び出しが残る。再開時に補う。"""
    chat_id = store.create_chat("途中で止まった")
    store.add_message(chat_id, "user", "覚えて")
    store.add_message(
        chat_id,
        "assistant",
        "",
        tool_calls=[
            {"id": "c1", "type": "function", "function": {"name": "memory_update", "arguments": "{}"}},
            {"id": "c2", "type": "function", "function": {"name": "memory_update", "arguments": "{}"}},
        ],
    )
    store.add_message(chat_id, "tool", "更新した", tool_call_id="c1")
    store.add_message(chat_id, "user", "もう一度")
    llm = FakeLLM(Reply("はい"))

    Agent(store, llm, place(Tools(memory, Unavailable("実行先なし"))), max_turns=20).run(chat_id)

    sent = llm.requests[0][1:]
    assert [(m["role"], m.get("tool_call_id")) for m in sent] == [
        ("user", None),
        ("assistant", None),
        ("tool", "c1"),
        ("tool", "c2"),
        ("user", None),
    ]
    assert "中断" in sent[3]["content"]


def test_empty_tool_call_id_is_kept(store, memory):
    llm = FakeLLM(update_memory("青", call_id=""), Reply("覚えました"))

    start(store, memory, llm)

    assert llm.requests[1][-1]["tool_call_id"] == ""


def test_system_prompt_lists_the_folders(store, memory):
    llm = FakeLLM(Reply("はい"))
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")
    tools = Tools(memory, Unavailable("実行先なし"))

    Agent(store, llm, place(tools, ("/work/a", "/work/b")), max_turns=20).run(chat_id)

    system = llm.requests[0][0]["content"]
    assert "/work/a" in system and "/work/b" in system


def test_system_prompt_says_when_no_folder_is_set(store, memory):
    llm = FakeLLM(Reply("はい"))

    start(store, memory, llm)

    assert "フォルダは設定されていない" in llm.requests[0][0]["content"]


def test_stop_request_during_a_tool_call_leaves_the_chat_interrupted(store, memory):
    llm = FakeLLM(update_memory("青"), Reply("ここまで来てはいけない"))
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "覚えて")
    tools = Tools(memory, Unavailable("実行先なし"))
    agent = Agent(store, llm, place(tools), max_turns=20)
    original = tools.call

    def call_then_stop(name, arguments):
        agent.request_stop()  # ツールの実行中に、コアの終了が始まった
        return original(name, arguments)

    tools.call = call_then_stop

    agent.run(chat_id)

    assert store.get_chat(chat_id)["state"] == INTERRUPTED
    assert len(llm.requests) == 1


def test_run_after_stop_request_does_nothing_but_mark_interrupted(store, memory):
    llm = FakeLLM(Reply("呼ばれない"))
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")
    agent = Agent(store, llm, place(Tools(memory, Unavailable("実行先なし"))), max_turns=20)

    agent.request_stop()
    agent.run(chat_id)

    assert store.get_chat(chat_id)["state"] == INTERRUPTED
    assert llm.requests == []


def test_system_prompt_lists_allowed_hosts(store, memory):
    llm = FakeLLM(Reply("はい"))
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")
    tools = Tools(memory, Unavailable("実行先なし"))

    Agent(
        store, llm, place(tools, ("/work/a",), ("pypi.org",)), max_turns=20
    ).run(chat_id)

    system = llm.requests[0][0]["content"]
    assert "pypi.org" in system
    assert "外のネットワークには繋がりません" not in system


def test_system_prompt_says_network_is_closed_without_allowed_hosts(store, memory):
    llm = FakeLLM(Reply("はい"))
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")
    tools = Tools(memory, Unavailable("実行先なし"))

    Agent(store, llm, place(tools, ("/work/a",)), max_turns=20).run(chat_id)

    assert "外のネットワークには繋がりません" in llm.requests[0][0]["content"]


def test_progress_shows_the_growing_answer_and_is_cleared_at_the_end(store, memory):
    progress = Progress()
    seen = []

    def answer(on_text, should_stop):
        on_text("途中")
        seen.append(progress.get(1))
        on_text("まで")
        return Reply("途中まで")

    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")
    tools = Tools(memory, Unavailable("実行先なし"))
    Agent(store, FakeLLM(answer), place(tools), max_turns=20, progress=progress).run(chat_id)

    assert seen == [{"text": "途中", "activity": ""}]
    assert progress.get(chat_id) is None


def test_progress_names_the_tool_that_is_running(store, memory):
    progress = Progress()
    llm = FakeLLM(update_memory("好きな色は青\n二行目"), Reply("覚えました"))
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "覚えて")
    tools = Tools(memory, Unavailable("実行先なし"))
    seen = []
    original = tools.call

    def call_and_look(name, arguments):
        seen.append(progress.get(chat_id))
        return original(name, arguments)

    tools.call = call_and_look

    Agent(store, llm, place(tools), max_turns=20, progress=progress).run(chat_id)

    assert seen == [{"text": "", "activity": "memory_update：好きな色は青 … を実行中"}]


def test_stopping_while_the_model_answers_keeps_the_partial_answer(store, memory):
    progress = Progress()

    def answer(on_text, should_stop):
        on_text("ここまで書いた")
        progress.request_stop(1)
        assert should_stop()
        raise Stopped("ここまで書いた")

    llm = FakeLLM(answer)
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")
    tools = Tools(memory, Unavailable("実行先なし"))

    Agent(store, llm, place(tools), max_turns=20, progress=progress).run(chat_id)

    chat = store.get_chat(chat_id)
    assert (chat["state"], chat["note"]) == (INTERRUPTED, "中止しました")
    assert store.messages(chat_id)[-1]["content"] == "ここまで書いた"
    assert len(llm.requests) == 1


def test_stopping_between_tools_skips_the_rest(store, memory):
    progress = Progress()
    two_calls = Reply(
        content="",
        tool_calls=[
            ToolCall("c1", "memory_update", {"text": "一つ目"}),
            ToolCall("c2", "memory_update", {"text": "二つ目"}),
        ],
    )
    llm = FakeLLM(two_calls, Reply("ここまで来てはいけない"))
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")
    tools = Tools(memory, Unavailable("実行先なし"))
    original = tools.call

    def call_then_stop(name, arguments):
        progress.request_stop(chat_id)
        return original(name, arguments)

    tools.call = call_then_stop

    Agent(store, llm, place(tools), max_turns=20, progress=progress).run(chat_id)

    assert memory.read() == "一つ目"
    assert store.get_chat(chat_id)["state"] == INTERRUPTED
    assert len(llm.requests) == 1


def ask(question, call_id="q1"):
    return Reply(content="", tool_calls=[ToolCall(call_id, "ask_user", {"question": question})])


def test_asking_the_user_stops_and_waits_with_the_question_as_the_note(store, memory):
    llm = FakeLLM(ask("名前は何にしますか？\n候補：a.txt、b.txt"), Reply("ここまで来てはいけない"))

    chat_id = start(store, memory, llm, "ファイルを作って")

    chat = store.get_chat(chat_id)
    assert (chat["state"], chat["note"]) == (WAITING, "名前は何にしますか？")
    messages = store.messages(chat_id)
    assert [m["role"] for m in messages] == ["user", "assistant", "tool", "assistant"]
    assert messages[-1]["content"] == "名前は何にしますか？\n候補：a.txt、b.txt"
    assert store.operations(chat_id)[0]["tool"] == "ask_user"
    assert len(llm.requests) == 1


def test_the_answer_continues_the_work_with_the_question_in_the_history(store, memory):
    llm = FakeLLM(ask("名前は？"), Reply("a.txt で作りました"))
    chat_id = start(store, memory, llm, "ファイルを作って")

    store.add_message(chat_id, "user", "a.txt")
    Agent(store, llm, place(Tools(memory, Unavailable("実行先なし"))), max_turns=20).run(chat_id)

    assert store.get_chat(chat_id)["state"] == DONE
    assert [m["role"] for m in llm.requests[1][1:]] == ["user", "assistant", "tool", "assistant", "user"]
    assert llm.requests[1][-2]["content"] == "名前は？"


def test_other_tools_in_the_same_reply_run_before_waiting(store, memory):
    reply = Reply(
        content="",
        tool_calls=[
            ToolCall("q1", "ask_user", {"question": "一つ目？"}),
            ToolCall("c1", "memory_update", {"text": "青"}),
            ToolCall("q2", "ask_user", {"question": "二つ目？"}),
        ],
    )

    chat_id = start(store, memory, FakeLLM(reply))

    assert memory.read() == "青"
    assert store.get_chat(chat_id)["state"] == WAITING
    assert store.messages(chat_id)[-1]["content"] == "一つ目？\n二つ目？"


def test_a_refused_question_does_not_wait(store, memory):
    llm = FakeLLM(ask(" "), Reply("聞かずに進めました"))

    chat_id = start(store, memory, llm)

    assert store.get_chat(chat_id)["state"] == DONE


def test_waiting_chats_survive_a_restart(store, memory):
    chat_id = start(store, memory, FakeLLM(ask("名前は？")))

    store.interrupt_working()

    assert store.get_chat(chat_id)["state"] == WAITING


def test_system_prompt_tells_when_to_ask(store, memory):
    llm = FakeLLM(Reply("はい"))

    start(store, memory, llm)

    assert "ask_user" in llm.requests[0][0]["content"]


def test_tokens_of_the_latest_call_are_kept_for_the_chat(store, memory):
    llm = FakeLLM(
        Reply(content="", tool_calls=update_memory("青").tool_calls, tokens=100),
        Reply("覚えました", tokens=180),
    )

    chat_id = start(store, memory, llm)

    assert store.get_chat(chat_id)["context_used"] == 180


def test_unknown_tokens_leave_the_previous_value(store, memory):
    chat_id = start(store, memory, FakeLLM(Reply("一回目", tokens=120)))
    store.add_message(chat_id, "user", "続き")

    Agent(store, FakeLLM(Reply("二回目")), place(Tools(memory, Unavailable("実行先なし"))), max_turns=5).run(chat_id)

    assert store.get_chat(chat_id)["context_used"] == 120


def test_chat_without_a_memory_is_told_so_and_cannot_update_one(store):
    llm = WatchingLLM(update_memory("内緒の話"), Reply("覚えられません"))
    chat_id = store.create_chat("内緒")
    store.add_message(chat_id, "user", "内緒の話を覚えて")

    Agent(store, llm, place(Tools(None, Unavailable("実行先なし"))), max_turns=5).run(chat_id)

    system = llm.requests[0][0]["content"]
    assert "# memory.md" not in system and "memory_update" not in system
    assert "覚えられない" in system
    assert "memory_update" not in llm.tool_names[0]
    assert store.operations(chat_id)[0]["ok"] is False  # モデルが勝手に呼んでも、断る


def test_saved_chat_is_still_offered_memory_update(store, memory):
    llm = WatchingLLM(Reply("やあ"))

    start(store, memory, llm)

    assert "memory_update" in llm.tool_names[0]
    assert "# memory.md" in llm.requests[0][0]["content"]


def test_each_chat_gets_the_workplace_of_its_own_project(store, memory):
    asked = []

    def workplaces(project_id):
        asked.append(project_id)
        folders = {"resume": ("/work/resume",), "research": ()}[project_id]
        hosts = {"resume": (), "research": ("duckduckgo.com",)}[project_id]
        return Workplace(Tools(memory, Unavailable("実行先なし")), folders, hosts, usable=True)

    llm = FakeLLM(Reply("はい"))
    agent = Agent(store, llm, workplaces, max_turns=5)
    for project_id in ("resume", "research"):
        chat_id = store.create_chat("依頼", project_id=project_id)
        store.add_message(chat_id, "user", "依頼")
        agent.run(chat_id)

    resume, research = (request[0]["content"] for request in llm.requests)
    assert asked == ["resume", "research"]
    assert "/work/resume" in resume and "duckduckgo.com" not in resume
    assert "/work/resume" not in research and "duckduckgo.com" in research
    assert "作業用の場所" in research and "使えません" not in research


def test_memory_of_another_project_never_enters_the_prompt(store, tmp_path):
    memories = {name: Memory(tmp_path / name / "memory.md", limit=2200) for name in ("resume", "research")}
    places = {name: Workplace(Tools(m, Unavailable("実行先なし")), (), (), False) for name, m in memories.items()}
    llm = FakeLLM(update_memory("住所は東京"), Reply("覚えました"), Reply("知りません"))
    agent = Agent(store, llm, places.__getitem__, max_turns=5)

    for project_id in ("resume", "research"):
        chat_id = store.create_chat("依頼", project_id=project_id)
        store.add_message(chat_id, "user", "依頼")
        agent.run(chat_id)

    assert memories["resume"].read() == "住所は東京" and memories["research"].read() == ""
    assert "住所は東京" not in llm.requests[-1][0]["content"]


def test_system_prompt_tells_today_and_that_the_web_is_open(store, memory):
    import datetime

    llm = FakeLLM(Reply("はい"))
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")
    tools = Tools(memory, Unavailable("実行先なし"))
    workplaces = lambda project_id: Workplace(tools, (), (), usable=True, open_web=True)

    Agent(store, llm, workplaces, max_turns=5, today=lambda: datetime.date(2026, 12, 14)).run(chat_id)

    system = llm.requests[0][0]["content"]
    assert "今日は 2026-12-14" in system
    assert "web_search" in system and "どこへでも" in system


class Reader:
    """read_file に、決まった長さの文章を返す道具。"""

    memory = None

    def __init__(self, size):
        self._size = size
        self.calls = 0

    def definitions(self):
        return []

    def call(self, name, arguments):
        from poterie.tools import ToolResult

        self.calls += 1
        return ToolResult(ok=True, output=f"{self.calls} 回目" + "あ" * self._size, log="読んだ")


def read(number):
    return Reply("", [ToolCall(f"r{number}", "read_file", {"path": "a.pdf", "pages": str(number)})], tokens=None)


def reading_chat(store, llm, size=1000, limit=None, max_turns=20):
    """「要約して」と頼み、道具が size 文字ずつ返すチャットを、最後まで回す。"""
    chat_id = store.create_chat("要約して")
    store.add_message(chat_id, "user", "要約して")
    agent = Agent(store, llm, place(Reader(size)), max_turns=max_turns, context_limit=lambda: limit)
    agent.run(chat_id)
    return chat_id


def tool_contents(request):
    return [message["content"] for message in request if message["role"] == "tool"]


def test_nothing_is_trimmed_while_the_context_has_room(store):
    llm = FakeLLM(read(1), read(2), Reply("要約です"))

    chat_id = reading_chat(store, llm, limit=100_000)

    assert store.trim(chat_id) is None
    assert all("省いた" not in content for content in tool_contents(llm.requests[-1]))


def test_old_results_are_trimmed_after_notes_when_the_context_is_nearly_full(store):
    # まだ 1 度も使用量が分かっていないので、1 文字を 1 トークンと見る。3 回読むと 3,000 を超える。
    llm = WatchingLLM(read(1), read(2), read(3), Reply("# 依頼\n要約する\n# 分かったこと\n1〜2 回目の中身"), Reply("要約です"))

    chat_id = reading_chat(store, llm, limit=4000)

    notes_request, last_request = llm.requests[3], llm.requests[4]
    assert llm.tool_names[3] == [] and "引き継ぎ" in notes_request[-1]["content"]  # 道具なしで、要点を書かせる
    assert "3 回目" not in "".join(tool_contents(notes_request))  # 残す分は、要点の依頼に入れない
    trim = store.trim(chat_id)
    assert "1〜2 回目の中身" in trim["notes"]
    contents = tool_contents(last_request)
    assert "省いた" in contents[0] and "省いた" in contents[1] and contents[2].startswith("3 回目")
    assert any("1〜2 回目の中身" in message["content"] for message in last_request if message["role"] == "user")
    # 記録は全量のまま。要点は、発言としては残さない。
    assert all("省いた" not in m["content"] for m in store.messages(chat_id))
    assert [m["role"] for m in store.messages(chat_id)].count("assistant") == 4
    assert store.get_chat(chat_id)["state"] == DONE


def test_trim_stays_where_it_is_until_the_context_fills_again(store):
    llm = FakeLLM(read(1), read(2), read(3), Reply("要点"), read(4), Reply("要約です"))

    chat_id = reading_chat(store, llm, limit=4000)

    after_trim, next_turn = llm.requests[4], llm.requests[5]
    assert next_turn[: len(after_trim)] == after_trim  # 先頭が同じなので、推論サーバのキャッシュが効く


def test_trim_lowers_the_recorded_usage_so_that_it_is_not_repeated(store):
    llm = FakeLLM(read(1), read(2), read(3), Reply("要点"), Reply("要約です"))

    chat_id = reading_chat(store, llm, limit=4000)

    assert len(llm.requests) == 5  # 要点を頼むのは 1 回だけ


def test_failing_to_write_notes_still_trims(store):
    llm = FakeLLM(read(1), read(2), read(3), LLMError("推論サーバが 500 を返した。"), Reply("要約です"))

    chat_id = reading_chat(store, llm, limit=4000)

    assert store.trim(chat_id)["notes"] == ""
    assert store.get_chat(chat_id)["state"] == DONE


def test_overflow_is_answered_by_trimming_and_trying_once_more(store):
    # 上限が分からないので、送る前には省けない。推論サーバに断られてから省く。
    llm = FakeLLM(read(1), read(2), ContextOverflow("推論サーバが 400 を返した。"), Reply("要約です"))

    chat_id = reading_chat(store, llm)

    assert store.get_chat(chat_id)["state"] == DONE
    contents = tool_contents(llm.requests[-1])
    assert "省いた" in contents[0] and contents[1].startswith("2 回目")  # 直前の結果は残す
    assert store.trim(chat_id)["notes"] == ""  # 余裕がないので、要点は頼まない


def test_overflow_that_trimming_cannot_fix_fails_with_the_reason(store):
    llm = FakeLLM(read(1), ContextOverflow("推論サーバが 400 を返した。"))

    chat_id = reading_chat(store, llm)

    chat = store.get_chat(chat_id)
    assert chat["state"] == FAILED and "コンテキストに収まらない" in chat["note"]
    assert len(llm.requests) == 2  # 省けるものがないので、やり直さない


def test_chat_that_already_overflowed_can_go_on_with_the_next_message(store):
    llm = FakeLLM(read(1), read(2), ContextOverflow("400"), ContextOverflow("400"))
    chat_id = reading_chat(store, llm, size=5000)
    assert store.get_chat(chat_id)["state"] == FAILED

    store.add_message(chat_id, "user", "続けて")
    agent = Agent(store, FakeLLM(Reply("続きです")), place(Reader(10)), max_turns=20, context_limit=lambda: 4000)
    agent.run(chat_id)

    assert store.get_chat(chat_id)["state"] == DONE


class MeteringLLM(FakeLLM):
    """使用量を返す。この見本では、2 文字が 1 トークン。"""

    def complete(self, messages, tools, on_text=None, should_stop=None):
        from poterie import context

        reply = super().complete(messages, tools, on_text, should_stop)
        sent = context.chars(messages) + len(reply.content)
        return Reply(reply.content, reply.tool_calls, tokens=sent // 2)


def test_estimate_follows_the_measured_usage_of_the_chat(store):
    # 1 文字 1 トークンと見ると 3 回目で省くことになるが、実測は半分なので、6 回目まで省かない。
    llm = MeteringLLM(*[read(number) for number in range(1, 7)], Reply("要点"), Reply("要約です"))

    chat_id = reading_chat(store, llm, limit=4000)

    assert "引き継ぎ" in llm.requests[6][-1]["content"] and len(llm.requests) == 8
    assert store.trim(chat_id)["notes"] == "要点"
    assert store.get_chat(chat_id)["context_used"] < 4000 * 0.8


def test_stopping_while_notes_are_written_leaves_no_half_written_notes(store):
    def stopped_halfway(on_text, should_stop):
        raise Stopped("# 依頼\n書きかけ")

    llm = FakeLLM(read(1), read(2), read(3), stopped_halfway)

    chat_id = reading_chat(store, llm, limit=4000)

    assert store.get_chat(chat_id)["state"] == INTERRUPTED
    assert all("書きかけ" not in message["content"] for message in store.messages(chat_id))
    assert store.trim(chat_id) is None
