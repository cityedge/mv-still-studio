"""Studio-wide video looks. Projects receive only a copy of the chosen recipe."""
import json
import threading
import uuid

import project_store
import scene_color


_lock = threading.Lock()


def _name(value):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 80
            or not value.strip().replace("　", " ").isprintable()):
        raise ValueError("登録名を1～80文字で入力してください / Enter a preset name (1–80 characters)")
    return value.strip()


def _recipe(value):
    values = dict(scene_color.retro(value))
    if not values:
        raise ValueError("映像プリセットを設定してください / Choose a video preset")
    return values


def _read(path):
    if not path.exists():
        return {}
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(entries, dict):
            raise ValueError
        for key, item in entries.items():
            if (uuid.UUID(key).hex != key or not isinstance(item, dict)
                    or set(item) != {"name", "recipe"} or _name(item["name"]) != item["name"]):
                raise ValueError
            _recipe(item["recipe"])
        return entries
    except (ValueError, TypeError) as exc:
        raise ValueError("ユーザープリセットを読み込めません。video_presets.json を確認してください"
                         " / Cannot read user presets. Check video_presets.json") from exc


def library(root, body):
    path = root / "video_presets.json"
    action = body.get("action") if isinstance(body, dict) else None
    if action not in ("list", "add", "overwrite", "rename", "delete"):
        raise ValueError("操作を確認してください / Invalid preset action")
    with _lock:
        entries = _read(path)
        if action == "list":
            return {"presets": entries}
        if action == "add":
            key = uuid.uuid4().hex
            item = {"name": _name(body.get("name")), "recipe": _recipe(body.get("recipe"))}
        else:
            key = body.get("id")
            if not isinstance(key, str) or key not in entries or entries[key] != body.get("original"):
                raise ValueError("登録内容が変更されました。管理画面を開き直してください"
                                 " / Preset changed. Reopen the preset manager")
            item = entries[key]
            if action == "rename":
                item["name"] = _name(body.get("name"))
            elif action == "overwrite":
                item["recipe"] = _recipe(body.get("recipe"))
        if action == "delete":
            del entries[key]
        else:
            if any(k != key and v["name"].casefold() == item["name"].casefold() for k, v in entries.items()):
                raise ValueError("同じ登録名があります / This preset name is already in use")
            entries[key] = item
        project_store.atomic_json(path, entries)
        return {"presets": entries, "id": key}
