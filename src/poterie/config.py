"""設定の読み込み。既定値 < config.toml < 環境変数 の順に上書きする。"""

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_LLM_URL = "http://127.0.0.1:9931"
SIMPLE_KEYS = ("llm_url", "memory_limit", "max_turns", "exec_timeout", "output_limit")
DEFAULT_PROJECT_ID = "default"
DEFAULT_PROJECT_NAME = "既定"
# コンテナの名前とファイルの名前に使うので、文字を絞る。
PROJECT_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")


class InvalidConfig(ValueError):
    """config.toml の中身が誤っている。文面は人間に見せる理由。"""


@dataclass(frozen=True)
class Project:
    """チャットの集まりと、そこで許すこと。id は作るときに決め、変えない。"""

    id: str
    name: str
    folders: tuple[Path, ...] = ()  # モデルが触れてよいフォルダ
    allowed_hosts: tuple[str, ...] = ()  # コンテナから出てよい宛先
    secret: bool = False  # 真なら、チャットを記録に残さない。作るときに決め、変えない
    open_web: bool = False  # 真なら、どの宛先にも出られ、Web 検索を使える。allowed_hosts は使わない


@dataclass(frozen=True)
class LLMSettings:
    """推論サーバ（llama-server）の起動のしかた。既定は unsloth の推奨（思考なし）。"""

    model: Path | None = None  # GGUF ファイル。未設定なら、コアは推論サーバを起動しない
    context: int = 32768  # 指定しないとモデルの最大長で確保され、メモリを使い切る
    parallel: int = 1
    reasoning: bool = False
    temperature: float = 0.7
    top_p: float = 0.8
    top_k: int = 20
    presence_penalty: float = 1.5


@dataclass(frozen=True)
class Config:
    """コアと CLI が共有する設定。"""

    data_dir: Path
    llm_url: str = DEFAULT_LLM_URL
    memory_limit: int = 2200
    max_turns: int = 20
    projects: tuple[Project, ...] = (Project(DEFAULT_PROJECT_ID, DEFAULT_PROJECT_NAME),)
    exec_timeout: int = 60
    output_limit: int = 20000
    llm: LLMSettings = LLMSettings()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "poterie.db"


    @property
    def connection_path(self) -> Path:
        return self.data_dir / "connection.json"

    @property
    def config_path(self) -> Path:
        return self.data_dir / "config.toml"

    @property
    def llm_log_path(self) -> Path:
        return self.data_dir / "llama-server.log"

    def memory_path(self, project_id: str) -> Path:
        """そのプロジェクトの覚え書き。「既定」は、プロジェクトができる前からの置き場のまま。"""
        if project_id == DEFAULT_PROJECT_ID:
            return self.data_dir / "memory.md"
        return self.data_dir / "projects" / project_id / "memory.md"

    @property
    def search_config_path(self) -> Path:
        """検索サーバ（SearXNG）の設定ファイル。立てるたびに書く。"""
        return self.data_dir / "searxng-settings.yml"

    def proxy_config_path(self, project_id: str) -> Path:
        """そのプロジェクトの、出口の中継の設定ファイル。"""
        return self.data_dir / f"squid-{project_id}.conf"

    def project(self, project_id: str) -> Project | None:
        return next((project for project in self.projects if project.id == project_id), None)


def load(env: Mapping[str, str] = os.environ, home: Path | None = None) -> Config:
    """設定を読む。データ置き場の既定は ~/.poterie。"""
    data_dir = Path(env.get("POTERIE_HOME") or (home or Path.home()) / ".poterie")
    config_file = Config(data_dir).config_path
    try:
        values = tomllib.loads(config_file.read_text()) if config_file.exists() else {}
    except tomllib.TOMLDecodeError as error:
        raise InvalidConfig(f"TOML として読めない：{error}") from None
    known = {key: values[key] for key in SIMPLE_KEYS if key in values}
    known["projects"] = _projects(values)
    if "llm" in values:
        known["llm"] = _llm_settings(values["llm"])
    if env.get("POTERIE_LLM_URL"):
        known["llm_url"] = env["POTERIE_LLM_URL"]
    return Config(data_dir=data_dir, **known)


def _projects(values: dict) -> tuple[Project, ...]:
    """プロジェクトの並びを読む。

    [[projects]] がなければ、以前の書き方（全体で 1 組の folders と allowed_hosts）を
    「既定」のプロジェクトとして扱う。
    """
    tables = values.get("projects") or [
        {"id": DEFAULT_PROJECT_ID, "name": DEFAULT_PROJECT_NAME}
        | {key: values[key] for key in ("folders", "allowed_hosts") if key in values}
    ]
    projects = tuple(_project(table) for table in tables)
    ids = [project.id for project in projects]
    if len(set(ids)) != len(ids):
        raise InvalidConfig(f"プロジェクトの id が重なっている：{'、'.join(ids)}")
    return projects


def _project(table: dict) -> Project:
    project_id = table.get("id")
    if not isinstance(project_id, str) or not PROJECT_ID.fullmatch(project_id):
        raise InvalidConfig(
            f"プロジェクトの id は、英小文字・数字・「-」で 31 文字までで書くこと：{project_id!r}"
        )
    name = table.get("name")
    if not isinstance(name, str) or not name.strip():
        raise InvalidConfig(f"プロジェクト {project_id} に name がない。")
    return Project(
        id=project_id,
        name=name,
        folders=tuple(Path(folder).expanduser() for folder in table.get("folders", ())),
        allowed_hosts=tuple(table.get("allowed_hosts", ())),
        secret=table.get("secret") is True,
        open_web=table.get("open_web") is True,
    )


def _llm_settings(values: dict) -> LLMSettings:
    # 知らないキーは、上の階層と同じく読み飛ばす。
    values = {key: value for key, value in values.items() if key in LLMSettings.__dataclass_fields__}
    if "model" in values:
        values["model"] = Path(values["model"]).expanduser()
    return LLMSettings(**values)
