"""Portable projects. Files belong to a project; requests and jobs hold a fixed context."""
import contextvars
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path

FORMAT = "mv-studio-project"
CUTIN_VERSION = 2  # Also the first format with fixed v3.0/3.1 placement documents.
VERSION = 3  # Earlier editors cannot protect assets in the new timing records.
BOUND = contextvars.ContextVar("mv_project", default=None)
MANAGER = None
LAYOUT = {"studio.sqlite": "_studio/state.sqlite", "images": "generated/images", "videos": "generated/clips",
          "upscaled": "generated/upscaled", "refs": "refs", "audio": "_studio/audio", "jobs": "_studio/jobs",
          "cache": "_studio/base-images", "thumbs": "_studio/thumbs", "latents": "_studio/latents",
          "video_inputs": "inputs/videos", "exports": "exports/previews"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def atomic_json(path, value):
    path = Path(path)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("x", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n"); f.flush(); os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(4*1024*1024), b""):
            h.update(block)
    return h.hexdigest()


def safe_name(name):
    name = str(name).strip()
    if not name or len(name) > 100 or name.endswith((".", " ")) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        raise ValueError("プロジェクト名を確認してください / Invalid project name")
    if name.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1,10)], *[f"LPT{i}" for i in range(1,10)]}:
        raise ValueError("予約された名前です / Reserved filename")
    return name


class Paths:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def __truediv__(self, key):
        parts = Path(key).parts
        if not parts or Path(key).is_absolute() or any(p in ("..", ".") for p in parts):
            raise ValueError("Invalid project-relative path")
        return self.resolve(Path(LAYOUT.get(parts[0], parts[0])), *parts[1:])

    def resolve(self, *parts):
        p = self.root.joinpath(*parts).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError("素材がプロジェクトの外を参照しています / Asset escapes the project folder")
        return p

    def relative(self, path):
        p = Path(path).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError("Asset is outside the project")
        return p.relative_to(self.root).as_posix()

    def __fspath__(self):
        return str(self.root)

    def __str__(self):
        return str(self.root)


class BoundPaths:
    """Compatibility of the path API, without shared mutable project selection."""
    def __truediv__(self, key):
        return current().paths / key

    def __fspath__(self):
        return str(current().root)

    def __str__(self):
        return str(current().root)


def current():
    return BOUND.get() or (MANAGER.app if MANAGER else None)


def database_busy(exc):
    # Python 3.10 has no sqlite_errorcode. Later versions can also return
    # extended result codes whose low byte is SQLITE_BUSY (5) or SQLITE_LOCKED (6).
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None:
        return (code & 255) in (5, 6)
    return str(exc).split(":")[0] in ("database is locked", "database table is locked", "database schema is locked")


@contextmanager
def bind(ctx):
    token = BOUND.set(ctx)
    try:
        yield ctx
    finally:
        BOUND.reset(token)


def acquire_lock(path):
    f = None
    try:
        f = Path(path).open("a+b")
        if f.seek(0, 2) == 0:
            f.write(b"0"); f.flush()
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        if f: f.close()
        return None


class Project:
    def __init__(self, root, marker=None, info=None, lock=None):
        self.root = Path(root).resolve(); self.paths = Paths(self.root)
        self.marker = marker; self.info = info or {}; self.lock = lock
        self.id = self.info.get("project_id", ""); self.name = self.info.get("name", "")
        self.readonly = bool(marker and not lock)
        self.leases = 0; self.frozen = False; self.mutex = threading.RLock()

    @contextmanager
    def connection(self, write=False):
        if write and self.readonly:
            raise ValueError("読み取り専用で開いています / Project is read-only")
        path = self.paths / "studio.sqlite"
        c = sqlite3.connect(path.as_uri()+"?mode="+("ro" if self.readonly else "rw"), uri=True, timeout=25)
        c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()

    def busy(self):
        with self.connection() as c:
            return any(c.execute("SELECT 1 FROM "+table+" WHERE status IN ('queued','running') LIMIT 1").fetchone()
                       for table in ("takes", "clips", "post_jobs", "exports", "vocal_stems"))

    def details(self, c=None):
        if c is None:
            with self.connection() as conn:
                return self.details(conn)
        row = c.execute("SELECT revision,updated_at FROM project_meta WHERE id=1").fetchone() if self.id else None
        return {"id": self.id, "name": self.name, "path": str(self.marker or ""), "folder": str(self.root),
                "readonly": self.readonly, "format_version": self.info.get("version"), "revision": row[0] if row else 0, "saved_at": row[1] if row else ""}

    def reserve(self, category, name):
        if self.readonly:
            raise ValueError("Project is read-only")
        folder = self.paths.resolve(category)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return folder / (stamp+"-"+uuid.uuid4().hex[:8]+"_"+Path(name).name)

    def keep_input(self, name, data, category="inputs"):
        target = self.reserve(category, name)
        temp = target.with_suffix(target.suffix+".part")
        temp.write_bytes(data); os.replace(temp, target)
        return self.paths.relative(target)

    def missing(self, c, edit_master=None, candidates=None):
        if candidates is None:
            from external_media import missing_candidates
            candidates = missing_candidates(c, self.paths, self.id)
        result = [self.paths.relative(p) for p in candidates.values()]
        paths = [self.paths/"refs"/r[0] for r in c.execute("SELECT blob FROM refs")]
        paths += [self.paths/"audio"/r[0] for r in c.execute("SELECT audio FROM motion_projects WHERE audio != ''")]
        paths += [self.paths.resolve(r[0]) for r in c.execute("SELECT cache FROM clips WHERE cache != '' AND status!='deleted'")]
        paths += [self.paths/"upscaled"/(r[0]+".mp4") for r in c.execute("SELECT job FROM post_jobs WHERE status='done'")]
        # Replacing the generation song leaves the editor on its own master.
        if edit_master is None:
            import edit_store
            saved = edit_store.load(c)
            edit_master = saved.edit.master if saved else ""
        if edit_master:
            paths.append(self.paths.resolve(edit_master))
        # Export history records deliveries. A delivery used as an input is checked by that input's reference.
        paths += [self.paths.resolve(r[0]) for r in c.execute("SELECT source FROM post_jobs WHERE kind='file'")]
        for p in paths:
            if not p.is_file(): result.append(self.paths.relative(p))
        return sorted(set(result))

    def save(self):
        if self.readonly: raise ValueError("読み取り専用です / Project is read-only")
        with self.mutex, self.connection(True) as c:
            missing = self.missing(c)
            if missing: raise ValueError("不足する素材を再指定してください / Missing assets: "+", ".join(missing[:8]))
            # Register durable user/produced files. Transient jobs and thumbnails are not assets.
            skip = {"_studio", ".git"}
            seen=set(); updates=[]
            for path in self.root.rglob("*"):
                rel = path.relative_to(self.root)
                if rel.parts[0] in skip or path == self.marker or not path.is_file() or path.suffix in (".tmp", ".part"):
                    continue
                path = self.paths.resolve(rel)
                stat = path.stat(); key = rel.as_posix()
                seen.add(key)
                old = c.execute("SELECT size,mtime_ns FROM assets WHERE path=?", (key,)).fetchone()
                if old and tuple(old) == (stat.st_size, stat.st_mtime_ns): continue
                sha = digest(path)
                updates.append((uuid.uuid4().hex,key,stat.st_size,stat.st_mtime_ns,sha))
            # Large media hashing must not hold the DB's write lock while generation reports progress.
            c.execute("BEGIN IMMEDIATE")
            c.executemany("INSERT INTO assets(id,path,size,mtime_ns,sha256) VALUES(?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET size=excluded.size,mtime_ns=excluded.mtime_ns,sha256=excluded.sha256",updates)
            c.executemany("DELETE FROM assets WHERE path=?",[(r[0],) for r in c.execute("SELECT path FROM assets").fetchall() if r[0] not in seen])
            if c.total_changes: c.execute("UPDATE project_meta SET revision=revision+1,updated_at=?",(now(),))
            c.commit()
            self.checkpoint(c)
        return self.details()

    def checkpoint(self, c):
        """Snapshot committed edits, even when original media are temporarily missing."""
        checkpoint = self.paths.resolve("_studio/checkpoints")
        checkpoint.mkdir(exist_ok=True)
        temp = checkpoint/(uuid.uuid4().hex+".tmp")
        with closing(sqlite3.connect(temp)) as copy:
            c.backup(copy)
        os.replace(temp, checkpoint/"last-save.sqlite")
        row = c.execute("SELECT revision,updated_at FROM project_meta WHERE id=1").fetchone()
        self.info.update(revision=row[0], saved_at=row[1])
        atomic_json(self.marker, self.info)


def matches_marker(c, info, meta):
    if not meta or meta[0] != info["project_id"]:
        return False
    if meta[1] == info["version"]:
        return True
    # Old Studio also checks project_meta, so even this crash window is write-protected.
    previous, target = info["version"], meta[1]
    if not previous < target <= VERSION or c.execute("PRAGMA user_version").fetchone()[0] != target:
        return False
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "mv_edit" in tables:
        row = c.execute("SELECT json_extract(document,'$.version') FROM mv_edit WHERE id=1").fetchone()
        if row:
            return (target, row[0]) in ((CUTIN_VERSION, 1), (VERSION, 2))
    return previous == 1 and "cuts" in tables and bool(c.execute(
        "SELECT 1 FROM cuts WHERE pid=? AND json_type(fields,'$.cutin_ms')='integer' LIMIT 1",
        (info["project_id"],)).fetchone())


def read_marker(marker):
    if marker.suffix.lower() != ".mvproj" or not marker.is_file():
        raise ValueError(".mvproj を選んでください / Choose a .mvproj file")
    info = json.loads(marker.read_text("utf-8"))
    if (not isinstance(info,dict) or info.get("format")!=FORMAT or type(info.get("version")) is not int
            or info["version"] not in (1, CUTIN_VERSION, VERSION)
            or not re.fullmatch("[a-f0-9]{32}",str(info.get("project_id","")))):
        raise ValueError("対応していないプロジェクト形式です / Unsupported project format")
    if not isinstance(info.get("name"),str) or not info["name"].strip(): raise ValueError("Invalid project name")
    return info


class Manager:
    def __init__(self, app_root, initialize, protected):
        from comfy_launcher import Launchers
        self.root = Path(app_root).resolve(); self.protected = Path(protected).resolve()
        self.initialize = initialize; self.opened = {}; self.guard = threading.RLock(); self.active = ""
        self.stopping = False; self.requests = 0
        self.comfy_launchers = Launchers(self)
        self.permitted(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        if (self.root/"studio.sqlite").exists(): raise ValueError("旧形式DBは開けません / Legacy database is not supported")
        if list(self.root.glob("*.mvproj")): raise ValueError("作品は --project で開いてください / Use --project, not --app-data, for a project")
        self.runtime_file = self.root/"runtime.json"
        self.runtime = json.loads(self.runtime_file.read_text("utf-8")) if self.runtime_file.exists() else {"format":"mv-studio-app-state","version":1,"recent": [], "endpoints": {}}
        if self.runtime.get("format")!="mv-studio-app-state" or self.runtime.get("version")!=1 or ((self.root/"_studio/state.sqlite").exists() and not self.runtime_file.exists()):
            raise ValueError("アプリ設定の保存先が不正です / Unsupported app storage")
        self.app = Project(self.root)
        self.app.paths.resolve("_studio").mkdir(exist_ok=True)
        self.app.lock = acquire_lock(self.app.paths.resolve("_studio/app.lock"))
        if not self.app.lock: raise ValueError("アプリ保存先が使用中です / App storage is already in use")
        try:
            with bind(self.app): self.initialize()
            self.persist_runtime()
        except BaseException:
            self.app.lock.close()
            raise

    def permitted(self, path):
        path = Path(str(path).strip().strip('"')).expanduser()
        if not path.is_absolute(): raise ValueError("絶対パスを指定してください / Choose an absolute path")
        path = path.resolve()
        if path == self.protected or path.is_relative_to(self.protected):
            raise ValueError("旧版のフォルダーは変更できません / Legacy folder is protected")
        return path

    def persist_runtime(self):
        atomic_json(self.runtime_file, self.runtime)

    def remember(self, ctx):
        recent = [{"id":ctx.id,"name":ctx.name,"path":str(ctx.marker),"opened_at":now()}]+[
            r for r in self.runtime.get("recent", []) if r["path"] != str(ctx.marker)]
        recent = recent[:20]
        atomic_json(self.runtime_file,{**self.runtime,"recent":recent})
        self.runtime["recent"] = recent

    def create(self, folder, name):
        root = self.permitted(folder); name = safe_name(name)
        with self.guard:
            if (root/"_studio").exists() or list(root.glob("*.mvproj")):
                raise ValueError("プロジェクトがあるフォルダーです / This folder already contains a project")
            root.mkdir(parents=True, exist_ok=True)
            marker = root/(name+".mvproj")
            info = {"format":FORMAT,"version":VERSION,"project_id":uuid.uuid4().hex,"name":name,"created_at":now()}
            (root/"_studio").mkdir()
            lock = acquire_lock(root/"_studio/project.lock")
            if not lock: raise ValueError("Cannot lock new project")
            ctx = Project(root, marker, info, lock)
            try:
                with bind(ctx): self.initialize()
                with ctx.connection(True) as c:
                    c.execute("BEGIN IMMEDIATE")
                    c.execute("CREATE TABLE project_meta(id INTEGER PRIMARY KEY,project_id TEXT,version INTEGER,revision INTEGER,updated_at TEXT)")
                    c.execute("CREATE TABLE assets(id TEXT PRIMARY KEY,path TEXT UNIQUE,size INTEGER,mtime_ns INTEGER,sha256 TEXT)")
                    c.execute("INSERT INTO project_meta VALUES(1,?,?,0,?)",(ctx.id, VERSION, now()))
                    c.execute("INSERT INTO projects VALUES(?,?)",(ctx.id,ctx.name))
                    import video_models
                    import still_settings
                    still_settings.initialize(c,self.runtime.get("image_defaults"),self.root/"anima_loras.json")
                    video_cfg=video_models.new_config(self.runtime.get("video_defaults"))
                    video_cfg.pop("url",None)
                    c.execute("INSERT INTO motion_projects VALUES(?,?,?,?)",(ctx.id,json.dumps(video_cfg),"",""))
                    c.execute(f"PRAGMA user_version={VERSION}"); c.commit()
                for rel in ("generated/images","generated/clips","generated/upscaled","exports/previews","exports/final","exports/scene-audio","handoff/outgoing","handoff/incoming","inputs","refs","_studio/latents"):
                    ctx.paths.resolve(rel).mkdir(parents=True,exist_ok=True)
                atomic_json(marker, info)
                self.remember(ctx)
                self.opened[ctx.id] = ctx; self.active = ctx.id
                return ctx
            except BaseException:
                lock.close()
                raise

    def open(self, filename):
        marker = self.permitted(filename)
        info = read_marker(marker)
        paths = Paths(marker.parent); database = paths/"studio.sqlite"
        if not database.is_file(): raise ValueError("状態ファイルがありません / Project state is missing")
        try:
            with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)) as c:
                meta = c.execute("SELECT project_id,version FROM project_meta WHERE id=1").fetchone()
                ids = c.execute("SELECT id FROM projects").fetchall()
                if not matches_marker(c, info, meta) or ids != [(info["project_id"],)]: raise ValueError("Project identity mismatch")
                if c.execute("PRAGMA quick_check").fetchone()[0] != "ok": raise ValueError("Project database is damaged")
        except sqlite3.Error as e:
            if database_busy(e):
                raise ValueError("作品のデータベースを使用中です。少し待って開き直してください / Project database is busy. Try again shortly.") from e
            raise ValueError("旧形式または不正なDBです / Unsupported project database") from e
        with self.guard:
            previous = self.opened.get(info["project_id"])
            if previous:
                if previous.marker != marker: raise ValueError("同じ作品IDの別コピーが開いています。先に閉じてください / Close the other copy of this project first")
                self.remember(previous);self.active=previous.id;return previous
            lock = acquire_lock(paths.resolve("_studio/project.lock"))
            ctx = Project(marker.parent,marker,info,lock)
            try:
                if not ctx.readonly:
                    # Recover a first edit committed before the marker could be replaced.
                    if info["version"] != meta[1]:
                        info["version"] = meta[1]
                        atomic_json(marker, info)
                    # ZIPs may omit empty runtime directories (notably the thumbnail cache).
                    for key in LAYOUT:
                        if key!='studio.sqlite':(paths/key).mkdir(parents=True,exist_ok=True)
                    # Apply the same schema upgrades and interrupted-job recovery as at startup.
                    with bind(ctx): self.initialize()
                    with ctx.connection(True) as c:
                        for table in ("takes","clips","post_jobs","exports"):
                            c.execute("UPDATE "+table+" SET status='cancelled',detail='再開後に再予約 / Queue again after reopening' WHERE status='queued'")
                        if c.total_changes: c.execute("UPDATE project_meta SET revision=revision+1,updated_at=?",(now(),))
                        c.commit()
                self.remember(ctx)
            except BaseException:
                if lock: lock.close()
                raise
            self.opened[ctx.id]=ctx; self.active=ctx.id
            return ctx

    def get(self, pid):
        if not pid: return self.app
        with self.guard:
            ctx=self.opened.get(pid)
            if not ctx: raise ValueError("プロジェクトを開き直してください / Open the project again")
            return ctx

    @contextmanager
    def use(self, pid, write=False):
        with self.guard:
            if self.stopping: raise ValueError("Studioを終了中です / Studio is shutting down")
            ctx=self.get(pid)
            if ctx.frozen: raise ValueError("保存・終了処理中です / Project is being saved or closed")
            if write and ctx.readonly: raise ValueError("読み取り専用です / Project is read-only")
            ctx.leases+=1
        try:
            with bind(ctx): yield ctx
        finally:
            with self.guard: ctx.leases-=1

    @contextmanager
    def exclusive(self, pid):
        with self.guard:
            ctx=self.get(pid)
            if not ctx.id or ctx.frozen or (not ctx.readonly and ctx.busy()):
                raise ValueError("処理が終わってから操作してください / Wait for project operations and generation to finish")
            ctx.frozen=True
        try:
            until=time.monotonic()+5
            while ctx.leases and time.monotonic()<until: time.sleep(.02)
            if ctx.leases: raise ValueError("処理が終わってから操作してください / Wait for project operations to finish")
            if not ctx.readonly and ctx.busy(): raise ValueError("生成予約が残っています / Wait for generation to finish")
            yield ctx
        finally:
            with self.guard: ctx.frozen=False

    def close(self,pid):
        with self.exclusive(pid) as ctx:
            if not ctx.readonly: ctx.save()
            with self.guard:
                self.opened.pop(pid)
                if ctx.lock: ctx.lock.close()
                if self.active==pid: self.active=next(iter(self.opened),"")
        return self.active

    def save_as(self,pid,folder,name):
        destination=self.permitted(folder);name=safe_name(name)
        with self.exclusive(pid) as source:
            if source.readonly:
                raise ValueError("別のStudioで閉じてからコピーしてください / Close this project in the other Studio before copying")
            self.check_copy_destination(source,destination)
            source.save()
            destination.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".mvstudio-copy-",dir=destination.parent) as tmp:
                staged=Path(tmp)/"project"
                staged.mkdir()
                self.write_project_copy(source,staged,name)
                # Publish only a complete copy. Never remove a nonempty destination.
                self.check_copy_destination(source,destination)
                was_empty=destination.exists()
                if was_empty: destination.rmdir()
                try:
                    staged.rename(destination)
                except OSError:
                    if was_empty and not destination.exists(): destination.mkdir()
                    raise
            marker=destination/(name+".mvproj")
            try:
                return self.open(marker)
            except (OSError,ValueError,sqlite3.Error) as exc:
                raise ValueError(f"コピーは保存済みです。作品を開き直してください / Copy saved. Reopen {marker}: {exc}") from exc

    def check_copy_destination(self,source,destination):
        if destination==source.root or destination.is_relative_to(source.root) or source.root.is_relative_to(destination):
            raise ValueError("元と独立したフォルダーを選んでください / Choose a separate folder")
        if destination.exists() and any(destination.iterdir()):
            raise ValueError("空の保存先を選んでください / Destination must be empty")

    def write_project_copy(self,source,destination,name):
        """Prepare an independent project and its checkpoint in a private staging folder."""
        for path in source.root.rglob("*"):
            rel=path.relative_to(source.root)
            if rel==source.marker.relative_to(source.root) or rel.parts[:2] in (("_studio","checkpoints"), ("_studio","before-v3")): continue
            if rel.parent==Path("_studio") and path.name in ("project.lock", "state.sqlite", "state.sqlite-journal", "state.sqlite-wal", "state.sqlite-shm"): continue
            if rel.parts[0] in ("_studio","generated") and path.suffix in (".part",".tmp"): continue
            resolved=source.paths.resolve(rel)
            target=destination/rel
            if path.is_dir(): target.mkdir(parents=True,exist_ok=True)
            elif path.is_file(): target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(resolved,target)
        dbpath=Paths(destination)/"studio.sqlite"
        with source.connection() as c, closing(sqlite3.connect(dbpath)) as copy: c.backup(copy)
        new_id=uuid.uuid4().hex
        with closing(sqlite3.connect(dbpath)) as c:
            for table in ("projects","cuts","refs","takes","motion_projects","timelines","cut_plans","clips","exports","post_jobs","post_config","vocal_stems","video_queue_policy"):
                if table in ("cut_plans","video_queue_policy") and not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    continue  # Copying a read-only older project without schema setup.
                column="id" if table=="projects" else "pid"
                c.execute("UPDATE "+table+" SET "+column+"=? WHERE "+column+"=?",(new_id,source.id))
            c.execute("UPDATE projects SET name=?",(name,))
            c.execute("UPDATE project_meta SET project_id=?,revision=revision+1,updated_at=?",(new_id,now()))
            c.commit()
        info={**source.info,"project_id":new_id,"name":name,"created_at":now(),"copied_from":source.id}
        marker=destination/(name+".mvproj")
        lock=acquire_lock(destination/"_studio"/"project.lock")
        if not lock: raise ValueError("コピー先をロックできません / Cannot lock project copy")
        with lock:
            Project(destination,marker,info,lock).save()

    @contextmanager
    def operation(self):
        """Also protect unbound project actions (open, copy, file picker) from exit."""
        with self.guard:
            if self.stopping: raise ValueError("Studioを終了中です / Studio is shutting down")
            self.requests += 1
        try:
            yield
        finally:
            with self.guard: self.requests -= 1

    def prepare_shutdown(self, release_urls=()):
        with self.guard:
            if self.stopping: raise ValueError("Studioを終了中です / Studio is shutting down")
            if self.requests:
                raise ValueError("操作の完了を待って、再度終了してください / Wait for the current operation, then try again")
            self.stopping = True
            contexts = [*self.opened.values(), self.app]
        try:
            for ctx in contexts:
                if not ctx.readonly and ctx.busy():
                    raise ValueError("生成・超解像・書き出しの実行中または待機中です。完了を待つか、待機分を取り消してから終了してください / Rendering, upscaling or export jobs are running or queued. Wait for completion or cancel waiting jobs before exiting")
            # Existing reads and workers finish; the stopping flag prevents new leases.
            until = time.monotonic()+3
            while any(ctx.leases for ctx in contexts) and time.monotonic()<until:
                time.sleep(.02)
            if any(ctx.leases for ctx in contexts):
                raise ValueError("処理の完了を待って、再度終了してください / Wait for current operations, then try again")
            for ctx in contexts:
                if ctx.id and not ctx.readonly:
                    with ctx.mutex, ctx.connection() as c: ctx.checkpoint(c)
            self.persist_runtime()
            if release_urls:
                import gpu
                gpu.release_for_exit(self, release_urls)
        except BaseException:
            with self.guard: self.stopping = False
            raise

    def shutdown(self):
        self.comfy_launchers.close()
        for ctx in [*self.opened.values(),self.app]:
            if ctx.lock: ctx.lock.close()


def endpoint_settings(runtime):
    import comfy
    return {"default": runtime.get("default_endpoint", comfy.DEFAULT_URL),
            "overrides": dict(runtime.get("endpoints", {}))}


def runtime_config(config, key):
    if not MANAGER: return config
    settings = endpoint_settings(MANAGER.runtime)
    return {**config, "url": settings["overrides"].get(key, settings["default"])}


def requested_endpoint(value):
    """An empty override follows this PC's default. Return the effective URL."""
    import comfy
    if not isinstance(value, str):
        raise ValueError("ComfyUIのURLを入力してください / Expected a ComfyUI URL")
    if value.strip():
        return comfy.normalize_url(value)
    return endpoint_settings(MANAGER.runtime if MANAGER else {})["default"]


def asset_path(root, value):
    ctx=current()
    return ctx.paths.resolve(value) if ctx and ctx.id else Path(value)


def set_endpoint(key,url,*,verified_url=None):
    if MANAGER:
        with MANAGER.guard:
            runtime = dict(MANAGER.runtime)
            if key == "default":
                if not isinstance(url, str) or not url.strip():
                    raise ValueError("既定の接続先を入力してください / Enter a default server URL")
                runtime["default_endpoint"] = requested_endpoint(url)
            else:
                if verified_url is not None and requested_endpoint(url) != verified_url:
                    raise ValueError("検証中に接続先が変わりました / Server changed during verification")
                overrides = dict(runtime.get("endpoints", {}))
                if url.strip():
                    overrides[key] = requested_endpoint(url)
                else:
                    overrides.pop(key, None)
                runtime["endpoints"] = overrides
            if runtime != MANAGER.runtime:
                atomic_json(MANAGER.runtime_file, runtime)
                MANAGER.runtime = runtime


def remember_video_defaults(changes):
    remember_defaults("video_defaults", changes)


def remember_defaults(group, changes):
    if not MANAGER or not changes:
        return
    with MANAGER.guard:
        previous = MANAGER.runtime.get(group)
        defaults = dict(previous) if isinstance(previous, dict) else {}
        defaults.update(changes)
        if defaults != previous:
            runtime = {**MANAGER.runtime, group:defaults}
            atomic_json(MANAGER.runtime_file, runtime)
            MANAGER.runtime = runtime


def preserve_input(name,raw,category="inputs"):
    ctx=current()
    return ctx.keep_input(name,raw,category) if ctx and ctx.id else ""
