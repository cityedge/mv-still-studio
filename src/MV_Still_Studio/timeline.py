"""Live Studio cut sheet. Immutable subtitle inputs live in cut_plan."""
import hashlib
import json
import re
import uuid
from pathlib import Path
import project_store

from video_format import stamp

TIME = r"(\d{1,3}):([0-5]\d):([0-5]\d)[,.](\d{3})"


def lyric_text(text, fields):
    """Keep SRT display markers out of the planner's lyric fields."""
    if text.strip().casefold() != "[instrumental]":
        return text
    if (any(str(fields.get(key, "")).strip() for key in ("lyric_start_ms", "lyric_end_ms"))
            or fields.get("lip_sync", "").strip().casefold() == "sing"):
        raise ValueError(f"{fields.get('cut_id', '?')}：器楽と歌唱・発声時刻が矛盾しています / "
                         "Instrumental marker conflicts with lyric timing or singing")
    return ""


def parse(raw):
    data = raw.lstrip("\ufeff").replace("\r\n","\n").replace("\r","\n").strip()
    result = []
    seen = set()
    def ms(t):
        h,m,s,n = map(int,t)
        return ((h*60+m)*60+s)*1000+n
    for block in re.split(r"\n[ \t]*\n",data):
        lines = block.splitlines()
        if len(lines)<3 or not re.fullmatch(r"\d+",lines[0].strip()):
            raise ValueError("SRTの番号・本文を確認 / Invalid cue: "+block[:80])
        num = int(lines[0].strip())
        m = re.fullmatch(TIME+r"\s*-->\s*"+TIME,lines[1].strip())
        if not m or num in seen or num<1:
            raise ValueError(f"SRT #{num}: 時刻または番号が不正 / Invalid time or duplicate number")
        a,b = ms(m.groups()[:4]),ms(m.groups()[4:])
        if a>=b or (result and a<result[-1]["end"]):
            raise ValueError(f"SRT #{num}: 尺・重複・順序を確認 / Invalid or overlapping interval")
        result.append({"num":num,"start":a,"end":b,"text":"\n".join(lines[2:]).strip()})
        seen.add(num)
    return result


def load(c,pid):
    row = c.execute("SELECT cues,path,revision,length(previous)>0 FROM timelines WHERE pid=?",(pid,)).fetchone()
    return (json.loads(row[0]),row[1],row[2],bool(row[3])) if row else ([], "", "", False)


def read(c,pid,body):
    path = load(c,pid)[1]
    raw = body.get("raw")
    path = body.get("path",path)
    if raw is None:
        file = Path(path)
        ctx=project_store.current()
        if ctx and ctx.id and not file.is_absolute(): file=ctx.paths.resolve(path)
        if not file.is_absolute() or file.suffix.lower()!=".srt" or not file.is_file():
            raise ValueError("SRTの絶対パスを再指定 / Select the original SRT path or upload a copy")
        raw = file.read_bytes().decode("utf-8")
    cues = parse(raw)
    if not body.get("apply") and project_store.MANAGER:
        path=project_store.preserve_input(Path(path).name or "mv.srt",raw.encode("utf-8"),"inputs/subtitles")
    return cues,path,raw


def examine(c,pid,cues):
    old,_,rev,_ = load(c,pid)
    registered = bool(old)
    cue_numbers = {x["id"]:x["num"] for x in old}
    rows = c.execute("SELECT id,ord,fields,archived FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL ORDER BY ord,id",(pid,)).fetchall()
    available = []
    for r in rows:
        f = json.loads(r["fields"])
        available.append({"id":r["id"],"num":cue_numbers.get(r["id"],r["ord"]),"start":int(f.get("start_ms") or 0),
                          "end":int(f.get("end_ms") or 0),"text":f.get("lyric", ""),
                          "archived":bool(r["archived"]),"shot":f.get("shot_ja", ""),"text_known":"lyric" in f})
    if not old:
        old = [x for x in available if not x["archived"]]
    def norm(x):
        text=" ".join(x["text"].split()).casefold()
        return "" if text=="[instrumental]" else text
    same_sequence = len(old)==len(cues) and all(
        not x.get("text_known",True) or norm(x)==norm(y) for x,y in zip(old,cues))
    if same_sequence:
        mapping = [x["id"] for x in old]
    else:
        # Subtitle numbers are positions, not persistent scene identities. In
        # particular, the source lyric SRT omits the MV's instrumental scenes.
        mapping = [""] * len(cues)
        used = set()
        for key in (lambda x:(x["start"],x["end"],norm(x)), norm):
            for i,cue in enumerate(cues):
                if mapping[i]: continue
                value = key(cue)
                if not value: continue
                matches = [x for x in available if x["id"] not in used and key(x)==value]
                competing = sum(not mapping[j] and key(y)==value for j,y in enumerate(cues))
                if len(matches)==1 and competing==1:
                    mapping[i]=matches[0]["id"];used.add(matches[0]["id"])
    initial_timing_changed = not registered and any(
        (x["start"],x["end"])!=(y["start"],y["end"]) for x,y in zip(old,cues))
    return {"old":available,"mapping":mapping,"structural":bool(available) and (not same_sequence or initial_timing_changed),
            "revision":rev,"removed":[x["id"] for x in old if x["id"] not in mapping],
            "new_count":mapping.count("")}


def has_production_prompt(fields):
    return any(fields.get(key,"").strip() for key in ("image_prompt","image_edit_prompt","video_prompt"))


def production_scene_ids(c,pid):
    """Scenes with a decided input mode, prompts or candidates, including archived work."""
    rows = c.execute("SELECT id,fields,chosen,t2v,input_mode_set FROM cuts WHERE pid=?", (pid,))
    active = {r[0] for r in c.execute("SELECT cut FROM takes WHERE pid=? UNION SELECT cut FROM clips WHERE pid=?", (pid,pid))}
    ids = set()
    for row in rows:
        fields = json.loads(row["fields"])
        if "cutin_ms" in fields:
            continue
        if row["input_mode_set"] or row["t2v"] or row["chosen"] or row["id"] in active or has_production_prompt(fields):
            ids.add(row["id"])
    return ids


def from_cut_table(c,pid,rows):
    """Restore only layout, by explicit cut_id, from a complete cut table."""
    required = {"cut_id","order","start_ms","end_ms","lyric"}
    if not rows or any(not required<=set(row) for row in rows):
        raise ValueError("工程6の全曲cuts.csvが必要です（部分更新用は不可） / Select the complete step-6 cuts.csv")
    try:
        rows = sorted(rows,key=lambda r:int(r["order"]))
        orders = [int(r["order"]) for r in rows]
        if orders!=list(range(1,len(rows)+1)): raise ValueError()
        cues = [{"num":i,"start":int(r["start_ms"]),"end":int(r["end_ms"]),
                 "text":r["lyric"].strip() or "[Instrumental]"} for i,r in enumerate(rows,1)]
        if any(x["start"]<0 or x["start"]>=x["end"] or (i and cues[i-1]["end"]>x["start"]) for i,x in enumerate(cues)):
            raise ValueError()
    except (ValueError,TypeError):
        raise ValueError("CSVの順序・時刻を確認してください / Invalid cut-table order or timing") from None
    mapping = [r["cut_id"] for r in rows]
    existing = {r["id"]:r for r in c.execute("SELECT id,fields,archived FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL",(pid,))}
    if len(set(mapping))!=len(mapping) or not set(mapping)<=set(existing):
        raise ValueError("この作品の既存cut_idを持つCSVを選択してください / CSV must refer to existing scene IDs")
    missing = sorted(production_scene_ids(c,pid).difference(mapping))
    if missing:
        raise ValueError("制作中のシーンがCSVにありません。全曲CSVを選択 / Incomplete cut table: "+", ".join(missing))
    for cue,cid in zip(cues,mapping):
        lyric_text(cue["text"],json.loads(existing[cid]["fields"]))
    diff = examine(c,pid,cues)
    return {**diff,"new":cues,"mapping":mapping,"reactivated":[cid for cid in mapping if existing[cid]["archived"]],
            "removed":[cid for cid,r in existing.items() if not r["archived"] and cid not in mapping]}


def require_idle(c,pid):
    for table in ("takes","clips","post_jobs"):
        if c.execute("SELECT 1 FROM "+table+" WHERE pid=? AND status IN ('queued','running') LIMIT 1",(pid,)).fetchone():
            raise ValueError("生成・超解像を停止または完了してから区切りを変更してください / Stop or finish generation before changing the timeline")


def snapshot(c,pid):
    return [{"id":r["id"],"ord":r["ord"],"archived":r["archived"],"timing":{
        k:v for k,v in json.loads(r["fields"]).items() if k in ("order","start_ms","end_ms","lyric")}}
        for r in c.execute("SELECT * FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL",(pid,))]


def apply(c,pid,cues,path,revision,mapping):
    old,oldpath,current,_ = load(c,pid)
    if revision!=current:
        raise ValueError("SRTが更新されました / Reload the mapping")
    ids = {r[0] for r in c.execute("SELECT id FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL",(pid,))}
    used = [x for x in mapping if x]
    if len(mapping)!=len(cues) or len(used)!=len(set(used)) or not set(used)<=ids:
        raise ValueError("対応が重複または不明 / Invalid mapping")
    if old==[{**cue,"id":cid} for cue,cid in zip(cues,mapping)]:
        return
    require_idle(c,pid)
    prior = c.execute("SELECT previous FROM timelines WHERE pid=?",(pid,)).fetchone()
    history = json.loads(prior[0]) if prior and prior[0] else None
    previous = json.dumps([old,oldpath,snapshot(c,pid),history],ensure_ascii=False)
    c.execute("UPDATE cuts SET archived=1 WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL",(pid,))
    result = []
    for i,(cue,cid) in enumerate(zip(cues,mapping),1):
        if not cid:
            cid = f"C{cue['num']:03d}"
            if cid in ids:
                cid += "_"+uuid.uuid4().hex[:8]
            ids.add(cid)
            f = {"cut_id":cid,"image_method":"direct","image_profile":"qwen-original-t2i","image_prompt":""}
            c.execute("INSERT INTO cuts(pid,id,fields,bindings,prompt_defaults,ord) VALUES(?,?,?,'null',?,?)",
                      (pid,cid,json.dumps(f),json.dumps({"image_prompt":"","image_edit_prompt":""}),i))
        else:
            f = json.loads(c.execute("SELECT fields FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL AND id=?",(pid,cid)).fetchone()[0])
        f.update(start_ms=str(cue["start"]),end_ms=str(cue["end"]),order=str(i),lyric=lyric_text(cue["text"],f))
        c.execute("UPDATE cuts SET archived=0,ord=?,fields=? WHERE pid=? AND id=?",(i,json.dumps(f,ensure_ascii=False),pid,cid))
        result.append({**cue,"id":cid})
    newrev = uuid.uuid4().hex
    c.execute("INSERT OR REPLACE INTO timelines VALUES(?,?,?,?,?)",(pid,json.dumps(result,ensure_ascii=False),path,newrev,previous))


def undo(c,pid,revision=None):
    if revision is not None and revision!=load(c,pid)[2]:
        raise ValueError("SRTが更新されました / Reload the timeline")
    row = c.execute("SELECT previous FROM timelines WHERE pid=?",(pid,)).fetchone()
    if not row or not row[0]:
        raise ValueError("No previous SRT")
    require_idle(c,pid)
    saved = json.loads(row[0])
    if isinstance(saved,dict):
        import boundary_timing
        boundary_timing.undo(c,pid,saved)
        return
    cues,path,rows = saved[:3]
    previous = json.dumps(saved[3],ensure_ascii=False) if len(saved)>3 and saved[3] else None
    c.execute("UPDATE cuts SET archived=1 WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL",(pid,))
    for r in rows:
        f = json.loads(c.execute("SELECT fields FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL AND id=?",(pid,r["id"])).fetchone()[0])
        for key in ("order","start_ms","end_ms","lyric"):
            f.pop(key,None)
        f.update(r["timing"])
        if "lyric" in f:
            f["lyric"] = lyric_text(f["lyric"], f)
        c.execute("UPDATE cuts SET archived=?,ord=?,fields=? WHERE pid=? AND id=?",(r["archived"],r["ord"],json.dumps(f,ensure_ascii=False),pid,r["id"]))
    c.execute("UPDATE timelines SET cues=?,path=?,revision=?,previous=? WHERE pid=?",
              (json.dumps(cues,ensure_ascii=False),path,uuid.uuid4().hex,previous,pid))


def as_srt(cues):
    return "\n\n".join(f"{x['num']}\n{stamp(x['start'])} --> {stamp(x['end'])}\n{x['text']}" for x in cues)+"\n"


def save_cutin(s, pid, body, *, on_create=None):
    """A production scene with its own duration, never a song cue."""
    import edit_store
    ctx = project_store.current()
    if not ctx or not pid or ctx.id != pid:
        raise ValueError("Invalid project")
    duration = body.get("duration_ms")
    name = body.get("name", "")
    cid = body.get("cut")
    if type(duration) is not int or not 100 <= duration <= 60000:
        raise ValueError("生成尺は0.1〜60秒で指定してください / Choose 0.1–60 seconds")
    if not isinstance(name, str) or len(name.strip()) > 100:
        raise ValueError("素材名は100文字まで / Use up to 100 characters")
    with ctx.mutex:
        created = []
        with s.db(created_files=created) as c:
            new = cid is None
            if new:
                mode = body.get("mode", "i2v")
                if mode not in ("i2v", "flf2v", "t2v"):
                    raise ValueError("入力方式を確認 / Check input mode")
                order = c.execute("SELECT COALESCE(MAX(ord),0)+1 FROM cuts WHERE pid=? "
                                  "AND json_extract(fields,'$.cutin_ms') IS NOT NULL", (pid,)).fetchone()[0]
                while c.execute("SELECT 1 FROM cuts WHERE pid=? AND id=? COLLATE NOCASE",
                                (pid, f"KI{order:02d}")).fetchone():
                    order += 1
                cid = f"KI{order:02d}"
                fields = dict(cut_id=cid, order=str(order), image_profile="qwen21-comfy",
                              image_method="direct", image_prompt="", video_prompt="")
            else:
                row = s.record(c,pid,cid)
                fields = json.loads(row["fields"])
                if row["archived"] or "cutin_ms" not in fields:
                    raise ValueError("カットインを選択してください / Select a cut-in")
                if "original" in body and body["original"] != [fields["cutin_ms"], fields["shot_ja"]]:
                    raise ValueError("素材名または生成尺が変更されました / Reopen cut-in settings")
            fields.update(cutin_ms=duration, shot_ja=name.strip())
            backup = edit_store.prepare_v3(c, ctx, body, minimum=project_store.CUTIN_VERSION)
            if new:
                defaults = {"image_prompt":"", "image_edit_prompt":""}
                c.execute("INSERT INTO cuts(pid,id,ord,fields,bindings,prompt_defaults,t2v,flf2v,input_mode_set) "
                          "VALUES(?,?,?,?,'null',?,?,?,1)",
                          (pid,cid,order,s.dump(fields),s.dump(defaults),int(mode=="t2v"),int(mode=="flf2v")))
                if on_create:
                    on_create(c, cid)
            else:
                c.execute("UPDATE cuts SET fields=? WHERE pid=? AND id=?", (s.dump(fields),pid,cid))
            if "video_prompt" in body:
                import cutins
                cutins.inputs(s,c,pid,cid,fields,body,created)
        edit_store.finish_v3(ctx, backup)
    return {"id":cid, "backup":backup}
