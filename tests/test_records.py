import itertools

import pytest

from poterie import store as store_module
from poterie.records import SECRET_FIRST_ID, Records
from poterie.store import DONE, INTERRUPTED, WORKING, Store


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "poterie.db"


@pytest.fixture
def records(db_path):
    return Records(Store(db_path), Store.in_memory(first_id=SECRET_FIRST_ID))


def test_secret_chat_never_touches_the_database_file(records, db_path):
    before = db_path.read_bytes()

    chat_id = records.create_chat("内緒の依頼", state=WORKING, secret=True)
    records.add_message(chat_id, "user", "内緒の話")
    records.add_operation(chat_id, "shell", {"command": "ls"}, "a.txt", ok=True)
    records.set_context_used(chat_id, 100)
    records.set_state(chat_id, DONE, "内緒の答え")
    records.delete_chat(chat_id)

    assert db_path.read_bytes() == before


def test_secret_chat_reads_like_any_other_chat(records):
    chat_id = records.create_chat("内緒の依頼", secret=True)
    records.add_message(chat_id, "user", "内緒の話")
    records.add_operation(chat_id, "shell", {"command": "ls"}, "a.txt", ok=True)
    records.set_state(chat_id, DONE, "答え")
    records.set_context_used(chat_id, 100)

    chat = records.get_chat(chat_id)
    assert (chat["secret"], chat["note"], chat["context_used"]) == (True, "答え", 100)
    assert [message["content"] for message in records.messages(chat_id)] == ["内緒の話"]
    assert [operation["tool"] for operation in records.operations(chat_id)] == ["shell"]
    assert records.begin_work(chat_id) is True
    assert records.begin_work(chat_id) is False


def test_saved_chat_goes_to_the_database_and_is_not_secret(records, db_path):
    chat_id = records.create_chat("ふつうの依頼")
    records.add_message(chat_id, "user", "残る話")

    assert records.get_chat(chat_id)["secret"] is False
    assert Store(db_path).messages(chat_id)[0]["content"] == "残る話"


def test_numbers_of_secret_chats_come_from_their_own_range(records):
    saved = records.create_chat("ふつう")
    secret = records.create_chat("内緒", secret=True)

    assert saved < SECRET_FIRST_ID <= secret
    assert records.get_chat(999) is None
    assert records.get_chat(SECRET_FIRST_ID + 999) is None


def test_list_shows_both_kinds_newest_first(records, monkeypatch):
    clock = itertools.count()
    monkeypatch.setattr(store_module, "_now", lambda: f"2026-12-11T10:00:{next(clock):02d}")
    first = records.create_chat("ふつう 1")
    second = records.create_chat("内緒", secret=True)
    third = records.create_chat("ふつう 2")

    listed = records.list_chats()

    assert [chat["id"] for chat in listed] == [third, second, first]
    assert [chat["secret"] for chat in listed] == [False, True, False]


def test_interrupt_working_covers_both_kinds(records):
    saved = records.create_chat("ふつう", state=WORKING)
    secret = records.create_chat("内緒", state=WORKING, secret=True)

    assert records.interrupt_working() == 2
    assert {records.get_chat(saved)["state"], records.get_chat(secret)["state"]} == {INTERRUPTED}


def test_delete_removes_only_the_chosen_chat(records):
    saved = records.create_chat("ふつう")
    secret = records.create_chat("内緒", secret=True)

    assert records.delete_chat(secret) is True

    assert [chat["id"] for chat in records.list_chats()] == [saved]


def test_secret_chats_are_gone_after_a_restart(records, db_path):
    saved = records.create_chat("ふつう")
    records.create_chat("内緒", secret=True)

    reopened = Records(Store(db_path), Store.in_memory(first_id=SECRET_FIRST_ID))

    assert [chat["id"] for chat in reopened.list_chats()] == [saved]


def test_project_is_kept_for_both_kinds_and_filters_the_list(records):
    saved = records.create_chat("ふつう", project_id="research")
    secret = records.create_chat("内緒", secret=True, project_id="research")
    records.create_chat("ほか")

    assert records.get_chat(secret)["project_id"] == "research"
    assert {chat["id"] for chat in records.list_chats(project_id="research")} == {saved, secret}


def test_deleting_the_chats_of_a_project_covers_both_kinds_and_any_state(records):
    kept = records.create_chat("ほか")
    saved = records.create_chat("ふつう", state=WORKING, project_id="research")
    records.add_message(saved, "user", "発言")
    records.add_operation(saved, "shell", {}, "結果", ok=True)
    secret = records.create_chat("内緒", secret=True, project_id="research")

    assert records.delete_chats_of("research") == 2

    assert [chat["id"] for chat in records.list_chats()] == [kept]
    assert records.messages(saved) == [] and records.operations(saved) == []
    assert records.get_chat(secret) is None


def test_trim_of_a_secret_chat_never_touches_the_database_file(records, db_path):
    saved = records.create_chat("ふつう")
    secret = records.create_chat("秘密", secret=True)
    records.set_trim(saved, until=3, notes="ふつうの要点")
    records.set_trim(secret, until=5, notes="ひみつの要点")

    assert records.trim(secret) == {"until": 5, "notes": "ひみつの要点"}
    assert records.trim(saved) == {"until": 3, "notes": "ふつうの要点"}
    assert "ひみつの要点".encode() not in db_path.read_bytes()
