"""モデルに送る並びを、コンテキストに収まるように組み立てる。記録は変えない。

古い道具の結果を短い文に置き換える。どこまで置き換えるか（trim）は、チャットごとに覚える。
trim は {"until": 発言の id, "notes": 省く前にモデルが書いた引き継ぎ}。until までの道具の結果を省く。
"""

import json
from collections.abc import Callable

STUB = "（古い結果なので省いた。{size} 文字あった。要るなら、同じ呼び出しをもう一度行うこと。）"
NOTES = """\
（コアからの知らせ）コンテキストを空けるため、ここより前の道具の結果は省きました。
省く前に、あなたが書いた引き継ぎは次のとおりです。

{notes}"""
# これより短い結果は、省かない。置き換えの文のほうが長くなり、中身も失うため。
KEPT_LENGTH = 200
# まだモデルを呼んでいないチャットでの、1 文字あたりのトークン数。多めに見る。
UNKNOWN_RATE = 1.0


def view(history: list[dict], trim: dict | None = None) -> list[dict]:
    """記録の発言を、モデルに渡す形に並べる。trim があれば、その位置までの道具の結果を省く。"""
    until = trim["until"] if trim else 0
    messages = []
    for row in history:
        wire = {"role": row["role"], "content": row["content"]}
        if row["tool_calls"]:
            wire["tool_calls"] = row["tool_calls"]
        if row["tool_call_id"] is not None:
            wire["tool_call_id"] = row["tool_call_id"]
        if row["id"] <= until and _trimmable(row):
            wire["content"] = STUB.format(size=len(row["content"]))
        messages.append(wire)
        if row["id"] == until and trim["notes"]:
            messages.append({"role": "user", "content": NOTES.format(notes=trim["notes"])})
    return messages


def chars(messages: list[dict]) -> int:
    """並びの文字数。道具の呼び出しも数える。"""
    return sum(
        len(message["content"]) + len(json.dumps(message.get("tool_calls") or "", ensure_ascii=False))
        for message in messages
    )


def rate(used: int | None, overhead: int, view: list[dict]) -> float:
    """このチャットでの、1 文字あたりのトークン数。

    used は、直前の呼び出しのトークン数。そのとき送ったのは、最後のモデルの発言までと、
    overhead（システムプロンプトと道具の定義の文字数）。
    """
    seen = measured(view)
    if used is None or not seen:
        return UNKNOWN_RATE
    return used / (overhead + chars(seen))


def measured(view: list[dict]) -> list[dict]:
    """直前の呼び出しの使用量に入っている部分。最後のモデルの発言まで。なければ空。"""
    last = max((index for index, message in enumerate(view) if message["role"] == "assistant"), default=-1)
    return view[: last + 1]


def cut(history: list[dict], trim: dict | None, fits: Callable[[list[dict]], bool]) -> int | None:
    """次に省く位置（発言の id）を決める。省けるものがなければ None。

    位置は、道具の結果の組の切れ目に置く。最後の組は残す。
    fits が真を返す、いちばん手前の位置を選ぶ。どこでも収まらなければ、いちばん奥。
    """
    until = trim["until"] if trim else 0
    notes = trim["notes"] if trim else ""
    candidates = [
        history[index - 1]["id"]
        for index in range(1, len(history))
        if history[index]["role"] != "tool"
        and history[index - 1]["id"] > until
        and any(row["id"] > until and _trimmable(row) for row in history[:index])
    ]
    for candidate in candidates:
        if fits(view(history, {"until": candidate, "notes": notes})):
            return candidate
    return candidates[-1] if candidates else None


def _trimmable(row: dict) -> bool:
    return row["role"] == "tool" and len(row["content"]) > KEPT_LENGTH
