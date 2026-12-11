"""設定の読み込み。既定値 < config.toml < 環境変数 の順に上書きする。"""

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_LLM_URL = "http://127.0.0.1:9931"
SIMPLE_KEYS = ("llm_url", "memory_limit", "max_turns", "exec_timeout", "output_limit")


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
    folders: tuple[Path, ...] = ()
    allowed_hosts: tuple[str, ...] = ()
    exec_timeout: int = 60
    output_limit: int = 20000
    llm: LLMSettings = LLMSettings()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "poterie.db"

    @property
    def memory_path(self) -> Path:
        return self.data_dir / "memory.md"

    @property
    def connection_path(self) -> Path:
        return self.data_dir / "connection.json"

    @property
    def config_path(self) -> Path:
        return self.data_dir / "config.toml"

    @property
    def llm_log_path(self) -> Path:
        return self.data_dir / "llama-server.log"

    @property
    def proxy_config_path(self) -> Path:
        return self.data_dir / "squid.conf"


def load(env: Mapping[str, str] = os.environ, home: Path | None = None) -> Config:
    """設定を読む。データ置き場の既定は ~/.poterie。"""
    data_dir = Path(env.get("POTERIE_HOME") or (home or Path.home()) / ".poterie")
    config_file = Config(data_dir).config_path
    values = tomllib.loads(config_file.read_text()) if config_file.exists() else {}
    known = {key: values[key] for key in SIMPLE_KEYS if key in values}
    if "allowed_hosts" in values:
        known["allowed_hosts"] = tuple(values["allowed_hosts"])
    if "folders" in values:
        known["folders"] = tuple(Path(folder).expanduser() for folder in values["folders"])
    if "llm" in values:
        known["llm"] = _llm_settings(values["llm"])
    if env.get("POTERIE_LLM_URL"):
        known["llm_url"] = env["POTERIE_LLM_URL"]
    return Config(data_dir=data_dir, **known)


def _llm_settings(values: dict) -> LLMSettings:
    # 知らないキーは、上の階層と同じく読み飛ばす。
    values = {key: value for key, value in values.items() if key in LLMSettings.__dataclass_fields__}
    if "model" in values:
        values["model"] = Path(values["model"]).expanduser()
    return LLMSettings(**values)
