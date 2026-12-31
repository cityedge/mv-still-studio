"""The two LTX model bundles, project defaults and independent scene overrides."""
import copy
import json

import ltx_config
import prompt_enhancer


# The cut sheet describes framing. Pixel sizes are editable project defaults.
CANVAS_PRESETS = {
    "landscape": ((1024, 576), (896, 512)),
    "square": ((768, 768), (640, 640)),
    "portrait": ((576, 1024), (512, 896)),
}


class LtxUnavailable(ValueError):
    pass


def require_ltx():
    """Resolve the execution engine only for an operation which needs its workflow."""
    try:
        import ltx
    except (ModuleNotFoundError, FileNotFoundError) as error:
        raise LtxUnavailable("LTX動画生成エンジンを読み込めません。Studioの配布ファイルを確認してください。"
                         " / LTX generation is unavailable. Check the Studio installation.") from error
    return ltx


def version(value):
    if value not in ltx_config.VERSIONS:
        raise ValueError("動画モデルはLTX 2.3／2.5を選択してください / Select LTX 2.3 or 2.5")
    return value


def config_version(cfg):
    return version(str(cfg.get("options", {}).get("ltx_version", "2.3")))


def normalize(cfg):
    """Also read earlier Next configs. Historical snapshots still mean exactly one model.

    The active options remain the editable projection used by existing callers.
    Inactive bundles live in models and must not be lost when saving common settings.
    """
    cfg = copy.deepcopy(cfg)
    models = cfg.get("models", {})
    if not isinstance(models, dict) or set(models) - set(ltx_config.VERSIONS):
        raise ValueError("Invalid LTX model settings")
    models = {v: copy.deepcopy(models.get(v, {"options": ltx_config.model_options({"ltx_version":v})})) for v in ltx_config.VERSIONS}
    active = config_version(cfg)
    models[active] = {"options": ltx_config.model_options(cfg.get("options", {}))}
    if cfg.get("workflow_settings"):
        models[active]["workflow_settings"] = cfg["workflow_settings"]
    for v, settings in models.items():
        if config_version(settings) != v:
            raise ValueError("LTX model settings belong to another version")
        settings["options"] = ltx_config.model_options(settings["options"])
    default = version(cfg.get("default_model", active))
    finish = cfg.get("default_finish", "final")
    if finish not in ("final", "direct"):
        raise ValueError("完成方式を選択してください / Select a valid final generation method")
    cfg.update(default_model=default, default_finish=finish, models=models, options=copy.deepcopy(models[default]["options"]))
    cfg.pop("workflow_settings", None)
    if models[default].get("workflow_settings"):
        cfg["workflow_settings"] = copy.deepcopy(models[default]["workflow_settings"])
    return cfg


# Only these values can cross the project boundary. Never copy resolution,
# workflow/model files, media, or scene overrides into another project.
DEFAULT_KEYS = ("default_model", "default_finish", "fps", "pre_frames", "tail_loss_frames", "ltx_enhancer")


def project_defaults(cfg):
    values = {k:cfg[k] for k in DEFAULT_KEYS if k in cfg}
    values.setdefault("ltx_enhancer", {"preset":"off"})
    return values


def planning_settings(archive, prefix, rows):
    """Read only the portable planning fields, never an engine config or app state."""
    name = "studio_settings.json"
    matches = [p for p in archive.namelist() if p.rsplit("/", 1)[-1].casefold() == name]
    if not matches:
        return None, None
    if matches != [prefix + name]:
        raise ValueError(f"{name} は cuts.csv と同じ階層に1つだけ置いてください / Misplaced or duplicate {name}")

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("重複した項目 / Duplicate key")
        return result

    try:
        doc = json.loads(archive.read(matches[0]).decode("utf-8-sig"), object_pairs_hook=unique)
        if (not isinstance(doc, dict) or set(doc) - {"version","video_generation","image_generation"}
                or not {"video_generation","image_generation"}.intersection(doc)
                or type(doc.get("version")) is not int or doc["version"] != 1):
            raise ValueError("version 1 と生成設定が必要です / Expected version 1 and generation settings")
        import still_settings
        image = still_settings.validate(doc["image_generation"]) if "image_generation" in doc else None
        if "video_generation" not in doc:
            return None, image
        fields = doc["video_generation"]
        if not isinstance(fields, dict) or set(fields).difference(DEFAULT_KEYS, {"scenes"}):
            raise ValueError("動画設定に未対応の項目があります / Invalid video_generation fields")
        if "default_model" in fields:
            version(fields["default_model"])
        if fields.get("default_finish", "final") not in ("final", "direct"):
            raise ValueError("default_finish: final / direct")
        for key in ("fps", "pre_frames", "tail_loss_frames"):
            if key in fields:
                if type(fields[key]) is not int:
                    raise ValueError(f"{key}: 整数が必要です / Expected an integer")
                ltx_config.settings({key:fields[key]})
        if "ltx_enhancer" in fields:
            value = fields["ltx_enhancer"]
            if (not isinstance(value, dict) or set(value) - {"preset", "instruction"}
                    or (value.get("preset") == "off" and "instruction" in value)):
                raise ValueError("ltx_enhancer: 設定が不正です / Invalid setting")
            fields["ltx_enhancer"] = prompt_enhancer.selection(prompt_enhancer.LTX, value)
        scenes = fields.get("scenes", {})
        if not isinstance(scenes, dict):
            raise ValueError("scenes: カット別設定が不正です / Expected an object")
        ids = {row["cut_id"] for row in rows}
        for cid, scene in scenes.items():
            if cid not in ids or not isinstance(scene, dict) or set(scene) != {"override"}:
                raise ValueError(f"scenes: カットIDまたは指定が不正です / Invalid scene override: {cid}")
            version(scene["override"])
        return fields, image
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{name}: {exc}") from exc


def new_config(defaults=None):
    still, (width, height) = CANVAS_PRESETS["landscape"]
    cfg = normalize({**ltx_config.DEFAULTS, "width": width, "height": height, "canvas_size": [width, height], "still_size": list(still),
                     "options":copy.deepcopy(ltx_config.MODEL_DEFAULTS_25)})
    if not isinstance(defaults, dict):
        return cfg
    for key in DEFAULT_KEYS:
        if key not in defaults:
            continue
        value = defaults[key]
        try:
            if key == "default_model":
                cfg = select_default(cfg, value)
            elif key == "default_finish":
                if value in ("final","direct"):
                    cfg[key] = value
            elif key == "ltx_enhancer":
                cfg[key] = prompt_enhancer.selection(prompt_enhancer.LTX, value)
            elif type(value) is int:
                cfg[key] = ltx_config.settings({key:value})[key]
        except ValueError:
            # A retired preset or bad preference must not block new projects.
            continue
    return cfg


def effective(cfg, selected=None):
    cfg = normalize(cfg)
    selected = version(selected or cfg["default_model"])
    bundle = cfg["models"][selected]
    return {**{k:v for k,v in cfg.items() if k not in ("default_model", "default_finish", "models", "options", "workflow_settings")},
            **copy.deepcopy(bundle)}


def select_default(cfg, selected):
    cfg = normalize(cfg)
    selected = version(selected)
    cfg.update(default_model=selected, options=copy.deepcopy(cfg["models"][selected]["options"]))
    cfg.pop("workflow_settings", None)
    if cfg["models"][selected].get("workflow_settings"):
        cfg["workflow_settings"] = copy.deepcopy(cfg["models"][selected]["workflow_settings"])
    return cfg


def update_bundle(cfg, selected, updated):
    cfg = normalize(cfg)
    selected = version(selected)
    if config_version(updated) != selected:
        raise ValueError("LTX configuration version differs")
    bundle = {k:copy.deepcopy(updated[k]) for k in ("options", "workflow_settings") if k in updated}
    cfg["models"][selected] = bundle
    if cfg["default_model"] == selected:
        cfg.update(options=bundle["options"])
        cfg.pop("workflow_settings", None)
        if bundle.get("workflow_settings"): cfg["workflow_settings"] = bundle["workflow_settings"]
    return normalize(cfg)


def ensure_schema(c):
    columns = {r[1] for r in c.execute("PRAGMA table_info(cuts)")}
    if "video_model" not in columns:
        c.execute("ALTER TABLE cuts ADD COLUMN video_model TEXT NOT NULL DEFAULT ''")
    if "video_scale" not in columns:
        c.execute("ALTER TABLE cuts ADD COLUMN video_scale REAL NOT NULL DEFAULT 1")


def override(row):
    value = row["video_model"] if "video_model" in row.keys() else ""
    return version(value) if value else ""


def saved_scale(row):
    return row["video_scale"] if "video_scale" in row.keys() else 1


def scene_config(cfg, row, model=None):
    config = effective(cfg, model or override(row))
    default = config.pop("ltx_enhancer", None)
    selection = prompt_enhancer.scene_value(row, "ltx_enhancer") or default
    enhancement = prompt_enhancer.plan(prompt_enhancer.LTX, selection)
    if enhancement:
        config["enhancer"] = enhancement
    scale = saved_scale(row)
    config["render_scale"] = scale if scale in ltx_config.render_scales(config) else 1
    if config["render_scale"] == "max":
        config["render_pass1_size"] = list(ltx_config.pass1_dimensions(config))
    return config


def save_scene(c, pid, cid, selected, original, *, scale=None, original_scale=None, cfg=None):
    if selected != "": version(selected)
    row = c.execute("SELECT * FROM cuts WHERE pid=? AND id=? AND archived=0", (pid,cid)).fetchone()
    if not row: raise ValueError("Unknown active scene")
    if override(row) != original or (scale is not None and saved_scale(row) != original_scale):
        raise ValueError("モデルまたは生成倍率が更新済みです。開き直してください / Scene selection changed. Reopen the dialog.")
    if scale is not None and (isinstance(scale, bool) or scale not in ltx_config.render_scales(cfg)):
        raise ValueError("この作品サイズで選べる生成倍率を指定してください / Invalid scale for this project resolution")
    ensure_schema(c)
    c.execute("UPDATE cuts SET video_model=?,video_scale=? WHERE pid=? AND id=?",
              (selected, saved_scale(row) if scale is None else scale, pid, cid))


def handoff(c, pid, cfg):
    cfg = normalize(cfg)
    return {"default_model":cfg["default_model"], "scenes":{
        row["id"]:{"override":override(row), "model":override(row) or cfg["default_model"]}
        for row in c.execute("""SELECT * FROM cuts WHERE pid=? AND archived=0 AND
                            (json_extract(fields,'$.cutin_ms') IS NULL OR json_extract(fields,'$.cutin_plan') IS NOT NULL)""", (pid,))}}
