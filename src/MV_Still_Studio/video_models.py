"""The two LTX model bundles, project defaults and independent scene overrides."""
import copy

import ltx


# The cut sheet describes framing. Pixel sizes are editable project defaults.
CANVAS_PRESETS = {
    "landscape": ((1024, 576), (896, 512)),
    "square": ((768, 768), (704, 704)),
    "portrait": ((576, 1024), (512, 896)),
}


def version(value):
    if value not in ltx.VERSIONS:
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
    if not isinstance(models, dict) or set(models) - set(ltx.VERSIONS):
        raise ValueError("Invalid LTX model settings")
    models = {v: copy.deepcopy(models.get(v, {"options": ltx.model_options({"ltx_version":v})})) for v in ltx.VERSIONS}
    active = config_version(cfg)
    models[active] = {"options": ltx.model_options(cfg.get("options", {}))}
    if cfg.get("workflow_settings"):
        models[active]["workflow_settings"] = cfg["workflow_settings"]
    for v, settings in models.items():
        if config_version(settings) != v:
            raise ValueError("LTX model settings belong to another version")
        settings["options"] = ltx.model_options(settings["options"])
    default = version(cfg.get("default_model", active))
    cfg.update(default_model=default, models=models, options=copy.deepcopy(models[default]["options"]))
    cfg.pop("workflow_settings", None)
    if models[default].get("workflow_settings"):
        cfg["workflow_settings"] = copy.deepcopy(models[default]["workflow_settings"])
    return cfg


def new_config():
    still, (width, height) = CANVAS_PRESETS["landscape"]
    return normalize({**ltx.DEFAULTS, "width": width, "height": height, "still_size": list(still),
                      "options":copy.deepcopy(ltx.MODEL_DEFAULTS_25)})


def effective(cfg, selected=None):
    cfg = normalize(cfg)
    selected = version(selected or cfg["default_model"])
    bundle = cfg["models"][selected]
    return {**{k:v for k,v in cfg.items() if k not in ("default_model", "models", "options", "workflow_settings")},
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
    if "video_model" not in {r[1] for r in c.execute("PRAGMA table_info(cuts)")}:
        c.execute("ALTER TABLE cuts ADD COLUMN video_model TEXT NOT NULL DEFAULT ''")


def override(row):
    value = row["video_model"] if "video_model" in row.keys() else ""
    return version(value) if value else ""


def save_scene(c, pid, cid, selected, original):
    if selected != "": version(selected)
    row = c.execute("SELECT * FROM cuts WHERE pid=? AND id=? AND archived=0", (pid,cid)).fetchone()
    if not row: raise ValueError("Unknown active scene")
    if override(row) != original:
        raise ValueError("モデル指定が更新済みです。開き直してください / Model selection changed; reopen the dialog")
    ensure_schema(c)
    c.execute("UPDATE cuts SET video_model=? WHERE pid=? AND id=?", (selected,pid,cid))


def handoff(c, pid, cfg):
    cfg = normalize(cfg)
    return {"default_model":cfg["default_model"], "scenes":{
        row["id"]:{"override":override(row), "model":override(row) or cfg["default_model"]}
        for row in c.execute("SELECT * FROM cuts WHERE pid=? AND archived=0", (pid,))}}
