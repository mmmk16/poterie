import pytest
from fastapi.testclient import TestClient

from poterie.api import create_app
from poterie.memory import Memory
from poterie.progress import Progress
from poterie.records import SECRET_FIRST_ID, Records
from poterie.store import DONE, WORKING, Store

TOKEN = "secret-token"


class FakeProjects:
    """「既定」と「調べもの」がある。notes と blocked に、プロジェクトごとの値を入れられる。"""

    def __init__(self, notes=None, blocked=None, memories=None):
        self._notes = notes or {}
        self._blocked = blocked or {}
        self._memories = memories or {}
        self.removed = []

    def memory(self, project_id):
        return self._memories.get(project_id)

    def exists(self, project_id):
        return project_id in ("default", "research", "vault")

    def secret(self, project_id):
        return project_id == "vault"

    def note(self, project_id):
        return self._notes.get(project_id, "")

    def blocked(self, project_id):
        return self._blocked.get(project_id, [])

    def add(self, project):
        self.added = project

    def remove(self, project_id):
        self.removed.append(project_id)

    def list(self):
        return [
            {"id": "default", "name": "既定", "folders": ["/work/a"], "allowed_hosts": [], "note": self.note("default")},
            {"id": "research", "name": "調べもの", "folders": [], "allowed_hosts": ["duckduckgo.com"], "note": self.note("research")},
        ]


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
    return Records(Store(tmp_path / "poterie.db"), Store.in_memory(first_id=SECRET_FIRST_ID))


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "memory.md", limit=2200)


@pytest.fixture
def client(store, memory):
    app = create_app(store, StubAgent(store), TOKEN, FakeProjects(memories={"default": memory}))
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})


def test_request_without_token_is_rejected(store):
    client = TestClient(create_app(store, StubAgent(store), TOKEN, FakeProjects()))

    assert client.get("/health").status_code == 401
    assert client.get("/chats").status_code == 401


def test_request_with_wrong_token_is_rejected(store):
    client = TestClient(create_app(store, StubAgent(store), TOKEN, FakeProjects()))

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
    assert client.get("/memory?project=default").json()["text"] == "好きな色は青"
    assert client.get("/memory?project=nowhere").status_code == 404


def test_secret_project_has_no_memory_to_show(client):
    assert client.get("/memory?project=vault").json() == {"text": None, "limit": 0}


def test_chat_is_working_from_creation_until_agent_finishes(store):
    agent = StubAgent(store)
    client = TestClient(
        create_app(store, agent, TOKEN, FakeProjects()), headers={"Authorization": f"Bearer {TOKEN}"}
    )

    chat_id = client.post("/chats", json={"message": "一言目"}).json()["id"]
    client.post(f"/chats/{chat_id}/messages", json={"message": "二言目"})

    assert agent.states_at_start == [WORKING, WORKING]


def test_schema_pages_are_not_served(store):
    client = TestClient(create_app(store, StubAgent(store), TOKEN, FakeProjects()))

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code != 200


def test_toolbox_status(store):
    app = create_app(
        store, StubAgent(store), TOKEN, FakeProjects(notes={"default": "Docker が動いていない"})
    )
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})

    assert client.get("/toolbox").json() == {"available": False, "note": "Docker が動いていない"}


def test_toolbox_is_available_when_there_is_no_note(client):
    assert client.get("/toolbox").json() == {"available": True, "note": ""}


def test_blocked_hosts_are_listed(store):
    app = create_app(
        store, StubAgent(store), TOKEN, FakeProjects(blocked={"research": ["example.com"]})
    )
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})

    assert client.get("/toolbox/blocked?project=research").json() == {"hosts": ["example.com"]}
    assert client.get("/toolbox/blocked").json() == {"hosts": []}  # 既定のプロジェクトの分
    assert client.get("/toolbox/blocked?project=nowhere").status_code == 404


def test_blocked_hosts_default_to_none(client):
    assert client.get("/toolbox/blocked").json() == {"hosts": []}


@pytest.fixture
def research_memory(tmp_path):
    return Memory(tmp_path / "projects" / "research" / "memory.md", limit=2200)


@pytest.fixture
def settings_client(store, tmp_path, research_memory):
    projects = FakeProjects(memories={"research": research_memory})
    app = create_app(store, StubAgent(store), TOKEN, projects, settings_path=tmp_path / ".poterie" / "config.toml")
    app.state.projects = projects  # テストから、何が頼まれたかを見る
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})


def test_settings_are_read_and_written(settings_client, tmp_path):
    values = settings_client.get("/settings").json()
    assert values["projects"][0]["folders"] == []

    (tmp_path / "work").mkdir()
    values["projects"][0]["folders"] = [str(tmp_path / "work")]
    values["llm"]["context"] = 8192
    assert settings_client.put("/settings", json=values).status_code == 200

    assert settings_client.get("/settings").json() == values
    assert "8192" in (tmp_path / ".poterie" / "config.toml").read_text()


def test_wrong_settings_are_refused_with_the_reason(settings_client, tmp_path):
    values = settings_client.get("/settings").json()
    values["projects"][0]["allowed_hosts"] = ["bad host"]

    response = settings_client.put("/settings", json=values)

    assert response.status_code == 422
    assert "bad host" in response.json()["detail"]
    assert not (tmp_path / ".poterie" / "config.toml").exists()


@pytest.fixture
def progress_client(store):
    progress = Progress()
    app = create_app(store, StubAgent(store), TOKEN, FakeProjects(), progress=progress)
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


def test_chat_carries_context_usage_once_both_numbers_are_known(store):
    limit = [None]
    app = create_app(store, StubAgent(store), TOKEN, FakeProjects(), context_limit=lambda: limit[0])
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
    chat_id = store.create_chat("依頼")
    assert client.get(f"/chats/{chat_id}").json()["context"] is None  # まだモデルを呼んでいない

    store.set_context_used(chat_id, 20316)
    assert client.get(f"/chats/{chat_id}").json()["context"] is None  # 上限が分からない

    limit[0] = 32768
    assert client.get(f"/chats/{chat_id}").json()["context"] == {"used": 20316, "limit": 32768}


def test_secret_chat_is_created_in_memory_and_marked(client, tmp_path):
    before = (tmp_path / "poterie.db").read_bytes()

    chat_id = client.post("/chats", json={"message": "内緒の話", "project": "vault"}).json()["id"]

    assert chat_id >= SECRET_FIRST_ID  # シークレットなプロジェクトのチャットは、メモリにだけ置く
    assert client.get(f"/chats/{chat_id}").json()["secret"] is True
    assert client.get(f"/chats/{chat_id}").json()["messages"][-1]["content"] == "答え"
    assert [chat["secret"] for chat in client.get("/chats").json()] == [True]
    assert (tmp_path / "poterie.db").read_bytes() == before


def test_chat_is_saved_unless_its_project_is_secret(client):
    # チャットごとに secret を頼んでも、効かない。決めるのはプロジェクト。
    chat_id = client.post("/chats", json={"message": "ふつうの話", "secret": True}).json()["id"]

    assert chat_id < SECRET_FIRST_ID
    assert client.get(f"/chats/{chat_id}").json()["secret"] is False


def test_projects_are_listed(client):
    listed = client.get("/projects").json()

    assert [project["id"] for project in listed] == ["default", "research"]
    assert listed[1]["allowed_hosts"] == ["duckduckgo.com"]


def test_chat_is_made_in_the_asked_project(client):
    plain = client.post("/chats", json={"message": "既定で"}).json()["id"]
    research = client.post("/chats", json={"message": "調べて", "project": "research"}).json()["id"]

    assert client.get(f"/chats/{plain}").json()["project_id"] == "default"
    assert client.get(f"/chats/{research}").json()["project_id"] == "research"
    assert [chat["id"] for chat in client.get("/chats?project=research").json()] == [research]
    assert len(client.get("/chats").json()) == 2


def test_chat_in_an_unknown_project_is_refused(client):
    refused = client.post("/chats", json={"message": "x", "project": "nowhere"})

    assert refused.status_code == 404
    assert client.get("/chats").json() == []


def test_toolbox_status_is_per_project(store):
    projects = FakeProjects(notes={"research": "フォルダが設定されていない。"})
    app = create_app(store, StubAgent(store), TOKEN, projects)
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})

    assert client.get("/toolbox").json()["available"] is True
    assert client.get("/toolbox?project=research").json() == {
        "available": False,
        "note": "フォルダが設定されていない。",
    }
    assert client.get("/toolbox?project=nowhere").status_code == 404


def with_second_project(tmp_path):
    """設定ファイルに「既定」と「調べもの」を書いておく。"""
    path = tmp_path / ".poterie" / "config.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        '[[projects]]\nid = "default"\nname = "既定"\n[[projects]]\nid = "research"\nname = "調べもの"\n'
    )


def test_deleting_a_project_removes_it_with_its_chats_without_a_restart(settings_client, store, tmp_path):
    with_second_project(tmp_path)
    kept = store.create_chat("既定の話")
    gone = store.create_chat("調べもの", project_id="research")
    store.add_message(gone, "user", "消える発言")
    secret = store.create_chat("内緒の調べもの", secret=True, project_id="research")

    assert settings_client.delete("/projects/research").json() == {"id": "research"}

    assert [chat["id"] for chat in store.list_chats()] == [kept]
    assert store.messages(gone) == [] and store.get_chat(secret) is None
    assert [item["id"] for item in settings_client.get("/settings").json()["projects"]] == ["default"]
    assert settings_client.app.state.projects.removed == ["research"]  # コンテナと覚え書きの片付け


def test_project_with_a_working_chat_cannot_be_deleted(settings_client, store, tmp_path):
    with_second_project(tmp_path)
    working = store.create_chat("作業中", state=WORKING, project_id="research")

    refused = settings_client.delete("/projects/research")

    assert refused.status_code == 409 and "作業中" in refused.json()["detail"]
    assert store.get_chat(working) is not None
    assert len(settings_client.get("/settings").json()["projects"]) == 2  # 何も書かれていない
    assert settings_client.app.state.projects.removed == []


def test_the_last_project_and_unknown_ones_cannot_be_deleted(settings_client, store):
    chat_id = store.create_chat("既定の話")

    assert settings_client.delete("/projects/default").status_code == 409
    assert settings_client.delete("/projects/nowhere").status_code == 404
    assert store.get_chat(chat_id) is not None


def test_applying_settings_does_not_remove_projects(settings_client, store, tmp_path):
    with_second_project(tmp_path)
    chat_id = store.create_chat("調べもの", project_id="research")
    values = settings_client.get("/settings").json()

    values["projects"].pop()  # 古い画面からの適用
    refused = settings_client.put("/settings", json=values)

    assert refused.status_code == 422 and "増減" in refused.json()["detail"]
    assert store.get_chat(chat_id) is not None
    assert len(settings_client.get("/settings").json()["projects"]) == 2


def test_project_is_added_to_the_config_file_and_to_the_running_core(store, tmp_path):
    projects = FakeProjects()
    path = tmp_path / ".poterie" / "config.toml"
    app = create_app(store, StubAgent(store), TOKEN, projects, settings_path=path)
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
    (tmp_path / "work").mkdir()

    created = client.post("/projects", json={"name": "新しい仕事", "folders": [str(tmp_path / "work")]})

    assert created.status_code == 200
    written = client.get("/settings").json()["projects"]
    assert [project["name"] for project in written] == ["既定", "新しい仕事"]
    assert created.json() == written[1] and written[1]["id"]
    # メイン画面から足したプロジェクトは、どこへでも出られ、検索を使える。
    assert written[1]["allowed_hosts"] == [] and written[1]["open_web"] is True
    assert projects.added.open_web is True
    assert projects.added.id == written[1]["id"]
    assert projects.added.folders == (tmp_path / "work",)
    assert projects.added.secret is False and written[1]["secret"] is False


def test_project_can_be_added_as_secret(store, tmp_path):
    projects = FakeProjects()
    app = create_app(
        store, StubAgent(store), TOKEN, projects, settings_path=tmp_path / ".poterie" / "config.toml"
    )
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})

    created = client.post("/projects", json={"name": "金庫", "secret": True}).json()

    assert created["secret"] is True and projects.added.secret is True


def test_project_with_a_wrong_folder_is_refused_and_nothing_is_added(store, tmp_path):
    projects = FakeProjects()
    app = create_app(
        store, StubAgent(store), TOKEN, projects, settings_path=tmp_path / ".poterie" / "config.toml"
    )
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})

    refused = client.post("/projects", json={"name": "x", "folders": ["/no/such/folder"]})

    assert refused.status_code == 422 and "/no/such/folder" in refused.json()["detail"]
    assert not hasattr(projects, "added")
    assert not (tmp_path / ".poterie" / "config.toml").exists()


def test_chat_carries_its_trim_and_message_ids(store):
    app = create_app(store, StubAgent(store), TOKEN, FakeProjects())
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
    chat_id = store.create_chat("依頼")
    store.add_message(chat_id, "user", "依頼")
    assert client.get(f"/chats/{chat_id}").json()["trim"] is None

    until = store.messages(chat_id)[0]["id"]
    store.set_trim(chat_id, until=until, notes="要点")

    body = client.get(f"/chats/{chat_id}").json()
    assert body["trim"] == {"until": until, "notes": "要点"}
    assert body["messages"][0]["id"] == until


def test_pdf_reads_carry_the_pages_they_covered(store):
    app = create_app(store, StubAgent(store), TOKEN, FakeProjects())
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
    chat_id = store.create_chat("依頼")
    read = "/w/a.PDF を読んだ（PDF、全 161 ページのうち 9〜20 ページ。続きは、pages に「21-」を渡すこと。）"
    store.add_operation(chat_id, "read_file", {"path": "/w/a.PDF", "pages": "9-"}, read, ok=True)
    store.add_operation(chat_id, "read_file", {"path": "/w/a.pdf"}, "失敗：全 3 ページのうち 9 ページはない", ok=False)
    store.add_operation(chat_id, "read_file", {"path": "/w/a.txt"}, "/w/a.txt を読んだ。", ok=True)
    store.add_operation(chat_id, "shell", {"command": "echo 全 3 ページ。"}, "全 3 ページ。", ok=True)

    operations = client.get(f"/chats/{chat_id}").json()["operations"]

    assert operations[0]["pages"] == {"total": 161, "first": 9, "last": 20}
    assert all("pages" not in operation for operation in operations[1:])
