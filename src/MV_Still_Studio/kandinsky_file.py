"""Bounded uploads and independently recoverable frame ranges for a finished MV."""
import hashlib
import json
import shutil
import subprocess
import time
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from urllib.error import HTTPError

import kandinsky_sr
import efrlfn_sr
import media
import upscale_stream
from project_store import digest


# 96 core frames plus 12 on each side fit in the model's 121-frame window.
CORE = 96
CONTEXT = 12
UPLOAD_BYTES = 90 * 1024**2
BLEND = 8


@dataclass(frozen=True)
class Segment:
    path: Path
    start: int
    stop: int
    first: int   # source frame at the start of the cached prediction
    last: int    # exclusive, includes right context

    def trim(self, start, stop):
        return f"trim=start_frame={start-self.first}:end_frame={stop-self.first},settb=1/24,setpts=N"


def assemble(segments, source, work, spec, mode, report, cancelled):
    w,h = spec["size"]
    scale = upscale_stream.delivery_filter(spec) + ",format=yuv420p"
    target = work/"result.mp4"
    audio_input,audio_args,codec = upscale_stream.audio_options(source,mode,spec.get("audio_kbps",256))
    prefix = ["ffmpeg","-hide_banner","-loglevel","error","-y"]
    def close_encoder(encoder):
        upscale_stream.close_process(encoder)
        with suppress(OSError):
            encoder.stdin.close()
    with ExitStack() as stack:
        log = stack.enter_context((work/"assemble.log").open("wb"))
        encoder = upscale_stream.start([*prefix,"-f","rawvideo","-pixel_format","yuv420p",
            "-video_size",f"{w}x{h}","-framerate",spec["fps"],"-i","pipe:0",*audio_input,
            "-map","0:v:0","-vf","setsar=1",*media.delivery_args(spec["fps"],size=(w,h),quality=spec.get("quality")),*audio_args,
            "-movflags","+faststart",target],stdin=subprocess.PIPE,stderr=log)
        stack.callback(close_encoder,encoder)
        previous = None
        for index,part in enumerate(segments,1):
            upscale_stream.check_cancel(cancelled)
            report(f"{index}/{len(segments)} · 作品サイズで結合 / Assembling · {part.start+1}–{part.stop}/{spec['input']['frames']}")
            args = ["-i",part.path]
            graph = "[0:v]" + part.trim(part.start,part.stop)
            overlap = min(BLEND,previous.last-part.start,part.stop-part.start) if previous else 0
            if overlap:
                args += ["-i",previous.path]
                # Blend predictions of the SAME source frame, never adjacent instants.
                graph += ("[current];[1:v]" + previous.trim(part.start,part.start+overlap)
                          + f"[old];[current][old]blend=all_expr='A*min(1,N/{overlap})+B*(1-min(1,N/{overlap}))'"
                            ":eof_action=pass")
            graph += "," + scale + "[out]"
            decoder = upscale_stream.start([*prefix,*args,"-filter_complex",graph,"-map","[out]",
                "-fps_mode","passthrough","-f","rawvideo","pipe:1"],stdout=subprocess.PIPE,stderr=log)
            written = 0
            try:
                for block in iter(lambda: decoder.stdout.read(1024**2), b""):
                    upscale_stream.check_cancel(cancelled)
                    encoder.stdin.write(block)
                    written += len(block)
                if decoder.wait() or written != (part.stop-part.start)*w*h*3//2:
                    raise ValueError("区間の結合に失敗 / Segment decode failed: " +
                                     (work/"assemble.log").read_text("utf-8",errors="replace")[-1000:])
            finally:
                upscale_stream.close_process(decoder)
                decoder.stdout.close()
            previous = part
        encoder.stdin.close()
        while encoder.poll() is None:
            upscale_stream.check_cancel(cancelled)
            time.sleep(.2)
        if encoder.returncode:
            raise ValueError("FFmpeg encode failed: "+(work/"assemble.log").read_text("utf-8",errors="replace")[-1000:])
    return target,codec


def segmented(source, work, cache, settings, spec, report, cancelled):
    total = spec["input"]["frames"]
    ef = spec["model"] == efrlfn_sr.MODEL
    if ef:
        models = efrlfn_sr.installed_models(settings["server"], custom_quality=bool(spec.get("quality")),
                                            require_contain=spec.get("framing")=="contain")
        # No temporal context or blending. Cache final video, keyed by output size.
        key = [1, spec["model"], CORE, spec["size"], spec["fps"], spec["contract"],
               settings["source_sha256"], models]
        if spec.get("quality"):
            key.append(spec["quality"])
        if spec.get("framing")=="contain":
            key.append("contain")
    else:
        models = kandinsky_sr.installed_models(settings["server"])
        key = [2, CORE, CONTEXT, settings["source_sha256"], spec["fps"], spec["scale"], models]
    identity = json.dumps(key, sort_keys=True).encode()
    folder = cache / hashlib.sha256(identity).hexdigest()
    folder.mkdir(parents=True, exist_ok=True)
    completed = []
    reused = 0
    # Every persisted binary subdivision replaces one leaf with two, including on resume.
    segment_count = (total+CORE-1)//CORE + sum(1 for _ in folder.glob("*.split"))
    fps = Fraction(spec["fps"]) if ef else min(Fraction(spec["fps"]), 24)

    def save_range(start, stop):
        nonlocal reused
        upscale_stream.check_cancel(cancelled)
        label = f"{len(completed)+1}/{segment_count} · 区間 / Frames {start+1}–{stop} / {total} · "
        stem = f"{start:08d}-{stop:08d}"
        piece = folder / (stem + ".mp4")
        guard = 0 if ef else min(CONTEXT, stop-start-1)
        first, last = max(0,start-guard), min(total,stop+guard)
        segment = Segment(piece,start,stop,first,last)
        receipt = piece.with_suffix(".sha256")
        split = piece.with_suffix(".split")
        if receipt.is_file() and piece.is_file() and receipt.read_bytes() == digest(piece).encode():
            report(label + "保存済み / Restored")
            completed.append(segment)
            reused += 1
            return

        def subdivide():
            nonlocal segment_count
            if stop-start <= 1:
                raise ValueError("1コマでも転送上限を超えます / One frame exceeds the upload limit")
            if not split.exists():
                split.touch()
                segment_count += 1
            mid = start + (stop-start)//2
            save_range(start, mid)
            save_range(mid, stop)

        if split.exists():
            subdivide()
            return
        # Small fallback ranges progressively reduce their context, too.
        direct = source.suffix.lower()==".mp4" if ef else Fraction(spec["fps"])<=24
        if start==0 and stop==total and direct and source.stat().st_size<=UPLOAD_BYTES:
            chunk = source
        else:
            chunk = work/"upload.mp4"
            report(label + "入力を準備 / Preparing input")
            # Frame indices remain exact with fractional FPS, B frames and nonzero stream start.
            vf = f"trim=start_frame={first}:end_frame={last},settb={1/Fraction(fps)},setpts=N"
            upscale_stream.run(["ffmpeg","-y","-i",source,"-map","0:v:0","-an","-vf",vf,
                                "-r",str(fps),"-c:v","libx264","-preset","fast","-qp","0",chunk],
                               work,"extract",cancelled)
        if chunk.stat().st_size > UPLOAD_BYTES:
            subdivide()
            return
        try:
            def progress(msg):
                report(label+msg)
            if ef:
                native,_ = efrlfn_sr.infer(settings["server"], chunk, digest(chunk), spec,
                                           last-first, work, progress, cancelled)
            else:
                native,_ = kandinsky_sr.infer(settings["server"], models, chunk, digest(chunk),
                                             spec["scale"], last-first, work, progress, cancelled)
        except ValueError as exc:
            if not isinstance(exc.__cause__, HTTPError) or exc.__cause__.code != 413:
                raise
            subdivide()
            return
        # infer validated the frame count; publish the compressed native result atomically.
        native.replace(piece)
        tmp = receipt.with_suffix(".tmp")
        tmp.write_bytes(digest(piece).encode())
        tmp.replace(receipt)
        completed.append(segment)

    for start in range(0,total,CORE):
        save_range(start,min(total,start+CORE))
    mode = settings.get("audio_mode","keep")
    join = efrlfn_sr.assemble if ef else assemble
    target,codec = join(completed,source,work,spec,mode,report,cancelled)
    return target, {"segments":len(completed),"restored":reused,"models":models,"scale":spec["scale"],
                    "audio_mode":mode,"audio_codec":codec}


def clear_completed_cache(output):
    # Only the exact, per-job sibling created by this module belongs to the cache.
    cache = output.with_suffix(".parts")
    if cache.is_dir() and cache.resolve().parent == output.parent.resolve() and not cache.is_symlink():
        shutil.rmtree(cache, ignore_errors=True)
