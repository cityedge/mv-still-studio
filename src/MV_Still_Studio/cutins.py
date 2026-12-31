"""Still inputs and non-destructive placement defaults for untimed scenes."""
import base64
import hashlib
import io
import json
import re

import external_media
import media


def planning_rows(s, archive, prefix, main, *, completed=False):
    """Only a separate sheet can create untimed footage. Never infer it from an ID."""
    sheets = [p for p in archive.namelist() if p.rsplit("/", 1)[-1].casefold() == "cutins.csv"]
    if not sheets:
        return []
    if sheets != [prefix + "cutins.csv"]:
        raise ValueError("cutins.csv は cuts.csv と同じ階層に1つだけ置いてください / Misplaced or duplicate cutins.csv")
    rows = s.parse_input(archive.read(sheets[0]).decode("utf-8-sig"), completed=completed)
    ids = {r["cut_id"].casefold() for r in main}
    for row in rows:
        cid = row["cut_id"]
        if not re.fullmatch(r"KI[0-9]{2,8}", cid) or not int(cid[2:]) or cid.casefold() in ids:
            raise ValueError(f"cutins.csv: カットインIDが不正または重複 / Invalid or duplicate ID: {cid}")
        ids.add(cid.casefold())
        ms = row.get("cutin_ms", "")
        if not re.fullmatch(r"[0-9]{1,5}", ms) or not 100 <= int(ms) <= 60000:
            raise ValueError(f"{cid}: cutin_ms は100〜60000の整数です / Expected 100–60000 ms")
        timed = ("order","start_ms","end_ms","lyric","lyric_start_ms","lyric_end_ms","lyric_cue_id",
                 "lyric_cues","section","start","end","audio","audio_id")
        if (any(k.startswith("cutin_") and k!="cutin_ms" for k in row)
                or any(row.get(k) for k in timed) or row.get("lip_sync","") not in ("","none")
                or row.get("audio_mode","") not in ("","none")):
            raise ValueError(f"{cid}: カットインに本編の時刻・歌詞・音源は指定できません / Untimed, silent cut-in expected")
        for key in (*timed, "audio_mode"):
            row.pop(key, None)
        mode = row.get("video_input_mode")
        if mode not in ("i2v", "flf2v", "t2v") or not row.get("video_prompt","").strip():
            raise ValueError(f"{cid}: 入力方式と動画プロンプトが必要です / Missing mode or video prompt")
        if mode != "t2v" and not row.get("image_prompt","").strip():
            raise ValueError(f"{cid}: 開始画像の指示が必要です / Missing image prompt")
        if ((mode != "flf2v" and row.get("selected_end_image")) or
                (mode == "t2v" and (row.get("selected_image") or row.get("video_source_image")))):
            raise ValueError(f"{cid}: 入力方式と採用画像が不一致 / Incompatible selected images")
        row.setdefault("shot_ja","")
        row.setdefault("image_method","direct")
        row["image_profile"] = row.get("image_profile") or s.still_settings.INHERIT
        row.update(cutin_ms=int(ms), lip_sync="none")
    return rows


def register_planned(s, c, pid, rows, *, preview, completed, initial):
    """Keep local cut-ins and existing decisions. A matching empty plan can receive finished stills."""
    added, filled, kept = [], [], []
    order = c.execute("SELECT COALESCE(MAX(ord),0) FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NOT NULL",
                      (pid,)).fetchone()[0]
    for row in rows:
        cid = row["cut_id"]
        old = c.execute("SELECT * FROM cuts WHERE pid=? AND id=? COLLATE NOCASE", (pid,cid)).fetchone()
        if old:
            fields = json.loads(old["fields"])
            if "cutin_ms" not in fields:
                raise ValueError(f"{cid}: 本編とカットインのIDが重複 / Conflicting main ID")
            # Only complete a still-empty, unchanged cut-in from the same proposal.
            if (initial or old["archived"] or old["id"]!=cid or not row.get("selected_image")
                    or fields.get("cutin_plan") != plan_signature(row)
                    or fields.get("cutin_plan") != plan_signature(fields)
                    or fields.get("cutin_draft") != draft_signature(fields)
                    or old["bindings"]!="null"
                    or old["t2v"] or bool(old["flf2v"]) != (row["video_input_mode"]=="flf2v")
                    or (old["flf2v"] and (not row.get("selected_end_image")
                        or json.loads(old["end_settings"])!=s.imported_end_settings(row,completed=completed)))
                    or c.execute("SELECT 1 FROM takes WHERE pid=? AND cut=?", (pid,cid)).fetchone()
                    or c.execute("SELECT 1 FROM clips WHERE pid=? AND cut=?", (pid,cid)).fetchone()):
                kept.append(cid)
                continue
            fields.update(video_prompt=row["video_prompt"], video_source_image=row.get("video_source_image",""))
            c.execute("UPDATE cuts SET fields=? WHERE pid=? AND id=?", (s.dump(fields),pid,cid))
            filled.append(cid)
            continue
        order += 1
        entry = dict(row, order=str(order), cutin_plan=plan_signature(row), cutin_draft=draft_signature(row))
        s.merge(c,pid,[entry],initialize_canvas=False,preview=preview,completed=completed,new_cutin=True)
        added.append(cid)
    return {"added":added, "filled":filled, "kept":kept}


def plan_signature(row):
    keys = ("cut_id","cutin_ms","shot_ja","image_method","image_profile","image_prompt","image_edit_prompt",
            "reference_assets","image_bindings","image_controls","video_profile","video_direction_ja","video_controls")
    return hashlib.sha256(json.dumps([row.get(k,"") for k in keys],ensure_ascii=False).encode()).hexdigest()


def draft_signature(row):
    return hashlib.sha256(row.get("video_prompt","").encode()).hexdigest()


def choose_first(c, job):
    """First successful candidate per role, never override a choice or reselect after clearing."""
    take = c.execute("""SELECT t.pid,t.cut,COALESCE(json_extract(t.snapshot,'$.still_role'),'start') AS role
                        FROM takes t JOIN cuts s ON t.pid=s.pid AND t.cut=s.id
                        WHERE t.job=? AND s.archived=0 AND s.t2v=0 AND t.status IN ('done','imported')
                          AND t.image IS NOT NULL AND json_extract(s.fields,'$.cutin_ms') IS NOT NULL""",
                     (job,)).fetchone()
    if not take:
        return
    role = take["role"]
    if c.execute("""SELECT 1 FROM takes WHERE pid=? AND cut=? AND job<>? AND image IS NOT NULL
                    AND status IN ('done','imported')
                    AND COALESCE(json_extract(snapshot,'$.still_role'),'start')=? LIMIT 1""",
                 (take["pid"], take["cut"], job, role)).fetchone():
        return
    column = "end_chosen" if role == "end" else "chosen"
    c.execute(f"UPDATE cuts SET {column}=? WHERE pid=? AND id=? AND {column} IS NULL AND (?='start' OR flf2v=1)",
              (job, take["pid"], take["cut"], role))


def _png(raw):
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(raw), formats=("PNG","JPEG","WEBP")) as im:
        if getattr(im,"n_frames",1)!=1:
            raise ValueError("静止画を1枚指定してください / Choose a single still image")
        out = io.BytesIO()
        ImageOps.exif_transpose(im).convert("RGBA").save(out, "PNG")
        return out.getvalue()


def _select(s, c, pid, cid, role, value, created):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("Invalid frame")
    if "job" in value:
        take = c.execute("""SELECT t.* FROM takes t JOIN cuts s ON t.pid=s.pid AND t.cut=s.id
                            WHERE t.pid=? AND t.job=? AND t.status IN ('done','imported')
                              AND t.image IS NOT NULL AND s.archived=0""",(pid,value["job"])).fetchone()
        if not take:
            raise ValueError("画像の選択を確認 / Reselect the still")
        path = external_media.candidate_path(s.DATA,"images",take["image"],take["snapshot"])
        if not path.is_file():
            raise ValueError("画像が見つかりません / Still not found")
        if take["cut"] == cid:
            return take["job"]
        # A new take owns its pixels even if the original scene is later removed.
        raw = path.read_bytes()
    else:
        encoded = value.get("data")
        if not isinstance(encoded,str) or not 0<len(encoded)<=40*1024*1024:
            raise ValueError("画像は1枚30 MiBまで / Choose an image up to 30 MiB")
        try:
            raw = base64.b64decode(encoded,validate=True)
        except ValueError as error:
            raise ValueError("画像を読み直してください / Reload the still") from error
    try:
        data = _png(raw)
    except (OSError, ValueError) as error:
        raise ValueError("画像を確認してください / Choose a valid PNG, JPEG or WebP") from error
    job = s.uid()
    path = s.DATA/"images"/(job+".png")
    created.extend((path.with_suffix(".part"),path))
    s.atomic_image(path,data)
    c.execute("INSERT INTO takes(pid,cut,job,status,snapshot,image) VALUES(?,?,?,'imported',?,?)",
              (pid,cid,job,s.dump(dict(still_role=role,cutin_input=True)),job+".png"))
    return job


def inputs(s, c, pid, cid, fields, body, created):
    row = s.record(c,pid,cid)
    current = "t2v" if row["t2v"] else "flf2v" if row["flf2v"] else "i2v"
    prompt = fields.get("video_prompt","")
    if body.get("cut") and body.get("original_inputs") != [current,row["chosen"],row["end_chosen"],prompt]:
        raise ValueError("入力設定が変わりました。開き直してください / Inputs changed. Reopen cut-in settings")
    mode = body["mode"]
    if mode not in ("i2v","flf2v","t2v") or not isinstance(body["video_prompt"],str):
        raise ValueError("Invalid cut-in inputs")
    picks = [None if mode=="t2v" else row["chosen"],row["end_chosen"]]
    for index,role in enumerate(("start","end")):
        if role not in body:
            continue
        if mode=="t2v" or (index and mode!="flf2v"):
            raise ValueError("入力方式を確認 / Check input mode")
        picks[index] = _select(s,c,pid,cid,role,body[role],created)
    fields["video_prompt"] = body["video_prompt"].strip()
    if prompt!=fields["video_prompt"] or [row["chosen"],row["end_chosen"]]!=picks:
        fields.pop("video_source_image",None)
    c.execute("""UPDATE cuts SET chosen=?,end_chosen=?,t2v=?,flf2v=?,input_mode_set=1,fields=?
                 WHERE pid=? AND id=?""", (*picks,int(mode=="t2v"),int(mode=="flf2v"),s.dump(fields),pid,cid))


def interval(saved, fps, frames):
    """Project frames, half-open. Keep the stored range intact on shorter replacement takes."""
    if saved:
        a,b = (round(saved[key]*fps/saved["fps"]) for key in ("start","end"))
        if 0<=a<min(b,frames):
            return a,min(b,frames)
    return 0,frames


def usage(s, pid, body, save):
    import slow_motion
    source = dict(job=body.get("job"),kind=body.get("kind"))
    with s.db(read_only=True) as c:
        path, base = slow_motion.describe(s,c,pid,source)
    meta = media.video_info(path)
    fps = base["fps"]
    frames = round(meta["duration"]*fps)
    with s.db(read_only=not save) as c:
        row = s.record(c,pid,base["cut"])
        fields = json.loads(row["fields"])
        if ("cutin_ms" not in fields or frames<1 or row[source["kind"]+"_pick"]!=source["job"]
                or (path,base)!=slow_motion.describe(s,c,pid,source)):
            raise ValueError("採用中のカットインを開き直してください / Reopen the adopted cut-in")
        saved = fields.get("cutin_range")
        start,end = interval(saved,fps,frames)
        adjusted = bool(saved and (round(saved["end"]*fps/saved["fps"])>frames or
                                   round(saved["start"]*fps/saved["fps"])!=start))
        info = dict(**base,frames=frames,size=list(media.display_size(meta)),saved=saved,start=start,end=end,adjusted=adjusted)
        if not save:
            return info
        if info!=body.get("info"):
            raise ValueError("素材か範囲が更新されました / Source or range changed. Reopen settings")
        a,b = body.get("start"),body.get("end")
        if type(a) is not int or type(b) is not int or not 0<=a<b<=frames:
            raise ValueError("使用範囲を確認 / Invalid range")
        if (a,b)==(0,frames):
            fields.pop("cutin_range",None)
        else:
            fields["cutin_range"] = dict(start=a,end=b,fps=fps)
        c.execute("UPDATE cuts SET fields=? WHERE pid=? AND id=?", (s.dump(fields),pid,base["cut"]))
    return {}
