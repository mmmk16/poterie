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


def test_delete_chat_removes_its_messages_and_operations_only(store):
    kept = store.create_chat("残す")
    store.add_message(kept, "user", "残る発言")
    gone = store.create_chat("消す")
    store.add_message(gone, "user", "消える発言")
    store.add_operation(gone, "shell", {"command": "ls"}, "a.txt", ok=True)

    assert store.delete_chat(gone) is True

    assert store.get_chat(gone) is None
    assert store.messages(gone) == []
    assert store.operations(gone) == []
    assert [chat["id"] for chat in store.list_chats()] == [kept]
    assert len(store.messages(kept)) == 1


def test_delete_chat_leaves_a_working_chat(store):
    chat_id = store.create_chat("依頼", state=WORKING)
    store.add_message(chat_id, "user", "依頼")

    assert store.delete_chat(chat_id) is False

    assert store.get_chat(chat_id) is not None
    assert len(store.messages(chat_id)) == 1


def test_deleted_id_is_not_reused(store):
    first = store.create_chat("消す")
    store.delete_chat(first)

    assert store.create_chat("次") > first


def test_context_used_is_unknown_until_set(store):
    chat_id = store.create_chat("依頼")
    assert store.get_chat(chat_id)["context_used"] is None

    before = store.get_chat(chat_id)["updated_at"]
    store.set_context_used(chat_id, 20316)

    chat = store.get_chat(chat_id)
    assert chat["context_used"] == 20316
    assert chat["updated_at"] == before  # 状態は変わっていないので、通知の種にしない


def test_database_made_before_context_used_is_upgraded(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE chats (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,"
            " state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,"
            " updated_at TEXT NOT NULL)"
        )
        db.execute("INSERT INTO chats (title, state, created_at, updated_at) VALUES ('古い', 'done', 't', 't')")

    store = Store(path)
    Store(path)  # 二度開いても、列を足し直さない

    assert store.get_chat(1)["context_used"] is None
    store.set_context_used(1, 5)
    assert store.get_chat(1)["context_used"] == 5


def test_in_memory_store_works_across_threads_and_marks_chats_secret():
    import threading

    store = Store.in_memory(first_id=500)
    made = []
    thread = threading.Thread(target=lambda: made.append(store.create_chat("別のスレッドから")))
    thread.start()
    thread.join()

    assert made == [500]
    assert store.get_chat(500)["secret"] is True
    assert store.list_chats()[0]["secret"] is True


def test_store_on_disk_marks_chats_not_secret(store):
    assert store.get_chat(store.create_chat("依頼"))["secret"] is False


def test_chat_belongs_to_the_project_it_was_made_in(store):
    plain = store.create_chat("既定で")
    research = store.create_chat("調べもの", project_id="research")

    assert store.get_chat(plain)["project_id"] == "default"
    assert store.get_chat(research)["project_id"] == "research"
    assert [chat["id"] for chat in store.list_chats(project_id="research")] == [research]
    assert len(store.list_chats()) == 2


def test_chats_made_before_projects_belong_to_the_default_project(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE chats (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,"
            " state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,"
            " updated_at TEXT NOT NULL)"
        )
        db.execute("INSERT INTO chats (title, state, created_at, updated_at) VALUES ('古い', 'done', 't', 't')")

    assert Store(path).get_chat(1)["project_id"] == "default"


def test_trim_is_unknown_until_set_and_the_latest_one_wins(store):
    chat_id = store.create_chat("依頼")
    assert store.trim(chat_id) is None

    store.set_trim(chat_id, until=5, notes="")
    store.set_trim(chat_id, until=9, notes="# 依頼\n要約")

    assert store.trim(chat_id) == {"until": 9, "notes": "# 依頼\n要約"}
    assert store.trim(store.create_chat("別")) is None


def test_messages_carry_their_ids(store):
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "一")
    store.add_message(chat_id, "assistant", "二")

    first, second = store.messages(chat_id)
    assert second["id"] > first["id"]


def test_trim_goes_away_with_its_chat_or_its_project(store):
    kept = store.create_chat("残す")
    gone = store.create_chat("消す")
    other = store.create_chat("別のプロジェクト", project_id="p1")
    for chat_id in (kept, gone, other):
        store.set_trim(chat_id, until=3, notes="要点")

    store.delete_chat(gone)
    store.delete_chats_of("p1")

    assert store.trim(gone) is None and store.trim(other) is None
    assert store.trim(kept) == {"until": 3, "notes": "要点"}


def test_database_made_before_trims_gets_the_table(tmp_path):
    path = tmp_path / "old.db"
    old = Store(path)
    chat_id = old.create_chat("依頼")
    import sqlite3

    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE trims")

    assert Store(path).trim(chat_id) is None
