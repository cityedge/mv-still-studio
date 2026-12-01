"""Whole-song Demucs separation and portable, content-addressed LTX guide audio."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import wave

import install_demucs as runtime
import media
import project_store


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
    return {"status":state, "stem":stem if state=="done" else "", "detail":detail,
            "installed":runtime.installed(), "audio":audio}


def require_stem(state, cid):
    if not state["stem"]:
        raise ValueError(cid+"：ツールで現在の原曲のボーカルを分離するか、シーンのLTX設定で「原曲」を選んでください / Separate the current song or select Original mix")
    return state["stem"]


def separate(master, root):
    target = root/"generated/stems"
    target.mkdir(parents=True,exist_ok=True)
    # Work outside the visible assets tree. Only a validated, full-length WAV is published.
    with tempfile.TemporaryDirectory(dir=root/"jobs",prefix="demucs-") as tmp:
        work = Path(tmp)
        args = [str(runtime.PYTHON), "-m", "demucs.separate", "-n", "htdemucs", "--two-stems", "vocals",
                "--float32", "-d", "cpu", "-o", str(work), str(master)]
        log = work/"separation.log"
        with log.open("wb") as output:
            result = subprocess.run(args,env=runtime.environment(),stdout=output,stderr=subprocess.STDOUT,
                                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode:
            raise ValueError("Demucs · "+log.read_text("utf-8",errors="replace").strip()[-1500:])
        normalized = work/"normalized.wav"
        media.normalize(work/"htdemucs"/master.stem/"vocals.wav",normalized)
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

    def run():
        try:
            name = separate(master,s.DATA)
            result = ("done",name,"")
        except Exception as exc:
            result = ("failed","",str(exc))
        with s.db() as c:
            c.execute("UPDATE vocal_stems SET status=?,stem=?,detail=? WHERE pid=? AND audio=?",(*result,pid,audio))

    try:
        s.background(run)
    except Exception as exc:
        with s.db() as c:
            c.execute("UPDATE vocal_stems SET status='failed',detail=? WHERE pid=? AND audio=?",(str(exc),pid,audio))
        raise
    return {**state,"status":"running","detail":""}
