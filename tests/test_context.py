from poterie import context


def call(call_id, name="read_file"):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": "{}"}}


def history(*sizes):
    """依頼のあと、道具を 1 回ずつ使った並び。sizes は、道具の結果の文字数。"""
    rows = [{"id": 1, "role": "user", "content": "要約して", "tool_calls": None, "tool_call_id": None}]
    for number, size in enumerate(sizes, start=1):
        rows.append(
            {"id": len(rows) + 1, "role": "assistant", "content": "", "tool_calls": [call(f"c{number}")], "tool_call_id": None}
        )
        rows.append(
            {"id": len(rows) + 1, "role": "tool", "content": "あ" * size, "tool_calls": None, "tool_call_id": f"c{number}"}
        )
    return rows


# チャット 33（長い PDF を読ませて、あふれた）の、道具の結果の文字数。
CHAT_33 = (272, 1019, 2207, 7475, 5951, 7522, 7163, 7649, 7891, 7595)


def test_view_without_a_trim_is_the_whole_history():
    view = context.view(history(100, 200))

    assert [message["role"] for message in view] == ["user", "assistant", "tool", "assistant", "tool"]
    assert view[1]["tool_calls"][0]["id"] == "c1" and "content" in view[1]
    assert view[2] == {"role": "tool", "content": "あ" * 100, "tool_call_id": "c1"}


def test_view_replaces_old_tool_results_and_keeps_calls_paired():
    rows = history(1000, 2000, 3000)

    view = context.view(rows, {"until": 5, "notes": ""})

    assert [message["role"] for message in view] == [row["role"] for row in rows]
    assert "省いた" in view[2]["content"] and "1000 文字" in view[2]["content"]
    assert "2000 文字" in view[4]["content"] and view[4]["tool_call_id"] == "c2"
    assert view[6]["content"] == "あ" * 3000  # 位置より後ろは、そのまま
    assert view[1]["tool_calls"] == rows[1]["tool_calls"]


def test_view_puts_the_notes_right_after_the_trimmed_part():
    view = context.view(history(1000, 2000, 3000), {"until": 5, "notes": "# 依頼\nPDF の要約"})

    assert [message["role"] for message in view][4:7] == ["tool", "user", "assistant"]
    assert "PDF の要約" in view[5]["content"] and "引き継ぎ" in view[5]["content"]


def test_view_is_the_same_every_time_for_the_same_trim():
    rows, trim = history(*CHAT_33), {"until": 15, "notes": "要点"}

    assert context.view(rows, trim) == context.view(rows, trim)


def test_cut_trims_as_little_as_needed_to_fit():
    rows = history(*CHAT_33)

    until = context.cut(rows, None, lambda view: context.chars(view) <= 30_000)

    view = context.view(rows, {"until": until, "notes": ""})
    assert context.chars(view) <= 30_000
    # 1 つ手前の切れ目では、収まらない。
    assert context.chars(context.view(rows, {"until": until - 2, "notes": ""})) > 30_000


def test_cut_always_keeps_the_last_group_of_results():
    rows = history(*CHAT_33)

    until = context.cut(rows, None, lambda view: False)  # どこで切っても収まらない

    assert until == rows[-3]["id"]
    view = context.view(rows, {"until": until, "notes": ""})
    assert view[-1]["content"] == "あ" * CHAT_33[-1] and "省いた" in view[-3]["content"]


def test_cut_before_a_new_user_message_trims_every_result():
    rows = history(*CHAT_33) + [
        {"id": 22, "role": "user", "content": "続けて", "tool_calls": None, "tool_call_id": None}
    ]

    assert context.cut(rows, None, lambda view: False) == 21


def test_cut_returns_nothing_when_there_is_nothing_more_to_trim():
    rows = history(1000, 2000)
    last = context.cut(rows, None, lambda view: False)

    assert context.cut(rows, {"until": last, "notes": ""}, lambda view: False) is None
    assert context.cut(history(), None, lambda view: False) is None


def test_cut_moves_only_forward_from_the_current_trim():
    rows = history(*CHAT_33)

    until = context.cut(rows, {"until": 9, "notes": ""}, lambda view: True)

    assert until > 9


def test_rate_is_measured_from_the_last_call_of_the_chat():
    view = context.view(history(1000, 500))  # 直前の呼び出しが見たのは、最後のモデルの発言まで

    measured = context.chars(view[:4])
    assert context.rate(used=(measured + 100) // 2, overhead=100, view=view) == 0.5
    assert context.rate(used=None, overhead=100, view=view) == 1.0  # まだ呼んでいなければ、多めに見る
    assert context.rate(used=50, overhead=100, view=context.view(history())) == 1.0


def test_short_results_are_left_as_they_are():
    """置き換えの文より短い結果は、省くと長くなり、中身も失う。"""
    rows = history(30, 5000, 5000)

    view = context.view(rows, {"until": 5, "notes": ""})

    assert view[2]["content"] == "あ" * 30 and "省いた" in view[4]["content"]
    # 短い結果しかない範囲は、省く位置の候補にしない。
    assert context.cut(history(30, 40, 5000), None, lambda view: False) is None
