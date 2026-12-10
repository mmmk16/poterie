import json

import httpx

from poterie.llm import LLM, ToolCall


def make_llm(message: dict, seen: list | None = None) -> LLM:
    """決まった message を返す偽の llama-server に繋いだ LLM を作る。"""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": message}]})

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


def test_tools_are_omitted_when_empty():
    seen = []
    llm = make_llm({"role": "assistant", "content": "ok"}, seen)

    llm.complete([], tools=[])

    assert "tools" not in json.loads(seen[0].content)
