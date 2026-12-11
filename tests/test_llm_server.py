import httpx
import pytest

from poterie import llm_server
from poterie.config import LLMSettings
from poterie.llm_server import CannotLaunch, LLMServer

URL = "http://127.0.0.1:9931"


@pytest.fixture
def model(tmp_path):
    path = tmp_path / "model.gguf"
    path.write_text("")
    return path


def found(name):
    return f"/opt/bin/{name}"


def test_command_carries_every_setting(model):
    settings = LLMSettings(model=model)

    assert llm_server.command(settings, URL, which=found) == [
        "/opt/bin/llama-server",
        *["--model", str(model)],
        *["--host", "127.0.0.1", "--port", "9931"],
        *["--ctx-size", "32768", "--parallel", "1"],
        *["--reasoning", "off"],
        *["--temp", "0.7", "--top-p", "0.8", "--top-k", "20", "--presence-penalty", "1.5"],
    ]


def test_command_follows_changed_settings_and_url(model):
    settings = LLMSettings(model=model, context=8192, reasoning=True)

    command = llm_server.command(settings, "http://localhost:1234", which=found)

    assert command[command.index("--port") + 1] == "1234"
    assert command[command.index("--host") + 1] == "localhost"
    assert command[command.index("--ctx-size") + 1] == "8192"
    assert command[command.index("--reasoning") + 1] == "on"


def test_command_refuses_without_a_model(tmp_path):
    with pytest.raises(CannotLaunch, match="model"):
        llm_server.command(LLMSettings(), URL, which=found)
    with pytest.raises(CannotLaunch, match="nothing.gguf"):
        llm_server.command(LLMSettings(model=tmp_path / "nothing.gguf"), URL, which=found)


def test_command_refuses_when_llama_server_is_not_installed(model):
    with pytest.raises(CannotLaunch, match="llama-server"):
        llm_server.command(LLMSettings(model=model), URL, which=lambda name: None)


class FakeProcess:
    """偽の llama-server。code を入れると、終わったことになる。"""

    def __init__(self):
        self.code = None
        self.terminated = False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated = True
        self.code = 0

    def wait(self, timeout=None):
        return self.code


class World:
    """偽の環境。healthy を切り替えて、推論サーバが応えるかどうかを決める。"""

    def __init__(self, tmp_path, settings, ready_after_spawn=True):
        self.healthy = False
        self.ready_after_spawn = ready_after_spawn
        self.processes = []
        self.commands = []
        self.log = tmp_path / "llama-server.log"
        transport = httpx.MockTransport(lambda request: httpx.Response(200 if self.healthy else 503))
        self.server = LLMServer(
            settings,
            URL,
            self.log,
            spawn=self._spawn,
            client=httpx.Client(transport=transport),
            sleep=lambda seconds: None,
            which=found,
        )

    def _spawn(self, command, log_path):
        self.commands.append(command)
        self.processes.append(FakeProcess())
        self.healthy = self.ready_after_spawn
        return self.processes[-1]


def test_running_server_is_used_as_is_and_left_alone(tmp_path, model):
    world = World(tmp_path, LLMSettings(model=model))
    world.healthy = True

    world.server.launch()
    world.server.wait_until_ready()
    world.server.stop()

    assert world.processes == []
    assert world.server.note() == ""


def test_server_is_launched_when_none_is_running_and_stopped_at_the_end(tmp_path, model):
    world = World(tmp_path, LLMSettings(model=model))

    world.server.launch()
    world.server.wait_until_ready()
    assert world.commands == [llm_server.command(LLMSettings(model=model), URL, which=found)]
    assert world.server.note() == ""

    world.server.stop()
    assert world.processes[0].terminated


def test_without_a_model_nothing_is_launched_and_the_reason_is_noted(tmp_path):
    world = World(tmp_path, LLMSettings())

    world.server.launch()
    world.server.wait_until_ready()

    assert world.processes == []
    assert "model" in world.server.note()


def test_note_says_loading_until_the_model_is_ready(tmp_path, model):
    world = World(tmp_path, LLMSettings(model=model), ready_after_spawn=False)

    world.server.launch()
    assert "読み込" in world.server.note()

    world.healthy = True
    assert world.server.note() == ""


def test_waiting_gives_up_when_asked_to_stop(tmp_path, model):
    world = World(tmp_path, LLMSettings(model=model), ready_after_spawn=False)
    world.server.launch()

    world.server.wait_until_ready(should_stop=lambda: True)

    assert "読み込" in world.server.note()


def test_note_carries_the_end_of_the_log_when_the_server_dies(tmp_path, model):
    world = World(tmp_path, LLMSettings(model=model), ready_after_spawn=False)
    world.server.launch()
    world.log.write_text("読み込み開始\nerror: メモリが足りない\n")
    world.processes[0].code = 1

    world.server.wait_until_ready()

    assert "メモリが足りない" in world.server.note()


def test_note_reports_a_server_that_went_away(tmp_path, model):
    world = World(tmp_path, LLMSettings(model=model))
    world.healthy = True
    world.server.launch()

    world.healthy = False

    assert "繋がらない" in world.server.note()


def props_server(tmp_path, model, handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LLMServer(LLMSettings(model=model), URL, tmp_path / "log", client=client, which=found)


def test_context_size_is_read_from_props_and_remembered(tmp_path, model):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"default_generation_settings": {"n_ctx": 32768}})

    server = props_server(tmp_path, model, handler)

    assert server.context_size() == 32768
    assert server.context_size() == 32768
    assert paths == ["/props"]  # 起動中は変わらないので、一度だけ尋ねる


def test_context_size_is_unknown_while_the_server_does_not_answer(tmp_path, model):
    answers = [httpx.Response(503), httpx.Response(200, json={})]
    server = props_server(tmp_path, model, lambda request: answers.pop(0))

    assert server.context_size() is None  # 読み込み中
    assert server.context_size() is None  # 値がない
