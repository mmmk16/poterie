import pytest

from poterie.store import DONE, INTERRUPTED, WORKING, Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "sub" / "poterie.db")


def test_create_chat_starts_as_done_with_title(store):
    chat_id = store.create_chat("最初の依頼")

    chat = store.get_chat(chat_id)
    assert chat["title"] == "最初の依頼"
    assert chat["state"] == DONE
    assert chat["note"] == ""


def test_get_missing_chat_returns_none(store):
    assert store.get_chat(999) is None


def test_set_state_updates_state_and_note(store):
    chat_id = store.create_chat("依頼")

    store.set_state(chat_id, WORKING, "考え中")

    chat = store.get_chat(chat_id)
    assert (chat["state"], chat["note"]) == (WORKING, "考え中")


def test_messages_keep_order_and_tool_fields(store):
    chat_id = store.create_chat("依頼")
    calls = [{"id": "c1", "type": "function", "function": {"name": "t", "arguments": "{}"}}]

    store.add_message(chat_id, "user", "こんにちは")
    store.add_message(chat_id, "assistant", "", tool_calls=calls)
    store.add_message(chat_id, "tool", "結果", tool_call_id="c1")

    messages = store.messages(chat_id)
    assert [m["role"] for m in messages] == ["user", "assistant", "tool"]
    assert messages[0]["content"] == "こんにちは"
    assert messages[1]["tool_calls"] == calls
    assert messages[2]["tool_call_id"] == "c1"


def test_operations_are_recorded(store):
    chat_id = store.create_chat("依頼")

    store.add_operation(chat_id, "memory_update", {"text": "青"}, "更新した", ok=True)

    (op,) = store.operations(chat_id)
    assert op["tool"] == "memory_update"
    assert op["args"] == {"text": "青"}
    assert op["result"] == "更新した"
    assert op["ok"] is True


def test_list_chats_newest_first(store):
    first = store.create_chat("一つ目")
    second = store.create_chat("二つ目")

    assert [c["id"] for c in store.list_chats()] == [second, first]


def test_interrupt_working_only_touches_working_chats(store):
    working = store.create_chat("作業中")
    finished = store.create_chat("完了")
    store.set_state(working, WORKING)

    assert store.interrupt_working() == 1

    assert store.get_chat(working)["state"] == INTERRUPTED
    assert store.get_chat(finished)["state"] == DONE


def test_data_survives_reopen(tmp_path):
    path = tmp_path / "poterie.db"
    chat_id = Store(path).create_chat("残る")

    assert Store(path).get_chat(chat_id)["title"] == "残る"


def test_create_chat_can_start_as_working(store):
    chat_id = store.create_chat("依頼", state=WORKING)

    assert store.get_chat(chat_id)["state"] == WORKING


def test_begin_work_succeeds_only_once(store):
    chat_id = store.create_chat("依頼")

    assert store.begin_work(chat_id) is True
    assert store.begin_work(chat_id) is False
    assert store.get_chat(chat_id)["state"] == WORKING
