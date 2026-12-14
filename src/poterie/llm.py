"""llama-server を呼ぶ OpenAI 互換クライアント。"""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import httpx


DATA_PREFIX = "data: "
DONE_MARK = "[DONE]"
ERROR_PREFIX = "error: "


@dataclass(frozen=True)
class ToolCall:
    """モデルが求めたツール呼び出し 1 件。"""

    id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class Reply:
    """モデルの返答。本文か、ツール呼び出しの並びのどちらかが入る。

    tokens は、この呼び出しで使ったトークン数（入力＋出力）。推論サーバが返さなければ None。
    """

    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens: int | None = None


class LLMError(Exception):
    """推論サーバが誤りを返した。文面は人間に見せる理由。"""


class ContextOverflow(LLMError):
    """送った並びが、コンテキストに収まらなかった。"""


OVERFLOW_TYPE = "exceed_context_size_error"


class Stopped(Exception):
    """読んでいる途中で、止めるよう言われた。content は、それまでに届いた本文。"""

    def __init__(self, content: str):
        super().__init__("中止された")
        self.content = content


def read_stream(
    lines: Iterable[str],
    on_text: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> Reply:
    """逐次で届く行（`data: {...}`）を読み、1 つの返答にまとめる。

    本文は届くたびに on_text に渡す。ツール呼び出しは番号（index）ごとに断片を繋ぐ。
    思考の文（reasoning_content）は答えに入れない。
    使用量（usage）は、choices が空の最後の行に載って届く。
    should_stop が真を返したら、Stopped を投げて読むのをやめる。
    途中で誤りが届いたら LLMError。JSON として読めない行は読み飛ばす。
    """
    content = ""
    calls: dict[int, dict] = {}
    tokens = None
    for line in lines:
        if should_stop is not None and should_stop():
            raise Stopped(content)
        if line.startswith(ERROR_PREFIX):
            raise LLMError(_reason(_loads(line[len(ERROR_PREFIX) :]), line))
        if not line.startswith(DATA_PREFIX):
            continue  # 空行や、接続を保つための行
        body = line[len(DATA_PREFIX) :]
        if body == DONE_MARK:
            break
        event = _loads(body)
        if event is None:
            continue
        if "error" in event:
            raise LLMError(_reason(event["error"], body))
        if usage := event.get("usage"):
            tokens = usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)
        choices = event.get("choices") or []
        delta = choices[0].get("delta", {}) if choices else {}
        if delta.get("content"):
            content += delta["content"]
            if on_text is not None:
                on_text(delta["content"])
        for piece in delta.get("tool_calls") or []:
            call = calls.setdefault(piece.get("index", 0), {"id": "", "name": "", "arguments": ""})
            function = piece.get("function") or {}
            call["id"] = piece.get("id") or call["id"]
            call["name"] = function.get("name") or call["name"]
            call["arguments"] += function.get("arguments") or ""
    return Reply(
        content=content,
        tool_calls=[_parse_call(calls[index]) for index in sorted(calls)],
        tokens=tokens,
    )


class LLM:
    """推論サーバへの窓口。"""

    def __init__(self, base_url: str, client: httpx.Client | None = None):
        self._url = base_url.rstrip("/") + "/v1/chat/completions"
        # ローカルモデルの生成は長くかかるので、応答待ちに上限を設けない。
        self._client = client or httpx.Client(timeout=httpx.Timeout(None, connect=5))

    def complete(
        self,
        messages: list[dict],
        tools: list[dict],
        on_text: Callable[[str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Reply:
        """発言の並びを渡し、モデルの次の返答を得る。

        返答は逐次で受け取り、本文は届くたびに on_text に渡す。
        should_stop が真を返したら接続を閉じ、Stopped を投げる。閉じると、推論サーバは生成をやめる。
        """
        # 使用量は、頼まないと逐次応答に載らない。
        body = {"messages": messages, "stream": True, "stream_options": {"include_usage": True}}
        if tools:
            body["tools"] = tools
        with self._client.stream("POST", self._url, json=body) as response:
            if response.is_error:
                error = (_loads(response.read().decode()) or {}).get("error")
                overflow = isinstance(error, dict) and error.get("type") == OVERFLOW_TYPE
                kind = ContextOverflow if overflow else LLMError
                raise kind(f"推論サーバが {response.status_code} を返した。{_reason(error, '')}")
            return read_stream(response.iter_lines(), on_text, should_stop)


def _loads(text: str) -> dict | None:
    """JSON のオブジェクトとして読む。読めなければ None。"""
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _reason(error: object, fallback: str) -> str:
    """誤りの中身から、人間に見せる文を取り出す。"""
    if isinstance(error, dict) and error.get("message"):
        return str(error["message"])
    return str(error) if error else fallback


def _parse_call(call: dict) -> ToolCall:
    """引数の JSON が壊れていたら空にする。不足はツール側がモデルに伝える。"""
    try:
        arguments = json.loads(call["arguments"] or "{}")
    except json.JSONDecodeError:
        arguments = {}
    if not isinstance(arguments, dict):
        arguments = {}
    return ToolCall(id=call["id"], name=call["name"], arguments=arguments)
