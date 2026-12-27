"""Interpolate a cut-in or an alternative final clip on the project frame grid."""
import json
from pathlib import Path
import tempfile
import time

import boundary_timing
import external_media
import media
import postprocess
import timeline
import upscale_stream
import video_format

CANCEL = "中止しています / Cancelling"


def source_path(s, c, pid, source):
    job = source["job"]
    if source["kind"] == "upscale":
        row = c.execute("SELECT cut FROM post_jobs WHERE pid=? AND job=? AND kind='clip' AND status='done'",
                        (pid, job)).fetchone()
        if row:
            return row["cut"], s.DATA/"upscaled"/(job+".mp4")
    elif source["kind"] == "final":
        row = c.execute("SELECT cut,snap FROM clips WHERE pid=? AND job=? AND mode='final' AND status='done'",
                        (pid, job)).fetchone()
        if row:
            return row["cut"], external_media.candidate_path(s.DATA, "videos", job+".mp4", row["snap"])
    raise ValueError("完成動画か超解像動画を選択してください / Select a finished or upscaled video")


def describe(s, c, pid, source):
    cid, path = source_path(s, c, pid, source)
    cut = s.record(c, pid, cid)
    if cut["archived"] or not path.is_file():
        raise ValueError("元動画が見つかりません / Missing source clip")
    fields = json.loads(cut["fields"])
    fps = video_format.read_project(c, pid)[0]["fps"]
    try:
        target = (video_format.frame(fields["cutin_ms"], fps) if "cutin_ms" in fields else
                  video_format.frame(fields["end_ms"], fps) - video_format.frame(fields["start_ms"], fps))
    except (KeyError, TypeError, ValueError):
        target = 0
    size, mtime = external_media.stamp(path)
    return path, dict(cut=cid, fps=fps, target=target, stamp=f"{size}-{mtime}")


def first_half_snapshot(s, c, pid, source, meta):
    import motion
    row = c.execute("SELECT snap,timing_fit FROM clips WHERE pid=? AND job=? AND mode='final' AND status='done'",
                    (pid, source["job"])).fetchone()
    parent = json.loads(row["snap"]) if row else {}
    if ("pass2_seed" not in parent or parent.get("generation_method") == "direct"
            or any(key in parent for key in ("external", "face_repair", "slow"))):
        raise ValueError("2パス完成動画を選択してください / Select a two-pass final clip")
    cfg, audio, _ = video_format.read_project(c, pid)
    fields = json.loads(s.record(c, pid, meta["cut"])["fields"])
    fit = boundary_timing.fit(row, fields, cfg, audio)
    count = parent["b"] - parent["a"]
    if (count != meta["frames"] or parent["config"]["fps"] != cfg["fps"]
            or boundary_timing.insufficient(row) or (not fit and motion.stale(parent, fields, cfg, audio))):
        raise ValueError("元動画の尺・FPS・音源を確認してください / Source timing, FPS or audio changed")
    if count < 3:
        raise ValueError("前半の補間には3コマ以上必要です / Need at least three frames")
    # Keep the source's position on the song, never its unprocessed handles or generation cache.
    snap = {key: parent[key] for key in ("a", "b", "audio", "config", "cutin_ms", "guide_window") if key in parent}
    snap["slow"] = dict(**source, **meta, first_half=True, start=0, end=(count+1)//2, fit=False,
                        quality=postprocess.delivery_settings(c, pid)["quality"])
    return snap, fit


def operation(s, pid, op, body):
    if op in ("slow-cancel", "slow-retry"):
        with s.db() as c:
            row = c.execute("SELECT * FROM clips WHERE pid=? AND job=? AND json_type(snap,'$.slow')='object'",
                            (pid, body["job"])).fetchone()
            if row and op == "slow-cancel" and row["status"] in ("queued", "running"):
                if row["status"] == "queued":
                    c.execute("UPDATE clips SET status='cancelled' WHERE job=?", (row["job"],))
                else:
                    c.execute("UPDATE clips SET detail=? WHERE job=?", (CANCEL, row["job"]))
            elif row and op == "slow-retry" and row["status"] in ("failed", "cancelled"):
                slow = json.loads(row["snap"])["slow"]
                source_path(s, c, pid, slow)
                c.execute("UPDATE clips SET status='queued',detail='',started_at=NULL,created=? WHERE job=?",
                          (time.time_ns(), row["job"]))
            else:
                raise ValueError("処理状況が変わりました / Job status changed")
        s.EVENT.set()
        return {}

    source = dict(job=body.get("job"), kind=body.get("kind"))
    if op == "slow-half" and source["kind"] != "final":
        raise ValueError("2パス完成動画を選択してください / Select a two-pass final clip")
    with s.db(read_only=True) as c:
        path, base = describe(s, c, pid, source)
    info = media.video_info(path)
    fps = base["fps"]
    frames = round(info["duration"] * fps)
    width, height = media.display_size(info)
    if info.get("color_transfer") in ("smpte2084","arib-std-b67"):
        raise ValueError("SDR動画を使用してください / HDR is not supported, use SDR footage")
    if frames < 2 or min(width, height) < 32:
        raise ValueError("補間には2コマ以上、縦横32px以上が必要です / Need at least two frames and 32×32 pixels")
    meta = dict(**base, frames=frames, size=[width + width%2, height + height%2])
    if op == "slow-info":
        return meta
    if op == "slow-half":
        job = s.uid()
        with s.db() as c:
            if describe(s, c, pid, source) != (path, base):
                raise ValueError("素材か尺が変更されました / Source or timing changed")
            snap, fit = first_half_snapshot(s, c, pid, source, meta)
            c.execute("INSERT INTO clips(pid,cut,job,mode,status,snap,created,timing_fit) VALUES(?,?,?,'final','queued',?,?,?)",
                      (pid, base["cut"], job, s.dump(snap), time.time_ns(), s.dump(fit) if fit else None))
        s.EVENT.set()
        return dict(id=base["cut"], job=job)
    if body.get("info") != meta:
        raise ValueError("素材か尺が変更されました。開き直してください / Source or timing changed, reopen the clip")
    start, end, fit = body.get("start"), body.get("end"), body.get("fit", False)
    if (type(fit) is not bool or type(start) is not int or type(end) is not int
            or not 0 <= start < end <= frames or end-start < 2
            or (fit and end-start != (base["target"]+1)//2)):
        raise ValueError("使用区間を確認してください / Invalid source range")
    count = base["target"] if fit else 2*(end-start)
    duration = round(count*1000/fps)
    job = s.uid()

    def enqueue(c, cid):
        if describe(s, c, pid, source) != (path, base):
            raise ValueError("素材か尺が変更されました / Source or timing changed")
        slow = dict(**source, **meta, start=start, end=end, fit=fit,
                    quality=postprocess.delivery_settings(c, pid)["quality"])
        snap = dict(slow=slow, cutin_ms=duration, a=0, b=count, audio="", config=dict(fps=fps))
        c.execute("INSERT INTO clips(pid,cut,job,mode,status,snap,created) VALUES(?,?,?,'final','queued',?,?)",
                  (pid, cid, job, s.dump(snap), time.time_ns()))

    result = timeline.save_cutin(s, pid, dict(duration_ms=duration, name=body.get("name", ""),
                                             upgrade=body.get("upgrade"), mode="t2v"), on_create=enqueue)
    s.EVENT.set()
    return dict(result, job=job)


def video_filter(slow, count):
    fps, start, end = slow["fps"], slow["start"], slow["end"]
    w, h = slow["size"]
    # Decode a little context on both sides. The first frame after OUT is
    # used only to interpolate the half-step just before the cut.
    left = max(0, start-2)
    skip = 2*(start-left)
    return (f"setpts=PTS-STARTPTS,fps={fps}:round=near,trim=start_frame={left}:end_frame={end+2},"
            f"scale={w}:{h},setsar=1,format=yuv420p,tpad=stop_mode=clone:stop=4,settb=1/{fps},setpts=2*N,"
            f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:me=epzs:mb_size=16:vsbmc=1:scd=none,"
            f"trim=start_frame={skip}:end_frame={skip+count},setpts=N")


def render(s, row):
    started = time.monotonic()
    job, pid = row["job"], row["pid"]
    snap = json.loads(row["snap"])
    slow, count = snap["slow"], snap["b"] - snap["a"]
    fps = slow["fps"]
    with s.db(read_only=True) as c:
        _, path = source_path(s, c, pid, slow)
    output = s.DATA/"videos"/(job+".mp4")

    def check_source():
        if not path.is_file() or "{}-{}".format(*external_media.stamp(path)) != slow["stamp"]:
            raise ValueError("元動画が変更されました。元動画から作り直してください / Source changed, create a new clip")

    def cancelled():
        with s.db(read_only=True) as c:
            return c.execute("SELECT detail FROM clips WHERE job=?", (job,)).fetchone()[0] == CANCEL

    check_source()
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        work = Path(folder)
        progress = work/"progress.txt"
        temp = work/"slow.mp4"
        last = -1

        def report():
            nonlocal last
            done = 0
            if progress.exists():
                for line in reversed(progress.read_text("utf-8").splitlines()):
                    if line.startswith("frame=") and line[6:].strip().isdigit():
                        done = min(count, int(line[6:]))
                        break
            if done != last:
                last = done
                with s.db() as c:
                    c.execute("UPDATE clips SET detail=? WHERE job=? AND detail!=?",
                              (f"コマ補間中 / Interpolating · {done}/{count}", job, CANCEL))

        # Same-scene previews keep the original song segment at normal speed.
        audio = ["-map", "0:a:0?", "-c:a", "copy"] if slow.get("first_half") else ["-an"]
        args = ["ffmpeg", "-hide_banner", "-v", "error", "-nostats", "-progress", progress,
                "-i", path, "-map", "0:v:0", *audio, "-vf", video_filter(slow, count),
                *media.delivery_args(fps, size=slow["size"], quality=slow["quality"]), "-movflags", "+faststart", temp]
        upscale_stream.run(args, work, "slow", cancelled, report)
        check_source()
        if media.inspect_clip(temp) != (*slow["size"], count):
            raise ValueError("補間後の尺または寸法が違います / Unexpected interpolated length or size")
        created = []
        with s.db(created_files=created) as c:
            if not c.execute("UPDATE clips SET status='done',detail='',elapsed_ms=? WHERE job=? AND detail!=?",
                             (round((time.monotonic()-started)*1000), job, CANCEL)).rowcount:
                raise upscale_stream.Cancelled("中止しました / Cancelled")
            temp.replace(output)
            created.append(output)
            if not slow.get("first_half"):
                c.execute("UPDATE cuts SET final_pick=? WHERE pid=? AND id=? AND COALESCE(final_pick,'')=''",
                          (job, pid, row["cut"]))
