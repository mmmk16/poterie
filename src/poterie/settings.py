"""設定画面で扱う項目の読み書き。config.toml のうち、許可と推論サーバの部分を受け持つ。"""

import shutil
import tomllib
from dataclasses import asdict
from pathlib import Path

import tomli_w

from poterie import egress
from poterie.config import LLMSettings
from poterie.files import write_atomically

LLM_KEYS = ("model", "context", "temperature", "top_p", "top_k", "presence_penalty", "reasoning")
MIN_CONTEXT = 1024


class InvalidSettings(ValueError):
    """設定の値が誤っている。文面は人間に見せる理由。"""


def read(path: Path) -> dict:
    """画面で扱う項目を、既定値で埋めて返す。モデルが未設定なら空文字。"""
    values = _load(path)
    defaults = asdict(LLMSettings())
    llm = {key: values.get("llm", {}).get(key, defaults[key]) for key in LLM_KEYS}
    llm["model"] = str(llm["model"] or "")
    return {
        "folders": list(values.get("folders", [])),
        "allowed_hosts": list(values.get("allowed_hosts", [])),
        "llm": llm,
    }


def write(path: Path, values: dict) -> None:
    """検証してから書く。画面で扱わない項目は、元の値を残す。誤りがあれば何も書かない。

    path のあるフォルダ（データ置き場）を含むフォルダは、触れてよいフォルダにできない。"""
    _validate(values, data_dir=path.parent)
    merged = _load(path)
    merged["folders"] = _unique(values["folders"])
    merged["allowed_hosts"] = _unique(values["allowed_hosts"])
    llm = merged.get("llm", {}) | {key: values["llm"][key] for key in LLM_KEYS}
    if not llm["model"]:
        del llm["model"]  # 空文字は「未設定」
    merged["llm"] = llm

    backup = path.with_name(path.name + ".bak")
    if path.exists() and not backup.exists():
        shutil.copyfile(path, backup)  # 書き直すとコメントが消えるので、手で書いた元を 1 度だけ残す
    write_atomically(path, tomli_w.dumps(merged))


def _load(path: Path) -> dict:
    return tomllib.loads(path.read_text()) if path.exists() else {}


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _validate(values: dict, data_dir: Path) -> None:
    for key in ("folders", "allowed_hosts"):
        items = values.get(key)
        if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
            raise InvalidSettings(f"{key} は文字列の並びで書くこと。")
    for folder in values["folders"]:
        _validate_folder(folder, data_dir)
    for host in values["allowed_hosts"]:
        try:
            egress.validate_host(host)
        except egress.InvalidHost as error:
            raise InvalidSettings(str(error)) from None
    llm = values.get("llm")
    if not isinstance(llm, dict) or any(key not in llm for key in LLM_KEYS):
        raise InvalidSettings("llm の項目が足りない。")
    _validate_llm(llm)


def _validate_folder(folder: str, data_dir: Path) -> None:
    path = Path(folder).expanduser()
    if not path.is_absolute() or ":" in folder:
        raise InvalidSettings(f"フォルダは「:」を含まない絶対パスで書くこと：{folder}")
    if not path.is_dir():
        raise InvalidSettings(f"フォルダがない：{folder}")
    if data_dir.resolve().is_relative_to(path.resolve()):
        # ここを触れると、モデルが config.toml を書き換えて、許可を自分で広げられる。
        raise InvalidSettings(
            f"poterie のデータ置き場（{data_dir}）を含むフォルダは選べない：{folder}"
        )


def _validate_llm(llm: dict) -> None:
    model = llm["model"]
    if not isinstance(model, str):
        raise InvalidSettings("model はファイルのパスで書くこと。")
    if model and not Path(model).expanduser().is_file():
        raise InvalidSettings(f"モデルファイルがない：{model}")
    if not _is_number(llm["context"], whole=True) or llm["context"] < MIN_CONTEXT:
        raise InvalidSettings(f"context は {MIN_CONTEXT} 以上の整数で書くこと。")
    if not _is_number(llm["temperature"]) or not 0 <= llm["temperature"] <= 2:
        raise InvalidSettings("temperature は 0 から 2 の数で書くこと。")
    if not _is_number(llm["top_p"]) or not 0 < llm["top_p"] <= 1:
        raise InvalidSettings("top_p は 0 より大きく 1 以下の数で書くこと。")
    if not _is_number(llm["top_k"], whole=True) or llm["top_k"] < 0:
        raise InvalidSettings("top_k は 0 以上の整数で書くこと。")
    if not _is_number(llm["presence_penalty"]) or not -2 <= llm["presence_penalty"] <= 2:
        raise InvalidSettings("presence_penalty は -2 から 2 の数で書くこと。")
    if not isinstance(llm["reasoning"], bool):
        raise InvalidSettings("reasoning は true か false で書くこと。")


def _is_number(value: object, whole: bool = False) -> bool:
    """数か。真偽値は数として扱わない。whole が真なら整数だけ。"""
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (not whole and isinstance(value, float))
