"""Bounded-frame processing: decode once, upscale batches, encode continuously."""
import atexit
import contextlib
import json
import shutil
import struct
import subprocess
import time
import zlib

import media
import diagnostics

BATCH_FRAMES=48
_children=set()


class Cancelled(Exception):
    pass


def check_cancel(cancelled):
    if cancelled():
        raise Cancelled("中止しました / Cancelled")


def close_process(process):
    if process.poll() is None:
        process.kill()
    process.wait()
    _children.discard(process)


@atexit.register
def close_children():
    for process in tuple(_children):
        close_process(process)


def start(args,**kwargs):
    process=subprocess.Popen(list(map(str,args)),stdin=kwargs.pop("stdin",subprocess.DEVNULL),
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),**kwargs)
    _children.add(process)
    return process


def run(args,work,name,cancelled,progress=lambda:None,cwd=None):
    started=time.monotonic()
    diagnostics.record("event","process_start",process=name,args=list(map(str,args)))
    path=work/(name+".log")
    with path.open("wb") as log:
        process=start(args,cwd=cwd,stdout=log,stderr=log)
        try:
            while process.poll() is None:
                check_cancel(cancelled);progress();time.sleep(.2)
            if process.returncode:
                raise ValueError(name+" · "+path.read_text("utf-8",errors="replace")[-1500:])
        finally:
            close_process(process)
            diagnostics.record("artifact",path,name)
            diagnostics.record("event","process_end",process=name,returncode=process.returncode,
                               duration_ms=round((time.monotonic()-started)*1000))


def png_rgb(path,data,w,h):
    """Lossless RGB24 PNG writing using stdlib, avoiding a new Pillow dependency."""
    def chunk(kind,payload):
        return struct.pack(">I",len(payload))+kind+payload+struct.pack(">I",zlib.crc32(kind+payload))
    stride=w*3
    rows=b"".join(b"\0"+data[y*stride:(y+1)*stride] for y in range(h))
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+
                     chunk(b"IDAT",zlib.compress(rows,1))+chunk(b"IEND",b""))


def read_frame(stream,length,cancelled):
    parts=[];remaining=length
    while remaining:
        check_cancel(cancelled)
        data=stream.read(min(remaining,1024*1024))
        if not data:
            break
        parts.append(data);remaining-=len(data)
    if remaining and remaining!=length:
        raise ValueError("不完全な映像フレーム / Incomplete decoded frame")
    return b"".join(parts)


def delivery_filter(spec):
    """Frame the native SR output once, immediately before the delivery encode."""
    tw,th=spec["size"]
    cw,ch=spec["content_size"]
    scale=f"scale={cw}:{ch}:flags=lanczos:out_color_matrix=bt709:out_range=tv"
    if spec.get("framing")=="cover":
        # Crop at native resolution. Even portrait-to-landscape never needs a huge intermediate.
        return (f"crop=w='min(iw,round(ih*{tw}/{th}))':h='min(ih,round(iw*{th}/{tw}))':"
                f"x='(iw-ow)/2':y='(ih-oh)/2':exact=1,{scale},setsar=1")
    return f"{scale},pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2,setsar=1"


def process(source,work,exe,spec,tile,audio_mode,report,cancelled):
    if audio_mode not in ("keep","none","aac","copy"):
        raise ValueError("Unknown audio mode")
    ffmpeg=shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("Install FFmpeg on PATH")
    prefix=[ffmpeg,"-hide_banner","-v","error","-nostdin","-y"]
    w,h=spec["input"]["width"],spec["input"]["height"]
    total=spec["input"]["frames"];fps=spec["fps"]
    batch_size=min(BATCH_FRAMES,max(1,(384*1024**2)//(w*h*spec["scale"]**2*3)))
    frames,out=work/"frames",work/"enhanced"
    frames.mkdir();out.mkdir()
    timings={"extract":0,"upscale":0,"encode":0}
    started=time.monotonic();completed=0;batches=0;encoder=None
    decoder_log=(work/"decode.log").open("wb")
    encoder_log=(work/"encode.log").open("wb")
    decoder=start([*prefix,"-noautorotate","-i",source,"-map","0:v:0","-an","-fps_mode","passthrough",
                   "-pix_fmt","rgb24","-f","rawvideo","pipe:1"],stdout=subprocess.PIPE,stderr=decoder_log)
    try:
        tw,th=spec["size"]
        vf=delivery_filter(spec)
        encoded=work/"video.mp4"
        # One continuous encoder avoids B-frame decode-delay changes at tiny tails.
        encoder=start([*prefix,"-f","image2pipe","-framerate",fps,"-c:v","png","-i","pipe:0",
                       "-an","-vf",vf,*media.delivery_args(fps,size=(tw,th),quality=spec.get("quality")),encoded],
                      stdin=subprocess.PIPE,stdout=encoder_log,stderr=encoder_log)
        while completed<total:
            tick=time.monotonic();count=min(batch_size,total-completed)
            report(f"フレームを抽出 / Extracting · {completed}/{total}")
            for i in range(count):
                frame=read_frame(decoder.stdout,w*h*3,cancelled)
                if not frame:
                    raise ValueError("映像のフレーム数が不足 / Missing decoded frames")
                png_rgb(frames/f"{i+1:08d}.png",frame,w,h)
            timings["extract"]+=time.monotonic()-tick
            tick=time.monotonic()
            run([exe,"-i",frames,"-o",out,"-n",spec["model"],"-s",spec["scale"],
                 "-m",exe.parent/"models","-g",0,"-t",tile,"-j","2:2:2","-f","png"],work,"engine",cancelled,
                lambda:report(f"超解像 / Upscaling · {completed+len(list(out.glob('*.png')))}/{total}"),exe.parent)
            timings["upscale"]+=time.monotonic()-tick
            if len(list(out.glob("*.png")))!=count:
                raise ValueError("超解像フレーム数が不一致 / Upscaled frame count differs")
            tick=time.monotonic()
            report(f"映像を保存 / Encoding · {completed+count}/{total}")
            for path in sorted(out.glob("*.png")):
                with path.open("rb") as png:
                    for data in iter(lambda:png.read(1024*1024),b""):
                        check_cancel(cancelled)
                        encoder.stdin.write(data)
            encoder.stdin.flush();batches+=1
            timings["encode"]+=time.monotonic()-tick
            # Only files created inside this private TemporaryDirectory are removed.
            for folder in (frames,out):
                for path in folder.glob("*.png"):
                    path.unlink()
            completed+=count
        if read_frame(decoder.stdout,w*h*3,cancelled):
            raise ValueError("映像のフレーム数が増加 / Unexpected extra decoded frames")
        if decoder.wait()!=0:
            raise ValueError("FFmpeg decode failed")
        tick=time.monotonic();encoder.stdin.close()
        while encoder.poll() is None:
            check_cancel(cancelled);time.sleep(.2)
        if encoder.returncode:
            raise ValueError("FFmpeg encode failed: "+(work/"encode.log").read_text("utf-8",errors="replace")[-1500:])
        timings["encode"]+=time.monotonic()-tick
    finally:
        decoder.stdout.close();close_process(decoder);decoder_log.close()
        if encoder is not None:
            close_process(encoder)
            if not encoder.stdin.closed:
                with contextlib.suppress(OSError):
                    encoder.stdin.close()
        encoder_log.close()
        diagnostics.record("artifact",work/"decode.log","decode")
        diagnostics.record("artifact",work/"encode.log","encode")
    check_cancel(cancelled)
    report("映像を無再圧縮で結合・音声を処理 / Joining video and muxing audio")
    tick=time.monotonic()
    audio_input,audio_args,codec=audio_options(source,audio_mode,spec.get("audio_kbps",256))
    target=work/"result.mp4"
    run([*prefix,"-i",encoded,*audio_input,"-map","0:v:0",
         "-c:v","copy",*audio_args,"-movflags","+faststart",target],work,"mux",cancelled)
    timings["mux"]=time.monotonic()-tick;timings["total"]=time.monotonic()-started
    return target,{"timings_seconds":timings,"audio_codec":codec,"audio_mode":audio_mode,
                   "batch_frames":batch_size,"chunks":batches,"join_encoding":"copy"}


def audio_options(source,audio_mode,kbps=256):
    """Return the optional second FFmpeg input, mux options and selected audio codec."""
    if audio_mode=="none":
        return [],["-an"],"none"
    probe=json.loads(media.run("ffprobe",["-show_entries","stream=codec_type,codec_name,start_time:format=start_time",
                                         "-of","json",source]))
    streams=probe["streams"]
    audio=next((s for s in streams if s["codec_type"]=="audio"),None)
    if not audio:
        if audio_mode in ("copy","aac"):
            raise ValueError("音声がありません。「映像のみ」を選択してください / No audio track. Choose video only.")
        return [],["-an"],"none"
    compatible=audio["codec_name"] in media.COPY_AUDIO
    if audio_mode=="copy" and not compatible:
        raise ValueError("この音声はコピーできません。AACを選択してください / Cannot copy this track. Choose AAC.")
    codec="copy" if compatible and audio_mode!="aac" else "aac"
    audio_input=["-i",source]
    audio_args=["-map","1:a:0","-c:a",codec]
    if codec=="aac":
        audio_args += ["-b:a",f"{media.audio_bitrate(kbps)}k"]
    video=next(s for s in streams if s["codec_type"]=="video")
    container_start=probe.get("format",{}).get("start_time")
    if "start_time" in video and container_start is not None:
        delay=float(video["start_time"])-float(container_start)
        if delay>0:
            # The new video starts at zero. Delay it at mux time while cancelling
            # that same delay on the original audio, which FFmpeg already rebased.
            audio_input=["-itsoffset",f"{-delay:.6f}",*audio_input]
            audio_args+=["-output_ts_offset",f"{delay:.6f}"]
    return audio_input,audio_args,codec
