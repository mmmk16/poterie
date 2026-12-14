import json

import httpx

import pytest

from poterie.llm import ContextOverflow, LLM, LLMError, Stopped, ToolCall, read_stream


def chunk(delta: dict, finish_reason: str | None = None) -> str:
    """llama-server が逐次で返す 1 行。実物で確かめた形に合わせている。"""
    body = {"choices": [{"finish_reason": finish_reason, "index": 0, "delta": delta}]}
    return f"data: {json.dumps(body, ensure_ascii=False)}"


def stream_of(message: dict) -> list[str]:
    """完成した message を、逐次の行の並びに直す。"""
    lines = [chunk({"role": "assistant", "content": None})]
    if message.get("content"):
        lines.append(chunk({"content": message["content"]}))
    for index, call in enumerate(message.get("tool_calls") or []):
        lines.append(chunk({"tool_calls": [{"index": index, **call}]}))
    return lines + [chunk({}, "stop"), "data: [DONE]"]


def make_llm(message: dict, seen: list | None = None) -> LLM:
    """決まった message を逐次で返す偽の llama-server に繋いだ LLM を作る。"""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, text="\n\n".join(stream_of(message)) + "\n\n")

    return LLM("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_text_reply():
    llm = make_llm({"role": "assistant", "content": "こんにちは"})

    reply = llm.complete([{"role": "user", "content": "やあ"}], tools=[])

    assert reply.content == "こんにちは"
    assert reply.tool_calls == []


def test_tool_call_reply_parses_arguments():
    llm = make_llm(
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "memory_update", "arguments": '{"text": "青"}'},
                }
            ],
        }
    )

    reply = llm.complete([{"role": "user", "content": "覚えて"}], tools=[])

    assert reply.content == ""
    assert reply.tool_calls == [ToolCall(id="call_1", name="memory_update", arguments={"text": "青"})]


def test_broken_arguments_become_empty():
    llm = make_llm(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "c", "type": "function", "function": {"name": "t", "arguments": "{oops"}}],
        }
    )

    reply = llm.complete([], tools=[])

    assert reply.tool_calls == [ToolCall(id="c", name="t", arguments={})]


def test_request_goes_to_chat_completions_with_messages_and_tools():
    seen = []
    llm = make_llm({"role": "assistant", "content": "ok"}, seen)
    messages = [{"role": "user", "content": "やあ"}]
    tools = [{"type": "function", "function": {"name": "t"}}]

    llm.complete(messages, tools)

    (request,) = seen
    assert request.url == "http://llm.test/v1/chat/completions"
    body = json.loads(request.content)
    assert body["messages"] == messages
    assert body["tools"] == tools
    assert body["stream"] is True


def test_tools_are_omitted_when_empty():
    seen = []
    llm = make_llm({"role": "assistant", "content": "ok"}, seen)

    llm.complete([], tools=[])

    assert "tools" not in json.loads(seen[0].content)


def call_piece(index: int, arguments: str, **first) -> str:
    """ツール呼び出しの断片 1 つ。first には、最初の断片だけに入る id と name を渡す。"""
    function = {"arguments": arguments}
    call = {"index": index, "function": function}
    if first:
        call |= {"id": first["id"], "type": "function"}
        function["name"] = first["name"]
    return chunk({"tool_calls": [call]})


def test_text_arrives_piece_by_piece():
    lines = [
        chunk({"role": "assistant", "content": None}),
        chunk({"content": "1"}),
        "",
        chunk({"content": "、"}),
        chunk({"content": "2"}),
        chunk({}, "stop"),
        "data: [DONE]",
    ]
    pieces = []

    reply = read_stream(lines, on_text=pieces.append)

    assert pieces == ["1", "、", "2"]
    assert reply.content == "1、2"
    assert reply.tool_calls == []


def test_tool_call_fragments_are_joined():
    """実物の llama-server が返した並び。名前と id は最初の断片に、引数は細切れで届く。"""
    lines = [
        chunk({"role": "assistant", "content": None}),
        call_piece(0, "{", id="1syd", name="shell"),
        call_piece(0, '"command":"'),
        call_piece(0, "ls"),
        call_piece(0, " -la"),
        call_piece(0, '"'),
        call_piece(0, "}"),
        chunk({}, "tool_calls"),
        "data: [DONE]",
    ]

    reply = read_stream(lines)

    assert reply.tool_calls == [ToolCall(id="1syd", name="shell", arguments={"command": "ls -la"})]


def test_several_tool_calls_are_kept_apart_by_index():
    lines = [
        call_piece(0, '{"command":', id="a", name="shell"),
        call_piece(1, '{"path":', id="b", name="read_file"),
        call_piece(0, '"pwd"}'),
        call_piece(1, '"/a"}'),
        "data: [DONE]",
    ]

    reply = read_stream(lines)

    assert reply.tool_calls == [
        ToolCall(id="a", name="shell", arguments={"command": "pwd"}),
        ToolCall(id="b", name="read_file", arguments={"path": "/a"}),
    ]


def test_thinking_text_is_not_part_of_the_answer():
    lines = [chunk({"reasoning_content": "考え中"}), chunk({"content": "答え"}), "data: [DONE]"]
    pieces = []

    reply = read_stream(lines, on_text=pieces.append)

    assert (reply.content, pieces) == ("答え", ["答え"])


def test_reading_stops_when_asked_and_keeps_what_arrived():
    lines = [chunk({"content": "ここまで"}), chunk({"content": "この先"}), "data: [DONE]"]
    arrived = []

    with pytest.raises(Stopped) as stopped:
        read_stream(lines, on_text=arrived.append, should_stop=lambda: bool(arrived))

    assert stopped.value.content == "ここまで"


def test_error_in_the_middle_of_the_stream_is_raised_with_its_reason():
    error = {"error": {"code": 400, "message": "context size exceeded", "type": "exceed_context_size_error"}}

    for line in (f"data: {json.dumps(error)}", f"error: {json.dumps(error['error'])}"):
        with pytest.raises(LLMError, match="context size exceeded"):
            read_stream([chunk({"content": "途中"}), line, "data: [DONE]"])


def test_lines_that_are_not_json_are_skipped():
    lines = [": ping", "data: ", "data: keep-alive", chunk({"content": "答え"}), "data: [DONE]"]

    assert read_stream(lines).content == "答え"


def test_http_error_carries_the_reason_from_the_server():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "the request exceeds the available context size"}})

    llm = LLM("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))

    with pytest.raises(LLMError, match="400.*exceeds the available context size"):
        llm.complete([], tools=[])


USAGE_LINE = "data: " + json.dumps(
    # 実物で確かめた形。使用量は、choices が空の最後の行に載る。
    {"choices": [], "usage": {"prompt_tokens": 29, "completion_tokens": 2, "total_tokens": 31}}
)


def test_tokens_are_read_from_the_usage_line():
    lines = [chunk({"content": "はい"}), chunk({}, "stop"), USAGE_LINE, "data: [DONE]"]

    reply = read_stream(lines)

    assert reply.content == "はい"
    assert reply.tokens == 31


def test_cached_tokens_are_already_part_of_the_prompt_tokens():
    # OpenAI の形では、cached_tokens は prompt_tokens の内訳。足し直さない。
    usage = {"prompt_tokens": 500, "completion_tokens": 20, "prompt_tokens_details": {"cached_tokens": 480}}
    lines = [chunk({"content": "はい"}), "data: " + json.dumps({"choices": [], "usage": usage})]

    assert read_stream(lines).tokens == 520


def test_tokens_are_unknown_when_the_server_does_not_report_usage():
    assert read_stream(stream_of({"content": "はい"})).tokens is None


def test_request_asks_for_usage():
    seen = []
    make_llm({"content": "はい"}, seen).complete([{"role": "user", "content": "やあ"}], tools=[])

    assert json.loads(seen[0].content)["stream_options"] == {"include_usage": True}


def test_context_overflow_is_told_apart_from_other_refusals():
    """形は、llama.cpp のソース（server-context.cpp）で確かめたもの。"""
    errors = {
        "over": {
            "code": 400,
            "message": "request (33615 tokens) exceeds the available context size (32768 tokens), try increasing it",
            "type": "exceed_context_size_error",
            "n_prompt_tokens": 33615,
            "n_ctx": 32768,
        },
        "other": {"code": 400, "message": "tools param requires --jinja flag", "type": "invalid_request_error"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": errors[request.headers["x-case"]]})

    def ask(case):
        client = httpx.Client(transport=httpx.MockTransport(handler), headers={"x-case": case})
        LLM("http://llm.test", client=client).complete([], tools=[])

    with pytest.raises(ContextOverflow, match="33615 tokens"):
        ask("over")
    with pytest.raises(LLMError) as other:
        ask("other")
    assert not isinstance(other.value, ContextOverflow)
