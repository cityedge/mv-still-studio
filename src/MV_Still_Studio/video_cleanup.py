"""Candidate cleanup. Keep provenance; delete only owned output files."""
import hashlib
import json
from pathlib import Path
import re

import external_media
import project_store

PICKS = {"rough": "rough_pick", "draft": "draft_pick", "final": "final_pick"}
ALL_PICKS = {**PICKS, "image": "chosen", "upscale": "upscale_pick"}
TABLES = {**dict.fromkeys(PICKS, "clips"), "image": "takes", "upscale": "post_jobs"}
CANCELLED_MODES = {"cancelled-video": set(PICKS) | {"upscale"}, "cancelled-stills": {"image"}}
DISCARDED_STATUSES = ("cancelled", "failed")
KINDS = ("unadopted", "finished-bases", "unadopted-stills", "single", "cutin", *CANCELLED_MODES)


def owned_paths(root, job, mode):
    if not re.fullmatch(r"[0-9a-f]{32}", job):
        raise ValueError("候補IDを確認してください / Invalid candidate ID")
    portable = isinstance(root, (project_store.Paths, project_store.BoundPaths))
    folders = project_store.LAYOUT if portable else {}
    if mode == "image":
        return [(Path(folders.get(folder, folder))/(job+suffix)).as_posix() for folder,suffix in
                (("images", ".png"), ("images", ".part"), ("thumbs", ".png.jpg"))]
    if mode == "upscale":
        return [(Path(folders.get("upscaled", "upscaled"))/(job+suffix)).as_posix() for suffix in (".mp4", ".part")]
    if mode not in PICKS:
        raise ValueError("Unknown candidate type")
    paths = [Path(folders.get("videos", "videos"))/(job+suffix) for suffix in (".mp4", ".part")]
    paths += [Path(folders.get("videos","videos"))/"handles"/(job+"-"+side+suffix)
              for side in ("before","after") for suffix in (".mp4",".part")]
    paths += [Path(folders.get("jobs", "jobs"))/job/name for name in ("scene.wav", "conditioning.wav")]
    if mode == "draft":
        paths.append(Path(folders.get("latents", "latents"))/(job+".safetensors"))
        paths.extend(Path(folders.get("jobs","jobs"))/job/name for name in ("image-guide.png","end_image-guide.png"))
    return [p.as_posix() for p in paths]


def checked_path(root, relative):
    base = Path(root).resolve()
    path = base/relative
    resolved = path.resolve()
    if Path(relative).is_absolute() or ".." in Path(relative).parts or not resolved.is_relative_to(base) or resolved != path:
        raise ValueError("削除先が作品内の生成ファイルと一致しません / Unsafe output path: " + relative)
    if path.exists() and not path.is_file():
        raise ValueError("削除先が通常ファイルではありません / Not a file: " + relative)
    return path


def busy(c, pid):
    # Serialize with queue/export insertion through studio.db's write transaction.
    return any(c.execute("SELECT 1 FROM "+table+" WHERE status IN ('queued','running') LIMIT 1").fetchone()
               for table in ("takes", "clips", "post_jobs", "exports"))


def receipt(row):
    try:
        obj = json.loads(row["detail"])
        return obj if obj.get("format") in ("mv-video-deletion-1", "mv-candidate-deletion-1") else None
    except (ValueError, TypeError, AttributeError):
        return None


def plan(c, pid, root, kind, target=None, *, include_unpicked=False):
    if kind not in KINDS:
        raise ValueError("Unknown video cleanup operation")
    if type(include_unpicked) is not bool or (include_unpicked and kind not in ("unadopted", "unadopted-stills")):
        raise ValueError("削除対象の指定が不正です / Invalid cleanup scope")
    cuts = {r["id"]: {"end_chosen":None, **dict(r)} for r in c.execute("SELECT * FROM cuts WHERE pid=?", (pid,))}
    clips = {r["job"]: dict(r) for r in c.execute("SELECT * FROM clips WHERE pid=? ORDER BY n", (pid,))}
    images = {r["job"]: {**dict(r), "mode":"image"} for r in c.execute("SELECT * FROM takes WHERE pid=? ORDER BY n", (pid,))}
    upscales = {r["job"]: {**dict(r), "mode":"upscale"} for r in c.execute("SELECT * FROM post_jobs WHERE pid=? AND kind='clip' ORDER BY n", (pid,))}
    candidates = {**clips, **images, **upscales}
    if kind == "single":
        groups = {"image": images, "video": clips, "upscale": upscales}
        if not isinstance(target, dict) or target.get("type") not in groups or target.get("job") not in groups[target["type"]]:
            raise ValueError("削除する候補が見つかりません / Candidate not found")
        single = groups[target["type"]][target["job"]]
        if single["status"] in ("queued", "running"):
            raise ValueError("予約・生成中の候補は削除できません / Cannot delete a queued or running candidate")
    protected = input_paths(c,pid,root)

    def completed(row):
        if row and row["status"] in ("done","imported"):
            snap=json.loads(row.get("snapshot") or row.get("snap") or "{}")
            if snap.get("external"):
                return external_media.material_path(root,snap["external"]["path"],"image" if row["mode"]=="image" else "video").is_file()
        return bool(row and row["status"] in ("done", "imported") and checked_path(root, owned_paths(root,row["job"],row["mode"])[0]).is_file())

    selected = set()
    children = {}
    if kind=="cutin":
        cut = cuts.get(target) if isinstance(target,str) else None
        if not cut or cut["archived"] or "cutin_ms" not in json.loads(cut["fields"]):
            raise ValueError("削除するカットインを確認 / Select an active cut-in")
        selected.update(job for job,row in candidates.items() if row["cut"]==target and row["status"]!="deleted")
    elif kind in ("unadopted", "unadopted-stills"):
        pool = images if kind == "unadopted-stills" else clips
        stages = {"image": "chosen"} if kind == "unadopted-stills" else PICKS
        eligible_stages = set()
        for cut in cuts.values():
            for mode, key in stages.items():
                picks = [cut[key],cut["end_chosen"]] if mode=="image" else [cut[key]]
                chosen = [pool[job] for job in picks if job in pool]
                if (include_unpicked and not any(picks)) or any(
                    take["cut"]==cut["id"] and take["mode"]==mode and completed(take) for take in chosen
                ):
                    eligible_stages.add((cut["id"], mode))
        for row in pool.values():
            mode, cut_id = row["mode"], row["cut"]
            cut = cuts.get(cut_id)
            if mode not in stages or (cut and (row["job"] == cut[stages[mode]] or
                    (mode=="image" and row["job"]==cut["end_chosen"]))):
                continue
            if row["status"] in DISCARDED_STATUSES or (
                (cut_id, mode) in eligible_stages and row["status"] in ("done", "imported")
            ):
                selected.add(row["job"])
    elif kind in CANCELLED_MODES:
        adopted = {cut[key] for cut in cuts.values() for key in (*ALL_PICKS.values(), "end_chosen")}
        selected.update(job for job, row in candidates.items()
                        if row["mode"] in CANCELLED_MODES[kind] and row["status"] in DISCARDED_STATUSES and job not in adopted)
    elif kind == "finished-bases":
        for row in clips.values():
            parent = clips.get(row["parent"])
            if row["mode"] == "final" and completed(row) and parent and parent["mode"] == "draft" and parent["status"] == "done" and parent["cut"] == row["cut"]:
                selected.add(parent["job"])
                children.setdefault(parent["job"], []).append(row["job"])
    elif single['status'] != 'deleted':
        selected.add(single['job'])

    # Continuing a rough/draft retains its original frame guides after re-adoption.
    dependencies = {}
    for row in clips.values():
        if kind=="cutin" and row["cut"]==target:
            continue  # Its dependent passes are deleted in the same transaction.
        if row['status'] in ('done','queued','running') and row['mode'] in ('rough','draft'):
            snap = json.loads(row['snap'])
            for image in images.values():
                if image['job'] in (snap.get('still'),snap.get('end_still')) or (image['image'] and image['image'] in (snap.get('image'),snap.get('end_image'))):
                    dependencies.setdefault(image['job'], []).append({'job':row['job'], 'cut':row['cut'], 'mode':row['mode']})

    import edit_store
    placed = edit_store.protected_jobs(c)
    import cut_edit
    placed.update(cut_edit.protected(c,pid))
    entries, protected_images = [], []
    # Bulk cleanup also retries failed file removal after an individual dialog was closed.
    eligible = {'unadopted': set(PICKS)|{'upscale'}, 'finished-bases': {'draft'}, 'unadopted-stills': {'image'}, **CANCELLED_MODES}
    for job, row in candidates.items():
        prior = receipt(row) if row["status"] == "deleted" else None
        retry_scope = (row["cut"]==target if kind=="cutin" else
                       job == target['job'] if kind == 'single' else row['mode'] in eligible[kind])
        retry = bool(prior and retry_scope and prior.get("pending") and
                     (kind not in CANCELLED_MODES or prior.get("previous_status") in DISCARDED_STATUSES))
        if job not in selected and not retry:
            continue
        if job in placed:
            protected_images.append(dict(job=job, cut=row["cut"], placement=placed[job], dependencies=[]))
            continue
        if row['mode'] == 'image' and row['image'] not in (None, '', job+'.png'):
            raise ValueError("画像の保存先を確認してください / Unexpected candidate image path")
        if row['mode'] == 'image' and dependencies.get(job):
            protected_images.append({'job':job, 'cut':row['cut'], 'dependencies':dependencies[job]})
            continue
        allowed = owned_paths(root, job, row["mode"])
        paths = prior["pending"] if retry else allowed
        if not isinstance(paths, list) or any(p not in allowed for p in paths):
            raise ValueError("削除記録のパスを確認してください / Invalid deletion record")
        files = []
        retained = []
        for relative in paths:
            path = checked_path(root, relative)
            if path in protected:
                retained.append(relative)
                continue
            st = path.stat() if path.is_file() else None
            files.append({"path": relative, "size": st.st_size if st else 0, "mtime_ns": st.st_mtime_ns if st else None})
        cut = cuts.get(row["cut"])
        entries.append({"job": job, "cut": row["cut"], "mode": row["mode"], "status": row["status"],
                        "adopted": bool(cut and (cut[ALL_PICKS[row["mode"]]] == job or (row["mode"]=="image" and cut["end_chosen"]==job))), "archived": bool(cut and cut["archived"]),
                        "files": files, "retained_inputs":retained, "retry": retry, "finished": children.get(job, [])})
    result = {"kind": kind, "include_unpicked": include_unpicked, "entries": entries, "blocked": kind not in CANCELLED_MODES and busy(c,pid), "protected":protected_images,
              "count": len(entries), "bytes": sum(f["size"] for e in entries for f in e["files"])}
    fingerprint = {"project": pid, "plan": result, "target":target}
    if kind=="cutin":
        result["usage"] = edit_store.scene_usage(c,target)
        fingerprint["cutin"] = cuts[target]
    if kind not in CANCELLED_MODES:
        fingerprint["picks"] = [[cut["id"],cut["end_chosen"],*[cut[k] for k in ALL_PICKS.values()]] for cut in cuts.values()]
    result["token"] = hashlib.sha256(json.dumps(fingerprint,sort_keys=True).encode()).hexdigest()
    return result


def input_paths(c,pid,root):
    protected = {external_media.material_path(root,asset["path"],kind)
                 for kind in ("image","video") for _,asset in external_media.entries(c,pid,kind)}
    protected.update(project_store.asset_path(root,r[0]).resolve()
                     for r in c.execute("SELECT source FROM post_jobs WHERE kind='file'"))
    return protected


def execute(s, pid, body):
    """Commit tombstones first. Interrupted/locked file removal is safely retryable."""
    with s.db() as c:
        s.project(c,pid)
        prepared = plan(c,pid,s.DATA,body.get("kind"),body.get('target'),include_unpicked=body.get("include_unpicked",False))
        if prepared["blocked"]:
            raise ValueError("生成・予約・書き出しの終了後に削除してください / Wait for queued renders and exports to finish")
        if not body.get("token") or prepared["token"] != body["token"]:
            raise ValueError("採用または動画が変更されました。対象を確認し直してください / Candidates changed; review cleanup again")
        if prepared["kind"]=="cutin":
            if prepared["usage"] or prepared["protected"]:
                raise ValueError("配置・履歴または他の素材で使用中です / Cut-in is still in use")
            # Keep the scene ID reserved for generation records. Never recycle it.
            c.execute("""UPDATE cuts SET archived=1,chosen=NULL,end_chosen=NULL,rough_pick=NULL,
                         draft_pick=NULL,final_pick=NULL,upscale_pick=NULL WHERE pid=? AND id=?""",
                      (pid,body["target"]))
        if prepared['kind'] == 'single' and prepared['protected']:
            if prepared["protected"][0].get("placement"):
                raise ValueError("MV編集中の素材です / This material is used in the MV edit")
            raise ValueError("動画の続行に必要な開始・終了画像です / This still is needed to continue an existing rough/pass-1 clip")
        for item in prepared["entries"]:
            table = TABLES[item['mode']]
            row = c.execute("SELECT * FROM "+table+" WHERE pid=? AND job=?",(pid,item["job"])).fetchone()
            if item["retry"]:
                record = receipt(row)
            else:
                record = {"format":"mv-video-deletion-1" if table=='clips' else "mv-candidate-deletion-1", "kind":prepared["kind"], "at":project_store.now(),
                          "previous_status":item["status"], "previous_detail":row['detail']}
            record.update(pending=[f["path"] for f in item["files"]], retained_inputs=item["retained_inputs"])
            c.execute("UPDATE "+table+" SET status='deleted',detail=? WHERE pid=? AND job=?",(json.dumps(record,ensure_ascii=False),pid,item["job"]))
            key = ALL_PICKS[item['mode']]
            c.execute("UPDATE cuts SET "+key+"=NULL WHERE pid=? AND "+key+"=?",(pid,item["job"]))
            if item["mode"]=="image":
                c.execute("UPDATE cuts SET end_chosen=NULL WHERE pid=? AND end_chosen=?",(pid,item["job"]))
    result = {"count":len(prepared["entries"]), "deleted_files":0, "freed_bytes":0, "pending":[]}
    with s.db() as c:
        # A newly queued file-upscale/export may have started between transactions.
        deferred = prepared["kind"] not in CANCELLED_MODES and busy(c,pid)
        preserved = input_paths(c,pid,s.DATA)
        for item in prepared["entries"]:
            table = TABLES[item['mode']]
            row = c.execute("SELECT * FROM "+table+" WHERE pid=? AND job=? AND status='deleted'",(pid,item["job"])).fetchone()
            record = receipt(row)
            pending, errors = [], []
            allowed = owned_paths(s.DATA,item["job"],item["mode"])
            for relative in record["pending"]:
                try:
                    if relative not in allowed:
                        raise ValueError("Invalid output path")
                    if deferred:
                        raise OSError("新しい処理の完了後に再試行 / Retry after the new job finishes")
                    path = checked_path(s.DATA,relative)
                    if path in preserved:
                        record.setdefault("retained_inputs",[]).append(relative)
                        continue
                    if path.is_file():
                        size = path.stat().st_size
                        path.unlink()
                        result["deleted_files"] += 1; result["freed_bytes"] += size
                except (OSError, ValueError) as e:
                    pending.append(relative); errors.append({"path":relative,"error":str(e)})
            record.update(pending=pending, errors=errors)
            c.execute("UPDATE "+table+" SET detail=? WHERE pid=? AND job=?",(json.dumps(record,ensure_ascii=False),pid,item["job"]))
            result["pending"].extend(errors)
    return result
