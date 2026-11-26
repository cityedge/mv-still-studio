"""Serialize GPU handoffs, including across different ComfyUI processes."""
import json
import time
import uuid

import comfy
import project_store


def status(c):
    manager=project_store.MANAGER
    if manager and project_store.current() is not manager.app:
        with project_store.bind(manager.app),manager.app.connection() as shared:
            return status(shared)
    row = c.execute("SELECT value FROM gpu_state WHERE id=1").fetchone()
    return json.loads(row[0])


def update(c, **changes):
    manager=project_store.MANAGER
    if manager and project_store.current() is not manager.app:
        with project_store.bind(manager.app),manager.app.connection(True) as shared:
            shared.execute("BEGIN IMMEDIATE")
            update(shared,**changes);shared.commit()
        return
    value = {**status(c), **changes}
    c.execute("UPDATE gpu_state SET value=? WHERE id=1",(json.dumps(value),))


class Busy(Exception):
    pass


def free_bytes(server):
    try:
        stats = comfy.api(server, "/system_stats")
        values = [int(d["vram_free"]) for d in stats["devices"] if d.get("type") in ("cuda","xpu")]
        return sum(values) if values else None
    except (KeyError, TypeError, ValueError, RuntimeError):
        return None


def free(server):
    queue = comfy.api(server, "/queue")
    if not all(key in queue for key in ("queue_running","queue_pending")):
        raise ValueError("Invalid ComfyUI queue response: "+server)
    if any(queue.get(key) for key in ("queue_running", "queue_pending")):
        raise Busy("接続先のキューが空くまで待機 / Waiting for idle ComfyUI: " + server)
    before = free_bytes(server)
    # /free replies with an empty HTTP 200. The server processes flags between queue jobs.
    comfy.request(server,"/free",comfy.json_bytes({"unload_models":True,"free_memory":True}),"application/json",15)
    # The first CPU-only job wakes an idle worker; starting the second proves a
    # queue boundary has passed after the request, even when switching servers.
    for _ in range(2):
        token = uuid.uuid4().hex
        graph = {"1":{"class_type":"PrimitiveString","inputs":{"value":token}},
                 "2":{"class_type":"PreviewAny","inputs":{"source":["1",0]}}}
        ticket = comfy.api(server,"/prompt",{"prompt":graph,"client_id":token})["prompt_id"]
        until = time.monotonic()+120
        while time.monotonic() < until:
            item = comfy.history(server,ticket)
            if item is not None:
                if item.get("status",{}).get("status_str")=="error":
                    raise RuntimeError("解放の完了を確認できません / Memory barrier failed: "+ticket)
                break
            time.sleep(.25)
        else:
            raise RuntimeError("解放の確認がタイムアウト / Memory barrier timed out: "+server)
    after = free_bytes(server)
    return (f"  ·  {before/2**30:.1f} → {after/2**30:.1f} GiB free" if before is not None and after is not None else "")


def handoff(db, family=None, server=None, model_key=None):
    started = time.monotonic()
    with db() as c:
        old = status(c)
    report = {"before": old, "releases": []}
    pending = old.get("pending",[])
    targets = list(pending)
    model_changed = family == "video" and old.get("family") == "video" and model_key != old.get("model_key")
    if family and old.get("server") and ((family,server)!=(old.get("family"),old["server"]) or model_changed):
        targets.append(old["server"])
    for url in dict.fromkeys(targets):
        with db() as c:
            update(c,releasing=url,message="解放中 / Releasing · "+url)
        measured = free(url)
        report["releases"].append({"server": url, "result": measured, "elapsed_ms": round((time.monotonic()-started)*1000)})
        with db() as c:
            value = status(c)
            remaining = [v for v in value.get("pending",[]) if v!=url]
            reset = {"family":None,"server":None,"model_key":None} if value.get("server")==url else {}
            update(c, pending=remaining, releasing=None, message="解放済み / Released · "+url+(measured or ""), **reset)
    if family:
        with db() as c:
            update(c, family=family, server=server, model_key=model_key, blocked=False)
    report["elapsed_ms"] = round((time.monotonic()-started)*1000)
    return report


def manual(c, urls):
    old = status(c)
    if not urls:
        raise ValueError("接続先を選んでください / Select endpoint")
    update(c, pending=list(dict.fromkeys(old.get("pending",[])+urls)), blocked=False,
           message="ジョブの合間に解放 / Release queued")
