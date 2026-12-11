import pytest
from fastapi.testclient import TestClient

from poterie.api import create_app
from poterie.memory import Memory
from poterie.progress import Progress
from poterie.store import DONE, WORKING, Store

TOKEN = "secret-token"


class StubAgent:
    """モデルを呼ばず、決まった答えを保存して完了にする。"""

    def __init__(self, store):
        self._store = store
        self.states_at_start = []

    def run(self, chat_id):
        self.states_at_start.append(self._store.get_chat(chat_id)["state"])
        self._store.add_message(chat_id, "assistant", "答え")
        self._store.set_state(chat_id, DONE, "答え")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "poterie.db")


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "memory.md", limit=2200)


@pytest.fixture
def client(store, memory):
    app = create_app(store, memory, StubAgent(store), TOKEN)
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})


def test_request_without_token_is_rejected(store, memory):
    client = TestClient(create_app(store, memory, StubAgent(store), TOKEN))

    assert client.get("/health").status_code == 401
    assert client.get("/chats").status_code == 401


def test_request_with_wrong_token_is_rejected(store, memory):
    client = TestClient(create_app(store, memory, StubAgent(store), TOKEN))

    response = client.get("/health", headers={"Authorization": "Bearer wrong"})

    assert response.status_code == 401


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_create_chat_then_read_answer(client):
    created = client.post("/chats", json={"message": "こんにちは"})

    assert created.status_code == 200
    chat = client.get(f"/chats/{created.json()['id']}").json()
    assert chat["state"] == DONE
    assert chat["title"] == "こんにちは"
    assert [(m["role"], m["content"]) for m in chat["messages"]] == [
        ("user", "こんにちは"),
        ("assistant", "答え"),
    ]
    assert chat["operations"] == []


def test_long_first_message_is_shortened_for_title(client):
    created = client.post("/chats", json={"message": "あ" * 100})

    chat = client.get(f"/chats/{created.json()['id']}").json()
    assert len(chat["title"]) == 40


def test_list_chats(client):
    first = client.post("/chats", json={"message": "一つ目"}).json()["id"]
    second = client.post("/chats", json={"message": "二つ目"}).json()["id"]

    chats = client.get("/chats").json()

    assert [c["id"] for c in chats] == [second, first]
    assert chats[0]["state"] == DONE


def test_send_message_to_existing_chat(client):
    chat_id = client.post("/chats", json={"message": "一言目"}).json()["id"]

    response = client.post(f"/chats/{chat_id}/messages", json={"message": "二言目"})

    assert response.status_code == 200
    roles = [m["role"] for m in client.get(f"/chats/{chat_id}").json()["messages"]]
    assert roles == ["user", "assistant", "user", "assistant"]


def test_send_message_while_working_is_refused(client, store):
    chat_id = client.post("/chats", json={"message": "一言目"}).json()["id"]
    store.set_state(chat_id, WORKING)

    response = client.post(f"/chats/{chat_id}/messages", json={"message": "割り込み"})

    assert response.status_code == 409
    assert len(store.messages(chat_id)) == 2


def test_unknown_chat_is_404(client):
    assert client.get("/chats/999").status_code == 404
    assert client.post("/chats/999/messages", json={"message": "やあ"}).status_code == 404


def test_empty_message_is_rejected(client):
    assert client.post("/chats", json={"message": ""}).status_code == 422


def test_memory(client, memory):
    memory.write("好きな色は青")

    assert client.get("/memory").json() == {"text": "好きな色は青", "limit": 2200}


def test_chat_is_working_from_creation_until_agent_finishes(store, memory):
    agent = StubAgent(store)
    client = TestClient(
        create_app(store, memory, agent, TOKEN), headers={"Authorization": f"Bearer {TOKEN}"}
    )

    chat_id = client.post("/chats", json={"message": "一言目"}).json()["id"]
    client.post(f"/chats/{chat_id}/messages", json={"message": "二言目"})

    assert agent.states_at_start == [WORKING, WORKING]


def test_schema_pages_are_not_served(store, memory):
    client = TestClient(create_app(store, memory, StubAgent(store), TOKEN))

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code != 200


def test_toolbox_status(store, memory):
    app = create_app(store, memory, StubAgent(store), TOKEN, toolbox_note="Docker が動いていない")
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})

    assert client.get("/toolbox").json() == {"available": False, "note": "Docker が動いていない"}


def test_toolbox_is_available_when_there_is_no_note(client):
    assert client.get("/toolbox").json() == {"available": True, "note": ""}


def test_blocked_hosts_are_listed(store, memory):
    app = create_app(store, memory, StubAgent(store), TOKEN, blocked=lambda: ["example.com"])
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})

    assert client.get("/toolbox/blocked").json() == {"hosts": ["example.com"]}


def test_blocked_hosts_default_to_none(client):
    assert client.get("/toolbox/blocked").json() == {"hosts": []}


@pytest.fixture
def settings_client(store, memory, tmp_path):
    app = create_app(
        store, memory, StubAgent(store), TOKEN, settings_path=tmp_path / "config.toml"
    )
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})


def test_settings_are_read_and_written(settings_client, tmp_path):
    values = settings_client.get("/settings").json()
    assert values["folders"] == []

    (tmp_path / "work").mkdir()
    values["folders"] = [str(tmp_path / "work")]
    values["llm"]["context"] = 8192
    assert settings_client.put("/settings", json=values).status_code == 200

    assert settings_client.get("/settings").json() == values
    assert "8192" in (tmp_path / "config.toml").read_text()


def test_wrong_settings_are_refused_with_the_reason(settings_client, tmp_path):
    values = settings_client.get("/settings").json()
    values["allowed_hosts"] = ["bad host"]

    response = settings_client.put("/settings", json=values)

    assert response.status_code == 422
    assert "bad host" in response.json()["detail"]
    assert not (tmp_path / "config.toml").exists()


@pytest.fixture
def progress_client(store, memory):
    progress = Progress()
    app = create_app(store, memory, StubAgent(store), TOKEN, progress=progress)
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}), progress


def test_chat_carries_progress_only_while_working(progress_client, store):
    client, progress = progress_client
    chat_id = store.create_chat("依頼", state=WORKING)
    assert client.get(f"/chats/{chat_id}").json()["progress"] is None

    progress.begin(chat_id)
    progress.append(chat_id, "途中")

    assert client.get(f"/chats/{chat_id}").json()["progress"] == {"text": "途中", "activity": ""}


def test_stop_marks_a_working_chat(progress_client, store):
    client, progress = progress_client
    chat_id = store.create_chat("依頼", state=WORKING)
    progress.begin(chat_id)

    assert client.post(f"/chats/{chat_id}/stop").status_code == 200
    assert progress.stop_requested(chat_id)


def test_stop_is_refused_when_nothing_is_running(progress_client, store):
    client, _ = progress_client
    chat_id = store.create_chat("依頼")

    assert client.post(f"/chats/{chat_id}/stop").status_code == 409
    assert client.post("/chats/999/stop").status_code == 404


def test_delete_chat(client, store):
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")

    assert client.delete(f"/chats/{chat_id}").json() == {"id": chat_id}

    assert client.get(f"/chats/{chat_id}").status_code == 404
    assert client.get("/chats").json() == []


def test_delete_is_refused_while_working_or_for_an_unknown_chat(client, store):
    chat_id = store.create_chat("依頼", state=WORKING)

    refused = client.delete(f"/chats/{chat_id}")

    assert refused.status_code == 409
    assert "中止" in refused.json()["detail"]
    assert store.get_chat(chat_id) is not None
    assert client.delete("/chats/999").status_code == 404


def test_chat_carries_context_usage_once_both_numbers_are_known(store, memory):
    limit = [None]
    app = create_app(store, memory, StubAgent(store), TOKEN, context_limit=lambda: limit[0])
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
    chat_id = store.create_chat("依頼")
    assert client.get(f"/chats/{chat_id}").json()["context"] is None  # まだモデルを呼んでいない

    store.set_context_used(chat_id, 20316)
    assert client.get(f"/chats/{chat_id}").json()["context"] is None  # 上限が分からない

    limit[0] = 32768
    assert client.get(f"/chats/{chat_id}").json()["context"] == {"used": 20316, "limit": 32768}
