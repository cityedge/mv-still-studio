"""Register portable, user-owned stills and finished clips without duplicating project media."""
import io
import json
import os
import shutil
import time
from pathlib import Path

import media
import project_store as store

FORMATS = {"image": {".png", ".jpg", ".jpeg", ".webp"}, "video": {".mp4", ".m4v", ".webm"}}


def material_path(root, relative, kind):
    if not relative or Path(relative).is_absolute() or Path(relative).suffix.lower() not in FORMATS[kind]:
        raise ValueError("取り込み素材のパスが不正です / Invalid imported media path")
    return store.Paths(root).resolve(relative)


def candidate_path(root, folder, filename, snapshot):
    if isinstance(snapshot, str):
        snapshot = json.loads(snapshot)
    imported = (snapshot or {}).get("external")
    if imported:
        return material_path(root, imported["path"], "image" if folder == "images" else "video")
    return root / folder / filename


def missing_candidates(c, root, pid):
    """Share one file check between the board, preview selection and missing-assets list."""
    missing = {}
    for folder, query in (
        ("images", "SELECT job,image,snapshot FROM takes WHERE pid=? AND image IS NOT NULL AND status IN ('done','imported')"),
        ("videos", "SELECT job,job||'.mp4',snap FROM clips WHERE pid=? AND status='done'"),
    ):
        for job, name, snapshot in c.execute(query, (pid,)):
            path = candidate_path(root, folder, name, snapshot)
            if not path.is_file():
                missing[folder, job] = path
    return missing


def frame_guide(root, snap, key, draft_job=None):
    relative = snap.get(key + "_external")
    if not relative:
        return root / "images" / snap[key]
    if draft_job and snap.get("end_still"):
        return root / "jobs" / draft_job / (key + "-guide.png")
    return material_path(root, relative, "image")


def png_bytes(path):
    from PIL import Image, ImageOps
    with Image.open(path) as image:
        if image.format == "PNG" and image.getexif().get(274, 1) == 1:
            return path.read_bytes()
        with io.BytesIO() as output:
            oriented=ImageOps.exif_transpose(image)
            if oriented.mode not in ("1","L","LA","P","I","I;16","RGB","RGBA"):
                oriented=oriented.convert("RGB")
            oriented.save(output,"PNG")
            return output.getvalue()


def input_path(ctx, value, kind):
    if kind not in FORMATS:
        raise ValueError("Unknown media type")
    path = Path(str(value).strip().strip('"'))
    path = (ctx.root / path).resolve()
    if not path.is_file() or path.suffix.lower() not in FORMATS[kind]:
        raise ValueError(f"{path.name} · 対応する素材ファイルを指定してください / Choose a supported file: " + ", ".join(sorted(FORMATS[kind])))
    return path


def inspect_source(path, kind):
    if kind == "image":
        try:
            from PIL import Image
        except ImportError as exc:
            raise ValueError("StudioのPython環境にPillowが必要です / Install Pillow in Studio's Python environment") from exc
        with Image.open(path) as image:
            expected={".png":"PNG",".jpeg":"JPEG",".jpg":"JPEG",".webp":"WEBP"}[path.suffix.lower()]
            if image.format != expected or getattr(image, "n_frames", 1) != 1:
                raise ValueError("単一の静止画を指定してください / Choose a single still image")
            image.load()
        return {}
    info = media.video_info(path)
    codecs = ("vp8", "vp9", "av1") if path.suffix.lower() == ".webm" else ("h264",)
    if info["codec_name"] not in codecs:
        raise ValueError("映像はH.264 MP4またはWebMを指定してください / Choose H.264 MP4 or WebM")
    return {key: info[key] for key in ("duration", "width", "height", "frames", "fps")}


def inspect_paths(ctx, paths, kind):
    if not isinstance(paths, list) or not 1 <= len(paths) <= 500:
        raise ValueError("素材ファイルを選択 / Choose media files")
    result = []
    for value in paths:
        path = input_path(ctx, value, kind)
        result.append({"path":str(path), "name":path.name, "bytes":path.stat().st_size,
                       "outside":not path.is_relative_to(ctx.root)})
    return result


def fit_mode(value):
    if value not in ("hold", "loop"):
        raise ValueError("尺不足時の処理が不正です / Choose hold or loop")
    return value


def inspect_folder(ctx, value, kind):
    if kind not in FORMATS or not isinstance(value,str) or not value.strip():
        raise ValueError("素材フォルダーを指定してください / Choose a media folder")
    folder=(ctx.root / value.strip().strip('"')).resolve()
    if not folder.is_dir(): raise ValueError("フォルダーが見つかりません / Folder not found")
    paths=sorted((p for p in folder.iterdir() if p.suffix.lower() in FORMATS[kind] and p.is_file()),
                 key=lambda p:(p.name.casefold(),p.name))
    if not paths: raise ValueError("直下に対応する素材がありません / No supported files directly in this folder")
    if len(paths)>500: raise ValueError("一度に500ファイルまでです / Choose a folder with at most 500 supported files")
    return inspect_paths(ctx,paths,kind)


def stamp(path):
    stat=path.stat()
    return stat.st_size,stat.st_mtime_ns


def entries(c, pid, kind):
    table, field = ("takes", "snapshot") if kind == "image" else ("clips", "snap")
    for row in c.execute(f"SELECT job,cut,status,{field} FROM {table} WHERE pid=? AND json_type({field}, '$.external')='object'", (pid,)):
        yield row, json.loads(row[field])["external"]


def add_imported_still(s,c,pid,cid,job,meta):
    import cutins
    c.execute("INSERT INTO takes(pid,cut,job,status,snapshot,image) VALUES(?,?,?,'imported',?,?)",
              (pid,cid,job,s.dump({"external":meta}),job+".png"))
    cutins.choose_first(c,job)


def register(s, ctx, body):
    kind = body["kind"]
    adopt = body.get("adopt", False)
    if type(adopt) is not bool or (adopt and kind != "image"):
        raise ValueError("登録と同時に採用できるのは静止画だけです / Only stills can be adopted on import")
    items = body["entries"]
    if not isinstance(items, list) or not 1 <= len(items) <= 500:
        raise ValueError("素材を選択 / Choose media")
    prepared = []
    seen = set()
    for item in items:
        path = input_path(ctx, item["path"], kind)
        if not path.is_relative_to(ctx.root) and body.get("copy_outside") is not True:
            raise ValueError("作品外の素材はコピーの確認が必要です / Confirm copying files into the project")
        if item["id"] in seen:
            raise ValueError("対象シーンが重複しています / Assign each file to a distinct scene")
        seen.add(item["id"])
        version=stamp(path)
        prepared.append((item["id"], path, inspect_source(path, kind), store.digest(path), version))
    fit = fit_mode(body.get("fit", "hold"))
    # Serialize imports in one project without holding SQLite's writer lock during media I/O.
    with ctx.mutex:
        with ctx.connection() as c:
            by_hash = {meta["sha256"]:meta["path"] for _, meta in entries(c,ctx.id,kind)
                       if material_path(ctx.root,meta["path"],kind).is_file()}
        by_hash.update((digest,ctx.paths.relative(path)) for _,path,_,digest,_ in prepared if path.is_relative_to(ctx.root))
        created = []
        try:
            registrations = []
            for cid,path,spec,digest,version in prepared:
                if stamp(path)!=version:
                    raise ValueError(path.name+" · 確認中に素材が変更されました / Source changed during import")
                target = path if path.is_relative_to(ctx.root) else copy_source(ctx,path,kind,digest,by_hash,created)
                relative = ctx.paths.relative(target)
                by_hash[digest] = relative
                registrations.append((cid,{"path":relative,"sha256":digest,**spec},target,version if target==path else stamp(target)))
            with s.db() as c:
                active = {(r["cut"],meta["path"],meta["sha256"]): r["job"]
                          for r,meta in entries(c,ctx.id,kind) if r["status"]!="deleted"}
                added = 0
                for cid,meta,target,version in registrations:
                    if not c.execute("SELECT 1 FROM cuts WHERE pid=? AND id=? AND archived=0",(ctx.id,cid)).fetchone():
                        raise ValueError("シーンが見つかりません / Unknown scene: "+cid)
                    if stamp(target)!=version:
                        raise ValueError(target.name+" · 確認中に素材が変更されました / Source changed during import")
                    existing = active.get((cid,meta["path"],meta["sha256"]))
                    if existing:
                        if adopt:
                            s.choose_take(c,ctx.id,existing)
                        continue
                    job = s.uid()
                    if kind=="image":
                        add_imported_still(s,c,ctx.id,cid,job,meta)
                        if adopt:
                            s.choose_take(c,ctx.id,job)
                    else:
                        meta["fit"] = fit
                        c.execute("INSERT INTO clips(pid,cut,job,mode,status,snap,created) VALUES(?,?,?,'final','done',?,?)",
                                  (ctx.id,cid,job,s.dump({"external":meta}),time.time_ns()))
                    added += 1
            return {"count":added,"adopted":len(registrations)} if adopt else {"count":added}
        except BaseException:
            for path in created:
                path.unlink(missing_ok=True)
            raise


def copy_source(ctx,path,kind,digest,by_hash,created):
    relative=by_hash.get(digest)
    if relative:
        existing=material_path(ctx.root,relative,kind)
        if existing.is_file() and store.digest(existing)==digest:
            return existing
    target=ctx.reserve("inputs/stills" if kind=="image" else "inputs/videos",path.name)
    part=target.with_suffix(target.suffix+".part")
    created.append(part)
    shutil.copyfile(path,part)
    if store.digest(part)!=digest:
        raise ValueError("コピー中に素材が変更されました / Source changed during copy")
    os.replace(part,target)
    created[-1]=target
    return target


def change_fit(c, pid, job, value):
    row = c.execute("SELECT snap FROM clips WHERE pid=? AND job=? AND status='done'", (pid,job)).fetchone()
    snap = json.loads(row[0]) if row else {}
    if not snap.get("external"):
        raise ValueError("取り込み動画を選択してください / Choose an imported clip")
    snap["external"]["fit"] = fit_mode(value)
    c.execute("UPDATE clips SET snap=? WHERE job=?", (json.dumps(snap,ensure_ascii=False),job))
