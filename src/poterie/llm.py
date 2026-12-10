"""llama-server を呼ぶ OpenAI 互換クライアント。"""

import json
from dataclasses import dataclass, field

import httpx


@dataclass(frozen=True)
class ToolCall:
    """モデルが求めたツール呼び出し 1 件。"""

    id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class Reply:
    """モデルの返答。本文か、ツール呼び出しの並びのどちらかが入る。"""

    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLM:
    """推論サーバへの窓口。"""

    def __init__(self, base_url: str, client: httpx.Client | None = None):
        self._url = base_url.rstrip("/") + "/v1/chat/completions"
        # ローカルモデルの生成は長くかかるので、応答待ちに上限を設けない。
        self._client = client or httpx.Client(timeout=httpx.Timeout(None, connect=5))

    def complete(self, messages: list[dict], tools: list[dict]) -> Reply:
        """発言の並びを渡し、モデルの次の返答を得る。"""
        body = {"messages": messages}
        if tools:
            body["tools"] = tools
        response = self._client.post(self._url, json=body)
        response.raise_for_status()
        message = response.json()["choices"][0]["message"]
        calls = [_parse_call(call) for call in message.get("tool_calls") or []]
        return Reply(content=message.get("content") or "", tool_calls=calls)


def _parse_call(call: dict) -> ToolCall:
    """引数の JSON が壊れていたら空にする。不足はツール側がモデルに伝える。"""
    function = call["function"]
    try:
        arguments = json.loads(function.get("arguments") or "{}")
    except json.JSONDecodeError:
        arguments = {}
    if not isinstance(arguments, dict):
        arguments = {}
    return ToolCall(id=call["id"], name=function["name"], arguments=arguments)
