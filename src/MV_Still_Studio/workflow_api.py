"""Settings form export, inspection and atomic application."""
import copy
import json

import comfy
import ltx_config
import motion
import workflow_settings as forms
import project_store
import video_models


def current(s, c, target, pid):
    forms.catalog(target)
    if target in forms.VIDEOS:
        s.project(c, pid)
        return video_models.effective(motion.project(c, pid)[0],forms.VIDEOS[target])
    return s.render_config(c, target)


def validate_live(contract, values, info):
    missing = sorted({obj["class_type"] for obj in contract["graph"].values()} - set(info))
    if missing:
        forms.fail("Missing nodes / 不足ノード: " + ", ".join(missing))
    for key, (node, field) in contract["fields"].items():
        kind = contract["graph"][node]["class_type"]
        if kind not in info:
            forms.fail("Missing node / 不足ノード: " + kind)
        spec = forms.input_specs(info[kind]).get(field)
        if spec is None and kind == "VHS_VideoCombine" and field == "crf":
            spec = ["INT", {"min": 0, "max": 51}]
        if spec is None:
            forms.fail("Node inputs changed / ノード定義が変わっています: " + kind + "." + field)
        typ, options = forms.choice_spec(spec)
        forms.parameter_value(values[key], {"type": typ, **options}, kind + "." + field)
        if typ == "COMBO" and values[key] not in options.get("options", []):
            forms.fail("Unavailable selection / この接続先にない選択肢: " + kind + "." + field + " = " + str(values[key]))


def post(s, path, body):
    target, pid = body.get("target"), body.get("pid", "")
    with s.db() as c:
        config = current(s, c, target, pid)
    revision = forms.digest(config)
    operation = path.rsplit("/", 1)[-1]
    if operation == "catalog":
        saved = config.get("workflow_settings", {})
        options = ltx_config.model_options(config["options"]) if target in forms.VIDEOS else {}
        return {"variants": forms.catalog(target), "revision": revision,
                "variant": saved.get("variant", "gguf" if options.get("use_gguf_model") else "standard"),
                "lora_count": options.get("lora_count", 0) if options.get("use_custom_loras") else 0,
                "summary": saved.get("values", options if target in forms.VIDEOS else {k: v for k, v in config.items() if k != "url"}),
                "imported": bool(saved)}
    server = project_store.requested_endpoint(body.get("url", config["url"]))
    if operation == "export":
        variant = body.get("variant", "gguf" if target in forms.VIDEOS and config['options'].get('use_gguf_model') else "standard")
        trial = body.get("trial", "i2v" if target in forms.VIDEOS else "t2i")
        count = body.get("lora_count", 0)
        info = comfy.api(server, "/object_info")
        export_id, workflow, contract = forms.issue(target, config, variant, trial, count, info, body.get("language", "ja"))
        with s.db() as c:
            c.execute("INSERT INTO setting_forms VALUES(?,?)", (export_id, s.dump(contract)))
        filename=f"MV_Settings_{target}_{variant}_{trial}.json"
        saved=project_store.preserve_input(filename,json.dumps(workflow,ensure_ascii=False,indent=2).encode("utf-8"),"handoff/outgoing")
        return {"workflow": workflow, "filename":filename,"path":saved}
    if operation not in ("inspect", "apply"):
        forms.fail("Unknown command")
    workflow = body.get("workflow")
    if not isinstance(workflow, dict):
        forms.fail("通常保存のJSONを選んでください / Choose a saved workflow JSON")
    meta = workflow.get("extra", {}).get("mv_studio_settings", {})
    with s.db() as c:
        record = c.execute("SELECT contract FROM setting_forms WHERE id=?", (meta.get("id", ""),)).fetchone()
    if not record:
        forms.fail("このStudioから書き出した設定用JSONを選んでください。データフォルダーを移した場合は設定を再出力してください。 / "
                   "Unknown export. Use a form exported by this Studio data folder.")
    contract = json.loads(record[0])
    if contract["target"] != target:
        forms.fail("別モデルのファイルです / This file belongs to a different model")
    values = forms.read_form(workflow, contract)
    # Inspection is local and can be done offline. Applying additionally checks the actual server.
    updated = forms.imported_config(config, contract, values)
    updated["url"] = server
    if operation == "inspect":
        return {"summary": values, "revision": revision, "variant": contract["variant"]}
    if body.get("revision") != revision:
        forms.fail("設定が更新済みです。もう一度ファイルを読み込んでください / Settings changed; inspect the file again")
    validate_live(contract, values, comfy.api(server, "/object_info"))
    with s.db() as c:
        if forms.digest(current(s, c, target, pid)) != revision:
            forms.fail("設定が更新済みです / Settings changed while validating")
        if target in forms.VIDEOS:
            cfg, audio, name = motion.project(c, pid)
            cfg=video_models.update_bundle(cfg,forms.VIDEOS[target],updated)
            cfg['url']=server
            motion.store_project(c, pid, cfg, audio, name)
        else:
            if project_store.MANAGER:
                updated.pop("url")
            c.execute("UPDATE settings SET config=? WHERE id=?", (s.dump(updated), s.CONFIG_IDS[target]))
        if "url" in body:
            project_store.set_endpoint("video" if target in forms.VIDEOS else target, body["url"], verified_url=server)
        project_store.preserve_input(body.get("filename","settings.json"),json.dumps(workflow,ensure_ascii=False,indent=2).encode("utf-8"),"handoff/incoming")
    return {"ok": True, "summary": values}
