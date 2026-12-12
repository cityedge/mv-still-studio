"""Portable scene reference settings and immutable generation snapshots."""
import json
import re
from pathlib import PureWindowsPath

import ltx_config

OFF = {"enabled": False, "name": ""}


def ensure_schema(c):
    if "video_reference" not in {r[1] for r in c.execute("PRAGMA table_info(cuts)")}:
        c.execute("ALTER TABLE cuts ADD COLUMN video_reference TEXT NOT NULL DEFAULT '{}'")


def validate(data):
    if not isinstance(data, dict) or set(data) - {"enabled", "name", *ltx_config.GUIDE_STRENGTHS, *ltx_config.FACE_ID_DEFAULTS}:
        raise ValueError("人物参照の設定が不正です / Invalid character reference")
    value = {**OFF, **data}
    if type(value["enabled"]) is not bool or not isinstance(value["name"], str):
        raise ValueError("人物参照の設定が不正です / Invalid character reference")
    if value["enabled"] and not value["name"]:
        raise ValueError("参照画像を選択してください / Select a reference image")
    for key in ltx_config.GUIDE_STRENGTHS:
        if key in value and (type(value[key]) not in (float, int) or not 0 <= value[key] <= 1):
            raise ValueError("Guide強度は0〜1の数値を指定してください / Guide strength must be a number from 0 to 1")
    for key, minimum, maximum in (("face_id_lora_strength", 0, 2), ("face_id_guidance", 1, 10)):
        if key in value and (type(value[key]) not in (float, int) or not minimum <= value[key] <= maximum):
            raise ValueError(f"Best Face ID {key}: {minimum}〜{maximum} の数値を指定してください / Out of range")
    return value


def for_model(reference, cfg):
    """Share the selected image, but keep unrelated controls out of the generation record."""
    if not reference.get("enabled"):
        return dict(OFF)
    if str(cfg.get("options", {}).get("ltx_version")) == "2.3":
        return {**ltx_config.FACE_ID_DEFAULTS,
                **{k: v for k, v in reference.items() if k not in ltx_config.GUIDE_STRENGTHS}}
    return {k: v for k, v in reference.items() if k not in ltx_config.FACE_ID_DEFAULTS}


def effective(reference, cfg):
    reference = for_model(reference, cfg)
    if not reference["enabled"] or "face_id_guidance" in reference:
        return reference
    return {**reference, **ltx_config.guide_strengths(cfg.get("options", {}), reference)}


def for_stage(values, mode):
    """A rough clip or a pass-1 checkpoint has only used the first guide."""
    if mode in ("rough", "draft", "direct"):
        return {k: v for k, v in values.items() if k != "msr_guide2_strength"}
    return values


def clip_reference(snap, mode):
    reference = snap.get("video_reference", OFF)
    if not reference.get("enabled"):
        return dict(OFF)
    if "face_id_guidance" in reference:
        return reference
    # Older snapshots omitted inherited strengths when they defaulted to 1.0.
    options = snap["config"].get("options", {})
    strengths = {key: options.get(key, 1.0) for key in ltx_config.GUIDE_STRENGTHS}
    return for_stage({**strengths, **reference}, mode)


def finish_reference(original, scene, project_options):
    # Keep the checkpoint's identity and first guide; bind only the new pass.
    strength = ltx_config.guide_strengths(project_options, scene)["msr_guide2_strength"]
    return {**original, "msr_guide2_strength": strength}


def settings(row):
    return validate(json.loads(row["video_reference"]) if "video_reference" in row.keys() else {})


def validate_filename(name, cid, field="video_msr_reference"):
    if name == "":
        return
    path = PureWindowsPath(name) if isinstance(name, str) else None
    if (not path or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or path.is_reserved()
            or path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp")):
        raise ValueError(f"{cid}：{field} には参照画像のファイル名を指定してください / Expected a reference image filename")


def snapshot(c, pid, row):
    value = settings(row)
    if not value["enabled"]:
        return dict(OFF)
    ref = c.execute("SELECT blob FROM refs WHERE pid=? AND name=?", (pid, value["name"])).fetchone()
    return {**value, "blob": ref[0] if ref else ""}


def check(snapshot, cfg, root, cid=""):
    if not snapshot.get("enabled"):
        return
    blob = snapshot.get("blob", "")
    if not re.fullmatch(r"[a-f0-9]+\.[a-z0-9]+", blob) or not (root/"refs"/blob).is_file():
        name = snapshot.get("name", "")
        raise ValueError(f"{cid} {name}：人物参照画像が見つかりません。素材の参照画像に同名のファイルを登録してください / Character reference image is missing. Register the file with this name.")


def save(c, pid, cid, data, original):
    row = c.execute("SELECT * FROM cuts WHERE pid=? AND id=? AND archived=0", (pid, cid)).fetchone()
    if not row:
        raise ValueError("シーンがありません / Unknown scene")
    updated = validate(data)
    if settings(row) != validate(original):
        raise ValueError("人物参照が更新済みです。開き直してください / Character reference changed; reopen the dialog")
    if updated["enabled"] and not c.execute("SELECT 1 FROM refs WHERE pid=? AND name=?", (pid, updated["name"])).fetchone():
        raise ValueError("参照画像を登録してください / Upload the reference image")
    ensure_schema(c)
    c.execute("UPDATE cuts SET video_reference=? WHERE pid=? AND id=?", (json.dumps(updated, ensure_ascii=False), pid, cid))
