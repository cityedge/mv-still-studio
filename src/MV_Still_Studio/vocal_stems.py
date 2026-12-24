"""Whole-song Demucs separation and portable, content-addressed LTX guide audio."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import wave

import install_demucs as runtime
import media
import project_store


# Only the start and outcome belong in the project DB. Progress ticks must not
# increment project revisions or run edit tracking on every Demucs segment.
_live = {}
_lock = threading.Lock()
_percent = re.compile(rb"(\d{1,3})%\|[^\r\n|]*\|[^\r\n]*?seconds")


def init(c):
    c.execute("CREATE TABLE IF NOT EXISTS vocal_stems(pid TEXT, audio TEXT, status TEXT, stem TEXT, detail TEXT, PRIMARY KEY(pid,audio))")
    c.execute("UPDATE vocal_stems SET status='failed',detail='中断しました。再試行できます / Interrupted; retry separation' WHERE status='running'")
    if "use_vocals" not in {r[1] for r in c.execute("PRAGMA table_info(cuts)")}:
        c.execute("ALTER TABLE cuts ADD COLUMN use_vocals INTEGER NOT NULL DEFAULT 0")


def selected(row):
    return "use_vocals" in row.keys() and bool(row["use_vocals"])


def guide_changed(snapshot, use_vocals, state):
    previous = snapshot.get("vocal_stem", "")
    return bool(previous) != use_vocals or (use_vocals and previous != state["stem"])


def stem_path(root, name):
    if not isinstance(name,str) or not re.fullmatch(r"vocals-[0-9a-f]{64}\.wav",name):
        raise ValueError("分離ボーカルの記録を確認してください / Invalid vocal stem")
    return root/("generated/stems/"+name)


def status(c, pid, audio, root):
    row = None
    if audio and c.execute("SELECT 1 FROM sqlite_master WHERE name='vocal_stems'").fetchone():
        row = c.execute("SELECT status,stem,detail FROM vocal_stems WHERE pid=? AND audio=?", (pid,audio)).fetchone()
    state, stem, detail = tuple(row) if row else ("none","","")
    if state == "done" and not stem_path(root,stem).is_file():
        state, detail = "missing", "分離WAVがありません。再作成してください / Vocal WAV is missing; separate again"
    result = {"status":state, "stem":stem if state=="done" else "", "detail":detail,
              "installed":runtime.installed(), "audio":audio}
    if state=="running":
        with _lock:
            result["progress"] = _live.get((Path(root),pid,audio))
    return result


def require_stem(state, cid):
    if not state["stem"]:
        raise ValueError(cid+"：ツールで現在の原曲のボーカルを分離するか、シーンのLTX設定で「原曲」を選んでください / Separate the current song or select Original mix")
    return state["stem"]


def _run_demucs(args, report):
    # tqdm rewrites one line with CR. Consume each update as it arrives, even
    # when the next newline is minutes away. Ignore unrelated byte progress.
    tail = b""
    last = -1
    with subprocess.Popen(args,env=runtime.environment(),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as process:
        while chunk := process.stdout.read1(4096):
            tail = (tail+chunk)[-8192:]
            for value in _percent.findall(tail):
                if last < int(value) <= 100:
                    last = int(value)
                    report("separate",last)
    if process.returncode:
        lines = [line for line in tail.splitlines() if not _percent.search(line)]
        detail = b"\n".join(lines).decode("utf-8",errors="replace").strip()[-1500:]
        raise ValueError(f"Demucs ({process.returncode}) · {detail}")


def separate(master, root, report):
    target = root/"generated/stems"
    target.mkdir(parents=True,exist_ok=True)
    # Work outside the visible assets tree. Only a validated, full-length WAV is published.
    with tempfile.TemporaryDirectory(dir=root/"jobs",prefix="demucs-") as tmp:
        work = Path(tmp)
        args = [str(runtime.PYTHON), "-u", "-m", "demucs.separate", "-n", "htdemucs", "--two-stems", "vocals",
                "--float32", "-d", "cpu", "-o", str(work), str(master)]
        _run_demucs(args,report)
        report("normalize")
        normalized = work/"normalized.wav"
        media.normalize(work/"htdemucs"/master.stem/"vocals.wav",normalized)
        report("verify")
        with wave.open(str(master),"rb") as original, wave.open(str(normalized),"rb") as vocals:
            samples = original.getnframes()
            if original.getframerate()!=vocals.getframerate() or abs(samples-vocals.getnframes())>96:
                raise ValueError("分離ボーカルと原曲の長さが一致しません / Vocal and mix durations differ")
            aligned = work/"aligned.wav"
            with wave.open(str(aligned),"wb") as output:
                media.write_pcm_window(vocals,output,0,samples)
        name = "vocals-"+project_store.digest(aligned)+".wav"
        os.replace(aligned,stem_path(root,name))
        return name


def start(s, pid, expected_audio):
    import motion
    with s.db() as c:
        _,audio,_ = motion.project(c,s.project(c,pid))
        if not audio or audio != expected_audio:
            raise ValueError("原曲を確認してください / Check the current project song")
        state = status(c,pid,audio,s.DATA)
        if state["status"] in ("running","done"):
            return state
        if not state["installed"]:
            raise ValueError("先に Install_Demucs.cmd を実行してください / Run Install_Demucs.cmd first")
        master = s.DATA/"audio"/audio
        if not master.is_file():
            raise ValueError("原曲が見つかりません / Project song is missing")
        c.execute("INSERT OR REPLACE INTO vocal_stems VALUES(?,?,'running','','')",(pid,audio))

    key = (Path(s.DATA),pid,audio)
    started = time.time()

    def report(phase,percent=None):
        with _lock:
            _live[key] = {"phase":phase,"percent":percent,"started_at":started}

    def run():
        try:
            name = separate(master,s.DATA,report)
            result = ("done",name,"")
        except Exception as exc:
            result = ("failed","",str(exc))
        finally:
            with _lock:
                _live.pop(key,None)
        with s.db() as c:
            c.execute("UPDATE vocal_stems SET status=?,stem=?,detail=? WHERE pid=? AND audio=?",(*result,pid,audio))

    try:
        report("prepare")
        s.background(run)
    except Exception as exc:
        with _lock:
            _live.pop(key,None)
        with s.db() as c:
            c.execute("UPDATE vocal_stems SET status='failed',detail=? WHERE pid=? AND audio=?",(str(exc),pid,audio))
        raise
    with s.db(read_only=True) as c:
        return status(c,pid,audio,s.DATA)
