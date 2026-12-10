"""Project lifecycle and local file-picker/reveal actions for the desktop web UI."""
import json
import os
import subprocess
import sys
from pathlib import Path

import project_store as store
import external_media


def pick_local(kind, language, initial=()):
    result=subprocess.run([sys.executable,"-X","utf8",str(Path(__file__).with_name("project_picker.py")),kind,language,*initial],
                          capture_output=True,text=True,encoding="utf-8",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        if kind == "comfy-batch":
            raise ValueError("ファイル選択画面を開けませんでした / Could not open the file picker")
        raise ValueError("フォルダー／ファイルのパスを直接入力してください / Enter the path directly")
    return result.stdout.strip()


def post(s, operation, body):
    manager=store.MANAGER
    if operation=="browse":
        kind=body.get("kind","folder")
        if kind not in ("folder","project","image","video","media-folder"): raise ValueError("Invalid picker")
        with manager.use(body.get("pid","")) as ctx:
            initial = [str(ctx.root)] if ctx.id and (kind in external_media.FORMATS or kind=="media-folder") else []
        path=pick_local(kind,body.get("language","ja"),initial)
        if kind in external_media.FORMATS: return {"paths":json.loads(path)}
        return {"path":path}
    if operation in ("create","open"):
        ctx=manager.create(body["folder"],body["name"]) if operation=="create" else manager.open(body["path"])
        if operation=="create" and body.get("raw"):
            with manager.use(ctx.id,True),s.db() as c:
                s.merge(c,ctx.id,s.parse_input(body["raw"]))
                store.preserve_input(body.get("filename","cuts.csv"),body["raw"].encode("utf-8"),"handoff/incoming")
        s.EVENT.set()
        return {"pid":ctx.id,"project":ctx.details()}
    pid=body.get("pid","")
    if operation=="requirements":
        import copy
        import project_requirements
        with manager.use(pid) as ctx:
            if not ctx.id: raise ValueError("プロジェクトを開いてください / Open a project")
            with ctx.connection() as c:
                c.execute("BEGIN")  # Consistent snapshot without reserving a write lock.
                snapshot=project_requirements.collect(s,c,pid,ctx.paths,copy.deepcopy(manager.runtime))
        return project_requirements.report(snapshot,body.get("check_environment") is True)
    if operation=="close": return {"pid":manager.close(pid)}
    if operation=="save-as":
        ctx=manager.save_as(pid,body["folder"],body["name"])
        return {"pid":ctx.id,"project":ctx.details()}
    with manager.use(pid,operation not in ("reveal",)) as ctx:
        if operation=="reveal":
            if "file_job" in body:
                with s.db(read_only=True) as c:
                    row=c.execute("SELECT job FROM post_jobs WHERE kind='file' AND status='done' AND job=?",
                                  (body["file_job"],)).fetchone()
                if not row: raise ValueError("完了した単体処理を選んでください / Choose a completed file job")
                target=ctx.paths / ("upscaled/"+row["job"]+".mp4")
                if not target.is_file(): raise ValueError("完成したMP4が見つかりません / Output MP4 not found")
            else:
                if not ctx.id: raise ValueError("プロジェクトを開いてください / Open a project")
                target=ctx.paths.resolve(body.get("relative",""))
                if not target.exists(): raise ValueError("File not found")
            if os.name=="nt":
                # Showing a folder is the explicit user action; never shell-execute an imported file.
                subprocess.Popen(["explorer.exe",str(target) if target.is_dir() else "/select,"+str(target)])
            return {"path":str(target)}
        if not ctx.id: raise ValueError("プロジェクトを開いてください / Open a project")
        if operation=="media-inspect": return {"files":external_media.inspect_paths(ctx,body["paths"],body["kind"])}
        if operation=="media-folder": return {"files":external_media.inspect_folder(ctx,body["folder"],body["kind"])}
        if operation=="media-import": return external_media.register(s,ctx,body)
        if operation=="last-frame":
            import last_frame
            return last_frame.save(s,ctx,body)
        if operation=="media-fit":
            with s.db() as c: external_media.change_fit(c,pid,body["job"],body["fit"])
            return {"ok":True}
        if operation=="save": return {"project":ctx.save()}
        if operation=="export-stills":
            with s.db() as c:
                payload=s.export_project(c,pid)
            path=ctx.keep_input("MV_stills_"+ctx.name+".zip",payload,"handoff/outgoing")
            return {"path":path}
        if operation=="import-file":
            source=Path(str(body["path"]).strip().strip('"')).resolve()
            if not source.is_file(): raise ValueError("File not found")
            # General project materials: preserve bytes without applying CSV/SRT instructions.
            if source.is_relative_to(ctx.root): return {"path":ctx.paths.relative(source)}
            target=ctx.reserve("inputs",source.name)
            import shutil
            shutil.copy2(source,target)
            return {"path":ctx.paths.relative(target)}
    raise ValueError("Unknown project operation")
