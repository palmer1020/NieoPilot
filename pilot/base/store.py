"""读写状态文件（json）。"""
import json
import os


def read_json(path: str) -> dict:
    """读状态文件；没有就是空的。文件坏了先改名留底，再当作空的。"""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError:
        os.replace(path, path + ".bad")
        return {}


def write_json(path: str, data: dict) -> None:
    """先写临时文件再替换，中途被停掉也不会留下半个文件。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
