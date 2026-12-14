"""設定画面で扱う項目の読み書き。config.toml のうち、プロジェクト（許可）と推論サーバの部分を受け持つ。"""

import secrets
import shutil
import tomllib
from dataclasses import asdict
from pathlib import Path

import tomli_w

from poterie import egress
from poterie.config import DEFAULT_PROJECT_ID, DEFAULT_PROJECT_NAME, PROJECT_ID, LLMSettings
from poterie.files import write_atomically

PROJECT_LISTS = ("folders", "allowed_hosts")
PROJECT_FLAGS = ("secret", "open_web")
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
    return {"projects": _projects(values), "llm": llm}


def write(path: Path, values: dict) -> None:
    """検証してから書く。画面で扱わない項目は、元の値を残す。誤りがあれば何も書かない。

    path のあるフォルダ（データ置き場）を含むフォルダは、触れてよいフォルダにできない。
    プロジェクトは、新しく足す（id が空）ことだけできる。消すのは remove_project。"""
    _validate(values, data_dir=path.parent)
    before = _projects(_load(path))
    _refuse_changed_projects(before, values["projects"])
    _refuse_changed_secret(before, values["projects"])
    merged = _load(path)
    # 以前の書き方（全体で 1 組の許可）は、プロジェクトに移したので消す。二重に持たない。
    # 手で [[projects]] を足したファイルでは、ここにしかない許可が残っていることがあるので、消す前に写しを残す。
    if any(key in merged for key in PROJECT_LISTS):
        shutil.copyfile(path, path.with_name(path.name + ".before-projects"))
    for key in PROJECT_LISTS:
        merged.pop(key, None)
    merged["projects"] = [
        {
            "id": project["id"] or _new_id(),
            "name": project["name"].strip(),
            "folders": _unique(project["folders"]),
            "allowed_hosts": _unique(project["allowed_hosts"]),
            "secret": project["secret"],
            "open_web": project["open_web"],
        }
        for project in values["projects"]
    ]
    llm = merged.get("llm", {}) | {key: values["llm"][key] for key in LLM_KEYS}
    if not llm["model"]:
        del llm["model"]  # 空文字は「未設定」
    merged["llm"] = llm

    _save(path, merged)


def remove_project(path: Path, project_id: str) -> None:
    """プロジェクトを 1 つ外して書く。最後の 1 つは外せない。

    ほかのプロジェクトは検証しない。ほかのフォルダがなくなっていても、消せるようにする。
    """
    merged = _load(path)
    tables = merged.get("projects", [])
    kept = [table for table in tables if table.get("id") != project_id]
    if len(kept) == len(tables):
        raise InvalidSettings(f"そのプロジェクトは、設定にない：{project_id}")
    if not kept:
        raise InvalidSettings("最後の 1 つのプロジェクトは削除できない。")
    merged["projects"] = kept
    _save(path, merged)


def _save(path: Path, merged: dict) -> None:
    backup = path.with_name(path.name + ".bak")
    if path.exists() and not backup.exists():
        shutil.copyfile(path, backup)  # 書き直すとコメントが消えるので、手で書いた元を 1 度だけ残す
    write_atomically(path, tomli_w.dumps(merged))


def _projects(values: dict) -> list[dict]:
    """プロジェクトを、書かれたままの形で返す。[[projects]] がなければ、以前の書き方を「既定」として読む。"""
    tables = values.get("projects") or [
        {"id": DEFAULT_PROJECT_ID, "name": DEFAULT_PROJECT_NAME}
        | {key: values[key] for key in PROJECT_LISTS if key in values}
    ]
    return [
        {"id": table.get("id", ""), "name": table.get("name", "")}
        | {key: list(table.get(key, [])) for key in PROJECT_LISTS}
        | {key: table.get(key) is True for key in PROJECT_FLAGS}
        for table in tables
    ]


def _refuse_changed_projects(before: list[dict], after: list[dict]) -> None:
    """今あるプロジェクトが、過不足なく並んでいること。

    古い画面からの適用で、プロジェクトがチャットを残したまま消えたり、消したものが戻ったりしないようにする。
    """
    if {project["id"] for project in before} != {project["id"] for project in after if project["id"]}:
        raise InvalidSettings(
            "プロジェクトの増減は、ここではできない。設定を開き直してから、やり直すこと。"
        )


def _refuse_changed_secret(before: list[dict], after: list[dict]) -> None:
    """シークレットかどうかは、作るときにだけ決められる。

    あとから入れると、保存済みのチャットが残ったまま「シークレット」と表示されてしまう。
    """
    was_secret = {project["id"]: project["secret"] for project in before}
    for project in after:
        if project["id"] in was_secret and project["secret"] != was_secret[project["id"]]:
            raise InvalidSettings(
                f"シークレットかどうかは、あとから変えられない：{project['name']}"
            )


def _new_id() -> str:
    """新しいプロジェクトの id。コンテナとファイルの名前に使える文字だけにする。"""
    return f"p{secrets.token_hex(4)}"


def _load(path: Path) -> dict:
    return tomllib.loads(path.read_text()) if path.exists() else {}


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _validate(values: dict, data_dir: Path) -> None:
    projects = values.get("projects")
    if not isinstance(projects, list) or not all(isinstance(item, dict) for item in projects):
        raise InvalidSettings("projects はプロジェクトの並びで書くこと。")
    if not projects:
        raise InvalidSettings("プロジェクトは 1 つ以上要る。")
    for project in projects:
        _validate_project(project, data_dir)
    ids = [project["id"] for project in projects if project["id"]]
    if len(set(ids)) != len(ids):
        raise InvalidSettings(f"プロジェクトの id が重なっている：{'、'.join(ids)}")
    llm = values.get("llm")
    if not isinstance(llm, dict) or any(key not in llm for key in LLM_KEYS):
        raise InvalidSettings("llm の項目が足りない。")
    _validate_llm(llm)


def _validate_project(project: dict, data_dir: Path) -> None:
    """id が空なら、新しいプロジェクト。書くときに id を振る。"""
    project_id, name = project.get("id"), project.get("name")
    if not isinstance(project_id, str) or (project_id and not PROJECT_ID.fullmatch(project_id)):
        raise InvalidSettings(f"プロジェクトの id が誤っている：{project_id!r}")
    if not isinstance(name, str) or not name.strip():
        raise InvalidSettings("プロジェクトの名前が空。")
    for key in PROJECT_LISTS:
        items = project.get(key)
        if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
            raise InvalidSettings(f"{key} は文字列の並びで書くこと。")
    for key in PROJECT_FLAGS:
        if not isinstance(project.get(key), bool):
            raise InvalidSettings(f"{key} は true か false で書くこと。")
    for folder in project["folders"]:
        _validate_folder(folder, data_dir)
    for host in project["allowed_hosts"]:
        try:
            egress.validate_host(host)
        except egress.InvalidHost as error:
            raise InvalidSettings(str(error)) from None


def _validate_folder(folder: str, data_dir: Path) -> None:
    path = Path(folder).expanduser()
    if not path.is_absolute() or ":" in folder:
        raise InvalidSettings(f"フォルダは「:」を含まない絶対パスで書くこと：{folder}")
    if not path.is_dir():
        raise InvalidSettings(f"フォルダがない：{folder}")
    home, chosen = data_dir.resolve(), path.resolve()
    if home.is_relative_to(chosen) or chosen.is_relative_to(home):
        # ここを触れると、モデルが config.toml を書き換えて、許可を自分で広げられる。
        # 中のフォルダでも、ほかのプロジェクトの覚え書きが読める。
        raise InvalidSettings(
            f"poterie のデータ置き場（{data_dir}）と重なるフォルダは選べない：{folder}"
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
