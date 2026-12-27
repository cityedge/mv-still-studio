"""Frame-accurate review and final export, using one continuous master track."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import wave
import zipfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from fractions import Fraction
from functools import lru_cache, partial
from pathlib import Path
import gpu_color
import retro_export
import scene_color
from sr_delivery import delivery_args


class ExportCancelled(Exception):
    pass


class ShaderError(ValueError):
    """An FFmpeg GPU job failed, possibly after emitting ungraded frames."""


class ExportProcesses:
    """Only the file writers owned by one export, including both render workers."""
    def __init__(self):
        self.lock = threading.Lock()
        self.children = set()
        self.stopped = False

    def check(self):
        if self.stopped:
            raise ExportCancelled

    def attach(self, child):
        with self.lock:
            self.check()  # cancellation may have raced with Popen
            self.children.add(child)

    def detach(self, child):
        with self.lock:
            self.children.discard(child)

    def stop(self):
        with self.lock:
            self.stopped = True
            for child in self.children:
                if child.poll() is None:
                    child.kill()


def run(tool,args,*,on_frame=None,processes=None,timeout=None):
    exe = shutil.which(tool)
    if not exe:
        raise ValueError(tool+" がPATHに必要です / Install FFmpeg and ffprobe on PATH")
    retro = "vulkan=retro" in args
    def failed(log):
        detail = log.decode("utf-8","replace").strip()
        if retro:
            raise ShaderError(retro_export.REQUIREMENTS+"\n"+(detail[:500]+"\n…\n"+detail[-500:] if len(detail)>1050 else detail))
        raise ValueError(tool+" · "+detail[-1500:])
    if processes is not None and timeout is not None and on_frame is None:
        # A short, cancellable GPU probe. Stdout is the actual pixel data.
        processes.check()
        with subprocess.Popen([exe,"-hide_banner","-v","error",*map(str,args)],stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as child:
            try:
                processes.attach(child)
                raw,log=child.communicate(timeout=timeout)
                processes.check()
                if child.returncode or (retro and log):
                    failed(log)
                return raw
            finally:
                processes.detach(child)
                if child.poll() is None:
                    child.kill()
    if on_frame is not None or processes is not None:
        # Only file-output FFmpeg commands opt in. Keep stderr separate so even
        # verbose diagnostics cannot block the progress pipe.
        command=[exe,"-hide_banner","-v","error","-nostats","-progress","pipe:1",*map(str,args)]
        if processes:
            processes.check()
        with tempfile.TemporaryFile() as errors, subprocess.Popen(command,stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,stderr=errors,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as child:
            try:
                if processes:
                    processes.attach(child)
                for line in child.stdout:
                    if on_frame and line.startswith(b"frame=") and line[6:].strip().isdigit():
                        on_frame(int(line[6:]))
                code=child.wait()
                if processes:
                    processes.check()
                # libplacebo can disable a failed hook and still exit 0.
                # At -v error, never accept such a render as a finished MV.
                if code or (retro and errors.tell()):
                    errors.seek(max(0,errors.tell()-6000))
                    failed(errors.read())
            finally:
                if processes:
                    processes.detach(child)
                if child.poll() is None:
                    child.kill()
        return b""
    p = subprocess.run([exe,"-hide_banner","-v","error",*map(str,args)],stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
    if p.returncode or (retro and p.stderr):
        failed(p.stderr)
    return p.stdout


def check_retro(recipe, root):
    """Preflight the selected shader and 16-bit upload path, without reading footage."""
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        effect = retro_export.grade(Path(tmp),recipe,96,64)
        try:
            run("ffmpeg", [*retro_export.DEVICE,"-f","lavfi","-i","color=gray:s=96x64:r=24",
                           "-vf","format=gbrp16le,"+effect,"-frames:v",1,"-f","null","-"],timeout=20)
        except subprocess.TimeoutExpired as exc:
            raise ValueError(retro_export.REQUIREMENTS+" · GPU確認タイムアウト / Probe timed out") from exc


_thumbnail_slots = threading.BoundedSemaphore(2)


def first_frame_thumbnail(path):
    stat = path.stat()
    with _thumbnail_slots:
        return _decode_thumbnail(path, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=128)
def _decode_thumbnail(path, mtime_ns, size):
    # The file stamp invalidates cached JPEGs when an imported original changes.
    # A candidate file already starts at the first displayed frame (padding is trimmed).
    scale = "scale=w='max(1,min(400,240*dar))':h='max(1,min(240,400/dar))',setsar=1"
    jpeg = run("ffmpeg", ["-threads", "1", "-i", path, "-map", "0:v:0", "-frames:v", "1",
                         "-vf", scale, "-threads", "1", "-c:v", "mjpeg", "-q:v", "4",
                         "-f", "image2pipe", "pipe:1"])
    if not jpeg:
        raise ValueError("先頭フレームを取得できません / No first frame was decoded")
    return jpeg


COPY_AUDIO = ("aac","mp3","alac")


def audio_bitrate(value):
    if type(value) is not int or value not in (128,192,256,320):
        raise ValueError("AACは128・192・256・320 kbpsから選択 / Invalid AAC bitrate")
    return value


def check_song_copy(path, master):
    streams=json.loads(run("ffprobe",["-select_streams","a:0","-show_entries",
        "stream=codec_name,start_time,duration","-of","json",path]))["streams"]
    if not streams or streams[0]["codec_name"] not in COPY_AUDIO:
        raise ValueError("原音源コピーはAAC・MP3・ALACに対応します。AAC変換を選択してください / Choose AAC encoding for this source")
    audio=streams[0]
    # MP3 priming and AAC padding can account for about one audio frame.
    if abs(float(audio.get("start_time",0)))>.05 or (Path(path).suffix.lower()!=".aac" and "duration" in audio and
            abs(float(audio["duration"])-duration(master))>.06):
        raise ValueError("原音源の先頭または尺が一致しません。AAC変換を選択してください / Song timing differs. Choose AAC encoding.")


def normalize(src,dst):
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        wav = Path(tmp)/"master.wav"
        run("ffmpeg",["-y","-i",src,"-map","0:a:0","-vn","-ar",48000,"-ac",2,"-c:a","pcm_s16le",wav])
        with wave.open(str(wav),"rb") as f:
            if f.getnframes()<1:
                raise ValueError("Empty audio")
        os.replace(wav,dst)


def duration(path):
    with wave.open(str(path),"rb") as f:
        return f.getnframes()/f.getframerate()


def preview_waveform(master):
    """Peak envelope of the normalized PCM master, without decoding a song in the browser."""
    try:
        stream = wave.open(str(master), "rb")
    except (EOFError, wave.Error) as error:
        raise ValueError("原曲の波形を取得できません / Invalid audio master") from error
    with stream as src:
        rate, frames = src.getframerate(), src.getnframes()
        if src.getsampwidth() != 2 or not frames:
            raise ValueError("原曲の波形を取得できません / Expected a PCM16 master")
        step = max(1, rate // 100, (frames + 59999) // 60000)
        peaks = []
        for _ in range(0, frames, step):
            samples = memoryview(src.readframes(step)).cast("h")
            if not samples:
                raise ValueError("原曲の波形を取得できません / Truncated audio master")
            peaks.append(max(max(samples), -min(samples)))
    return dict(duration=frames / rate, peaks=peaks, interval=step / rate)


def write_scene_wavs(master, fps, intervals, output):
    """Copy PCM from absolute frame boundaries, preserving adjacent samples."""
    with wave.open(str(master), "rb") as src, zipfile.ZipFile(output, "w") as archive:
        rate = src.getframerate()
        source_length = src.getnframes()
        total_frames = round(Fraction(source_length * fps, rate))
        for filename, start, end in intervals:
            if not 0 <= start < end <= total_frames:
                raise ValueError(filename + " · SRTの区間と原曲の長さを確認 / Invalid interval for this audio and FPS")
            first = round(Fraction(start * rate, fps))
            last = round(Fraction(end * rate, fps))
            with archive.open(filename, "w") as entry, wave.open(entry, "wb") as clip:
                write_pcm_window(src, clip, first, last)


def write_pcm_window(src, dest, first, last):
    """Copy absolute sample boundaries and pad only beyond EOF."""
    channels, width = src.getnchannels(), src.getsampwidth()
    length = src.getnframes()
    src.setpos(min(first, length))
    dest.setparams((channels, width, src.getframerate(), last-first, "NONE", "not compressed"))
    available = max(0, min(last, length) - first)
    while available:
        count = min(65536, available)
        block = src.readframes(count)
        if len(block) != count * channels * width:
            raise ValueError("原曲WAVのデータ不足 / Incomplete audio master")
        dest.writeframesraw(block)
        available -= count
    missing = max(0, last - max(first, length))
    if missing:
        dest.writeframesraw(bytes(missing * channels * width))


def ltx_window(first, last, before, tail):
    before = min(before, first)
    natural = before + last - first + tail
    return before, 1 + 8 * ((natural - 1 + 7) // 8)


def silent_audio(work, length, frames, fps, *, playback_only=False):
    """Match the existing LTX playback and 8n+1 conditioning inputs without reading the song."""
    with wave.open(str(work / "scene.wav"), "wb") as dest:
        dest.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
        dest.writeframes(bytes(4 * round(Fraction(length * 48000, fps))))
    if not playback_only:
        samples = round(Fraction(frames * 44100, fps))
        run("ffmpeg", ["-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                       "-af", f"atrim=end_sample={samples}", "-c:a", "pcm_f32le", work / "conditioning.wav"])


def ltx_audio(master, work, first, last, fps, before, tail, *, guide=None, playback_only=False):
    """Produce a natural playback WAV and audio conditioning on the LTX frame grid."""
    before, frames = ltx_window(first,last,before,tail)
    def sample(frame, rate):
        return round(Fraction(frame * rate, fps))
    with wave.open(str(master), "rb") as src, wave.open(str(work / "scene.wav"), "wb") as dest:
        rate = src.getframerate()
        write_pcm_window(src, dest, sample(first,rate), sample(last,rate))
    if playback_only:
        return before, frames
    with wave.open(str(guide or master), "rb") as src:
        rate = src.getframerate()
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            window = Path(tmp) / "natural.wav"
            with wave.open(str(window), "wb") as dest:
                write_pcm_window(src, dest, sample(first-before,rate), sample(last+tail,rate))
            count = round(Fraction(frames * 44100, fps))
            run("ffmpeg", ["-y", "-i", window, "-af",
                           f"aresample=44100,apad=whole_len={count},atrim=end_sample={count}",
                           "-ac", "2", "-c:a", "pcm_f32le", work / "conditioning.wav"])
    return before, frames



def inspect_clip(path):
    b=run("ffprobe",["-select_streams","v:0","-show_entries","stream=width,height,nb_frames","-of","json",path])
    s=json.loads(b)["streams"][0]
    return int(s["width"]),int(s["height"]),int(s["nb_frames"])


def video_info(path):
    """Inspect stream headers and actual packet timing before a lossless join."""
    data=json.loads(run("ffprobe",["-select_streams","v:0","-show_streams","-show_packets",
        "-show_data_hash","sha256","-show_entries",
        "stream=codec_name,codec_tag_string,profile,level,width,height,pix_fmt,sample_aspect_ratio,time_base,avg_frame_rate,color_range,color_space,color_transfer,color_primaries,extradata_hash:stream_side_data=rotation:packet=pts_time,duration_time,flags",
        "-of","json",path]))
    if not data.get("streams") or not data.get("packets"):
        raise ValueError("映像フレームがありません / No video frames: "+str(path))
    info=data["streams"][0]
    packets=data["packets"]
    try:
        fps=Fraction(info["avg_frame_rate"])
    except (KeyError,ValueError,ZeroDivisionError) as exc:
        raise ValueError("映像のFPSを取得できません / Missing video frame rate") from exc
    if not 0<fps<=120:
        raise ValueError("FPSを確認してください / Invalid frame rate")
    pts=sorted(float(p.get("pts_time","nan")) for p in packets)
    last=max(packets,key=lambda p:float(p.get("pts_time",0)))
    first_pts=pts[0]
    frame_interval=float(1/fps)
    duration=pts[-1]-first_pts+float(last.get("duration_time") or frame_interval)
    info.update(frames=len(packets), fps=str(fps), duration=duration,
                cfr=all(abs((t-first_pts)-i*frame_interval)<.0001 for i,t in enumerate(pts)),
                first_key="K" in packets[0].get("flags",""))
    return info


SIGNATURE_FIELDS=("codec_name","codec_tag_string","profile","level","width","height","pix_fmt",
                  "sample_aspect_ratio","time_base","fps","color_range","color_space","color_transfer",
                  "color_primaries","extradata_hash")


# The MP4 muxer can rewrite the track timescale while copying the H.264 payload.
COPY_FIELDS=tuple(key for key in SIGNATURE_FIELDS if key!="time_base")

def signature(info,fields=SIGNATURE_FIELDS):
    return tuple(info.get(k) for k in fields)


def display_size(info):
    # FFmpeg autorotates on decode. Express the resulting display aspect in square pixels.
    w,h=info["width"],info["height"]
    sar=info.get("sample_aspect_ratio")
    if sar not in (None,"0:1","1:1","N/A"):
        w=max(2,2*round(w*Fraction(sar.replace(":","/"))/2))
    rotation=next((float(s["rotation"]) for s in info.get("side_data_list",[]) if "rotation" in s),0)
    if abs(rotation)%180==90: w,h=h,w
    return w,h


def handle_path(body, side):
    body=Path(body)
    return body.parent/"handles"/f"{body.stem}-{side}.mp4"


def available_handles(body, stored):
    if not stored:return {}
    sides={side:stored[side] for side in ("before","after") if stored.get(side) and handle_path(body,side).is_file()}
    return {**sides,"fps":stored["fps"]} if sides else {}


def fit_video(path, info, frames, fps, fit, work, label, timing=None, *, offset=0, handles=None, processes=None):
    """Map the requested song window to the material available for this candidate."""
    if timing:
        a,t=(round(Fraction(k,timing["fps"])*fps) for k in (timing["origin"][0],timing["target"][0]))
        offset+=t-a
    duration=Fraction(str(info["duration"]))
    source=["-i",path]
    handles=available_handles(path,handles)
    before,after=(handles.get(side,0) for side in ("before","after"))
    if (before and offset<0) or (after and offset+frames>round(duration*fps)):
        rate=handles["fps"]
        # Strip audio so all inputs to the concat demuxer have the same streams.
        body=work/(label+"-body.mp4")
        run("ffmpeg",["-y","-i",path,"-map","0:v:0","-an","-c:v","copy",body],processes=processes)
        parts=[(body,info["frames"])]
        if before:
            parts.insert(0,(handle_path(path,"before"),before))
            if timing and timing["fps"]==rate:
                origin=timing["origin"][0]
                offset+=round(Fraction(origin,rate)*fps)-round(Fraction(origin-before,rate)*fps)
            else:
                offset+=round(Fraction(before,rate)*fps)
        if after:parts.append((handle_path(path,"after"),after))
        manifest=work/(label+"-material.ffconcat")
        lines=[]
        for piece,count in parts:
            name=piece.resolve().as_posix().replace("'","'\\''")
            lines.extend(["file '"+name+"'",f"duration {count/rate:.9f}"])
        manifest.write_text("\n".join(lines)+"\n",encoding="utf-8")
        source=["-f","concat","-safe","0","-i",manifest]
        duration=Fraction(sum(count for _,count in parts),rate)
    available=max(1,round(duration*fps))
    if fit=="loop" and offset+frames>available:
        # An imported file's audio can outlast its video.
        cycle=work/(label+"-cycle"+(".webm" if Path(path).suffix.lower()==".webm" else ".mp4"))
        run("ffmpeg",["-y","-i",path,"-map","0:v:0","-an","-c:v","copy",cycle],processes=processes)
        source=["-stream_loop","-1","-i",cycle]
        if offset>=0:offset%=available
    head=min(max(-offset,0),frames)
    skip=min(max(offset,0),available-1)
    vf=(f"setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=1,fps={fps},trim=start_frame={skip},"
        f"setpts=PTS-STARTPTS,tpad=start={head}:start_mode=clone:stop={frames}:stop_mode=clone,"
        f"trim=end_frame={frames},setpts=PTS-STARTPTS")
    if info.get("sample_aspect_ratio") not in (None,"0:1","1:1","N/A"):
        w,h=display_size(info)
        vf+=f",scale={w}:{h},setsar=1"
    return source,vf


def color_encoding(plan, fps, transitioning=()):
    """Use an untouched clip as the target for graded segments, regardless of scene order."""
    for i,(path,kind,frames) in enumerate(plan["segments"]):
        if kind!="video" or frames<=0 or i in transitioning or scene_color.has_grade(plan.get("segment_options",{}).get(str(i),{})):
            continue
        info=video_info(path)
        return encoding_like(path,info,fps)
    return delivery_args(fps,size=plan["size"]), "1", None


def encoding_like(path,info,fps):
    if info["codec_name"]!="h264":
        raise ValueError("無劣化結合にはH.264が必要です。「変換して結合」を選択してください / Choose conversion for non-H.264 clips")
    # x264 writes its settings in the first picture's SEI. In particular,
    # CRF changes the PPS even when all visible format fields match.
    first=run("ffmpeg",["-i",path,"-map","0:v:0","-frames:v",1,"-c:v","copy","-f","h264","pipe:1"])
    options=re.search(rb"x264 - core [^\x00]*?options: ([^\x00]+)",first)
    params=dict(re.findall(r"(\w+)=([\w.:-]+)",options[1].decode("ascii","ignore"))) if options else {}
    crf=params.get("crf","19")
    quality=None
    if params.get("rc")=="cqp" and params.get("qp","").isdigit():
        quality={"mode":"cqp","value":int(params["qp"])}
    if params.get("rc") in ("abr","cbr") and params.get("bitrate","").isdigit():
        value=int(params["bitrate"])
        if 100<=value<=200000:
            quality={"mode":"cbr" if params["rc"]=="cbr" else "vbr","value":value}
    if (info["pix_fmt"]=="yuv420p" and info["time_base"]==f"1/{Fraction(fps).numerator*1000}" and info["level"]>=42
            and info.get("color_space")=="bt709"
            and all(info.get(key) in (None,"bt709") for key in ("color_transfer","color_primaries"))
            and info.get("color_range")=="tv" and info.get("sample_aspect_ratio")=="1:1"
            and params.get("keyint")==str(round(float(fps)*2)) and (info["level"]==42 or params.get("scenecut")=="0")):
        return delivery_args(fps,crf,quality=quality,reference_level=f"{info['level']/10:.1f}"), "1", info
    args=["-c:v","libx264","-preset","medium","-crf",crf,"-pix_fmt",info["pix_fmt"],
          "-level:v",f"{info['level']/10:.1f}","-video_track_timescale",str(Fraction(info["time_base"]).denominator)]
    keys=("ref","bframes","b_pyramid","weightp","weightb","cabac","8x8dct","open_gop","keyint","keyint_min","scenecut")
    flags=[key.replace("_","-")+"="+params[key] for key in keys if key in params]
    if flags:
        args.extend(["-x264-params",":".join(flags)])
    matrix=info.get("color_space","bt709")
    if matrix not in ("bt709","bt470bg","smpte170m") or info.get("color_transfer") in ("smpte2084","arib-std-b67"):
        raise ValueError("この色空間でカラーを揃えられません。「変換して結合」を選択してください / Choose conversion for this color space")
    for field,option in (("color_range","-color_range"),("color_space","-colorspace"),("color_transfer","-color_trc"),("color_primaries","-color_primaries")):
        args.extend([option,info.get(field,"unknown")])
    return args, ("1" if info.get("sample_aspect_ratio")=="1:1" else "0"), info


def frame_color_tags(tags):
    # libavfilter passes frame metadata to the encoder, including unspecified tags.
    return "setparams="+":".join(key+"="+tags.get(field,"unknown") for key,field in
        (("range","color_range"),("colorspace","color_space"),("color_trc","color_transfer"),("color_primaries","color_primaries")))


def copy_issues(info,size,fps,frames):
    reasons=[]
    if info["frames"]!=frames:
        reasons.append(f"尺 / Frame count mismatch ({info['frames']} → {frames})")
    if (info["width"],info["height"])!=tuple(size):
        reasons.append(f"解像度 / incompatible size ({info['width']}×{info['height']} → {size[0]}×{size[1]})")
    if Fraction(info["fps"])!=fps or not info["cfr"]:
        reasons.append(f"FPS ({info['fps']} → {fps} CFR)")
    if not info["first_key"] or info["codec_name"]!="h264":
        reasons.append("H.264・先頭キーフレーム / H.264 and initial keyframe required")
    if any(float(x.get("rotation",0)) for x in info.get("side_data_list",[])):
        reasons.append("回転補正 / video rotation")
    if info.get("sample_aspect_ratio") not in (None,"0:1","1:1","N/A"):
        reasons.append("画素縦横比 / square pixels required")
    return reasons


def check_join_reference(info,label):
    reasons=copy_issues(info,(info["width"],info["height"]),Fraction(info["fps"]),info["frames"])
    if info.get("codec_tag_string")!="avc1" or Fraction(info["time_base"]).numerator!=1:
        reasons.append("MP4のAVC映像 / MP4 AVC stream")
    if info.get("color_space") not in (None,"bt709","bt470bg","smpte170m") or info.get("color_transfer") in ("smpte2084","arib-std-b67"):
        reasons.append("SDR色空間 / SDR color space")
    if reasons:
        raise ValueError(f"{label} · 基準にできません。別のシーンを選んでください / Choose another reference scene: "+", ".join(reasons))


def transition_margins(edges,index):
    def neighbour_frames(edge):
        return edge["frames"] if edge and edge["effect"] not in ("fade_white","fade_black") else 0
    incoming=neighbour_frames(edges.get(index-1))
    outgoing=neighbour_frames(edges.get(index))
    return incoming//2,outgoing-outgoing//2


def transition_peak(incoming, start, count, fps):
    # A single frame at the cut reaches full white, black or blur, even for an even duration.
    before=count//2
    frame=f"(round(T*{fps})-({start}))"
    if incoming:
        return f"(1-({frame}-{before})/{count-before-.5})"
    return f"(({frame}+0.5)/{before+.5})"


def dip_transition(current, output, color, peak, active, fps, size, tags):
    w,h=size
    # Scale to the delivery range and pixel depth, including full-range reference clips.
    return (f"color=c={color}:s={w}x{h}:r={fps},scale={w}:{h}:in_range=tv:out_range={tags.get('color_range','tv')},"
            f"format={tags.get('pix_fmt','yuv420p')}[{output}_solid];"
            f"[{current}][{output}_solid]blend=all_expr='A*(1-{peak})+B*{peak}':shortest=1:enable='{active}'[{output}]")


def blur_transition(mix, output, peak, active, size, pix_fmt):
    sigma=.018*min(size)
    # Match the displayed blur radius across luma and subsampled chroma planes.
    sx=sigma/2 if "420" in pix_fmt or "422" in pix_fmt else sigma
    sy=sigma/2 if "420" in pix_fmt else sigma
    return (f"{mix},split[{output}_sharp][{output}_copy];"
            f"[{output}_copy]gblur=sigma={sigma}:planes=1:steps=4:enable='{active}',"
            f"gblur=sigma={sx}:sigmaV={sy}:planes=6:steps=4:enable='{active}'[{output}_soft];"
            f"[{output}_sharp][{output}_soft]blend=all_expr='A*(1-{peak})+B*{peak}':enable='{active}'[{output}]")


def transition_mix(current, neighbour, effect, incoming, start, count, fps):
    # Each half uses the centre of the same output frame on the song timeline.
    if effect.startswith(("slide_","push_")):
        previous, following = (neighbour, current) if incoming else (current, neighbour)
        remaining = f"clip(1-(round(t*{fps})-({start})+0.5)/{count},0,1)"
        direction = effect.split("_")[1]
        if effect.startswith("push_"):
            forward=direction in ("left","up")
            pair=f"[{previous}][{following}]" if forward else f"[{following}][{previous}]"
            offset=f"(1-{remaining})" if forward else remaining
            if direction in ("left","right"):
                return f"{pair}hstack=shortest=1,crop=w=iw/2:h=ih:x='round(ow*{offset})':y=0"
            return f"{pair}vstack=shortest=1,crop=w=iw:h=ih/2:x=0:y='round(oh*{offset})'"
        x = {"left": f"W*{remaining}", "right": f"-W*{remaining}"}.get(direction, "0")
        y = {"up": f"H*{remaining}", "down": f"-H*{remaining}"}.get(direction, "0")
        return f"[{previous}][{following}]overlay=x='{x}':y='{y}':format=auto:shortest=1"

    previous, following = ("B","A") if incoming else ("A","B")
    p = f"((round(T*{fps})-({start})+0.5)/{count})"
    if effect in ("fade","fade_blur"):
        expr = f"{previous}*(1-{p})+{following}*{p}"
    elif effect == "center_open":
        expr = f"if(lt(abs(2*(X+0.5)/W-1),{p}),{following},{previous})"
    else:
        axis = "(X+0.5)/W" if effect in ("wipe_left","wipe_right") else "(Y+0.5)/H"
        revealed = f"gte({axis},1-{p})" if effect in ("wipe_left","wipe_up") else f"lt({axis},{p})"
        expr = f"if({revealed},{following},{previous})"
    return f"[{current}][{neighbour}]blend=all_expr='{expr}':enable='between(n,{start},{start+count-1})'"


class ExportProgress:
    """Account for the actual rendering order, not the timeline cursor."""
    def __init__(self,plan,edges,publish,processes=None):
        self.publish=publish
        self.processes=processes
        self.lock=threading.Lock()
        self.gpu_failed=threading.Event()
        self.gpu_clips=0
        self.active={}
        self.started=time.time()
        self.clock=time.monotonic()
        self.options=plan.get("segment_options",{})
        self.counts=[n for _,_,n in plan["segments"]]
        self.total=sum(self.counts)
        self.segments=sum(n>0 for n in self.counts)
        self.done=self.frames=self.work=self.plates=0
        self.work_total=self.total
        self.plate_count=0
        for i in range(len(self.counts)):
            lead,tail=transition_margins(edges,i)
            self.plate_count+=bool(lead)+bool(tail)
            self.work_total+=lead+tail
        self.estimate=plan.get("encoding")=="convert"
        self.show("inspect")

    def item(self,phase,index=None,frame=0,count=0):
        opt=self.options.get(str(index),{})
        return dict(phase=phase,segment=index+1 if index is not None else None,
                    scene=opt.get("cut") or opt.get("scene",""),graded=scene_color.has_grade(opt),
                    frame=frame,count=count,plate=self.plates if phase=="plate" else None)

    def show(self,phase=None,index=None,frame=0,count=0,*,work=0,checked=0,updated=None):
        if not self.publish:
            return
        # All workers update and publish under the same lock. Never expose a
        # mutable worker record to the state API or count a finished job twice.
        active=[dict(task) for task in self.active.values()]
        current=updated or (active[0] if active else self.item(phase,index,frame,count))
        phase=current["phase"]
        if active:
            work=sum(t["frame"] for t in active if t["phase"]!="mux")
        # Keep space for stream checks, the continuous soundtrack and verification.
        fraction=(self.work+work)/max(1,self.work_total)
        percent=95*fraction
        if phase=="check":
            percent=95+checked/max(1,self.segments)
        elif phase=="mux":
            percent=96+3*current["frame"]/max(1,current["count"])
        elif phase=="verify":
            percent=99
        elapsed=time.monotonic()-self.clock
        # Copy and reference joins can alternate between very different costs.
        eta=None
        if self.estimate and elapsed>=10 and .05<=fraction<1:
            eta=round(elapsed*(1-fraction)/fraction)
        # Include frames already output by the current encoder, never the
        # auxiliary plates or the frames being copied into the final container.
        video_frames=self.frames+sum(t["frame"] for t in active or [current]
                                     if t["phase"] in ("encode","copy","transition"))
        self.publish(dict(current,active=active,percent=min(99,round(percent,1)),started_at=self.started,
                          completed=self.done,segments=self.segments,frames=video_frames,total=self.total,
                          plates=self.plate_count,checked=checked,video_eta=eta))

    def render(self,args,phase,index=None,plate_frames=0,accelerated=None):
        def execute(callback=None):
            if accelerated and not self.gpu_failed.is_set():
                try:
                    run("ffmpeg",accelerated,on_frame=callback,processes=self.processes)
                except ShaderError:
                    # Both commands overwrite the same private file (-y). Retry the
                    # entire interval, retaining any mandatory retro processing.
                    self.gpu_failed.set()
                    if self.processes:
                        self.processes.check()
                else:
                    if phase!="plate":
                        with self.lock:
                            self.gpu_clips+=1
                    return
            run("ffmpeg",args,on_frame=callback,processes=self.processes)
        if not self.publish:
            return execute()
        count=plate_frames or (self.total if index is None else self.counts[index])
        key=object()  # both sides of a segment can render at once
        with self.lock:
            if phase=="plate":
                self.plates+=1
            task=self.item(phase,index,0,count)
            self.active[key]=task
            self.show(updated=task)
        def tick(frame):
            with self.lock:
                if task["frame"]<min(count,frame):
                    task["frame"]=min(count,frame)
                    self.show(updated=task)
        try:
            execute(tick)
        except BaseException:
            with self.lock:
                del self.active[key]
            raise
        with self.lock:
            del self.active[key]
            if phase!="mux":
                self.work+=count
                if phase!="plate":
                    self.done+=1
                    self.frames+=count
            if self.active:
                self.show()

    def render_all(self,jobs):
        """Run one dependency level. Only the owner thread prepares project paths and checks the DB."""
        def render_one(job):
            try:
                self.render(*job)
            except ValueError as exc:
                index=job[2]
                label=self.options.get(str(index),{}).get("scene",f"区間 / Segment {index+1}")
                raise ValueError(f"{label} · {exc}") from exc
        if len(jobs)<2 or not self.processes:
            for job in jobs:
                render_one(job)
            return
        queue=iter(jobs)
        with ThreadPoolExecutor(max_workers=2,thread_name_prefix="mp4") as pool:
            pending=set()
            try:
                while True:
                    while len(pending)<2:
                        self.processes.check()
                        job=next(queue,None)
                        if job is None:
                            break
                        pending.add(pool.submit(render_one,job))
                    if not pending:
                        return
                    done,pending=wait(pending,return_when=FIRST_COMPLETED)
                    for task in done:
                        task.result()
            except BaseException:
                # Reap the other worker before the temporary directory goes away.
                self.processes.stop()
                raise


def render_transitions(work, renders, edges, fps, encoding, sar, tags, size, report, progress):
    """Grade and fit the neighbouring footage before blending it at the same song time."""
    frame_tags=frame_color_tags(tags)
    plates=[]
    for index, (_, frames, label, windows) in renders.items():
        if report:
            report(f"{label} · 境界の映像を準備 / Preparing transition footage")
        for side,count,variants in windows:
            commands=[["-y", *inputs, "-filter_complex",graph,"-map","[v]",
                       "-an","-frames:v",count,"-c:v","ffv1",work/f"{index}-{side}.nut"]
                      for inputs,graph,_ in variants]
            plates.append((commands[0],"plate",index,count,*commands[1:]))
    progress.render_all(plates)

    def composite(index, source, graph, frames):
        # A CPU vignette adds mask inputs. Resolve neighbour slots separately
        # for each command, including the retry after a GPU failure.
        inputs = list(source)
        clock = f"settb=1/({fps}),setpts=PTS-STARTPTS"
        lead,_=transition_margins(edges,index)
        parts = [graph, f"[v]trim=start_frame={lead}:end_frame={lead+frames},{clock}[picture]"]
        current = "picture"
        for incoming, edge in ((True, edges.get(index-1)), (False, edges.get(index))):
            if edge is None:
                continue
            count = edge["frames"]
            before = count//2
            start = -before if incoming else frames-before
            effect=edge["effect"]
            output="in_mix" if incoming else "out_mix"
            active=f"between(n,{start},{start+count-1})"
            peak=transition_peak(incoming,start,count,fps)
            if effect in ("fade_white","fade_black"):
                parts.append(dip_transition(current,output,effect.split("_")[1],peak,active,fps,size,tags))
                current=output
                continue
            plate = f"{index-1}-last" if incoming else f"{index+1}-first"
            slot = inputs.count("-i")
            inputs.extend(["-i", work/(plate+".nut")])
            delay=f",tpad=start={start}:start_mode=clone" if start>0 else ""
            if incoming and effect.startswith(("slide_","push_")):
                # Stacking and overlay need two full-length streams.
                delay=f",tpad=stop={frames-(count-before)}:stop_mode=clone"
            parts.append(f"[{slot}:v]{clock}{delay},{frame_tags}[neighbour{slot}]")
            mix=transition_mix(current,f"neighbour{slot}",effect,incoming,start,count,fps)
            if effect=="fade_blur":
                parts.append(blur_transition(mix,output,peak,active,size,tags.get("pix_fmt","yuv420p")))
            else:
                parts.append(f"{mix}[{output}]")
            current=output
        parts.append(f"[{current}]setsar={sar},{frame_tags}[out]")
        return ["-y", *inputs, "-filter_complex", ";".join(parts), "-map", "[out]", "-an",
                "-frames:v", frames, *encoding, work/f"{index}.mp4"]

    composites=[]
    for index, (variants, frames, label, _) in renders.items():
        if report:
            report(f"{label} · 切替効果を合成 / Rendering transition")
        commands=[composite(index,inputs,graph,frames) for inputs,graph,_ in variants]
        composites.append((commands[0],"transition",index,0,*commands[1:]))
    progress.render_all(composites)


def transition_color_tags(segments, inspect):
    # Some SDR imports specify the BT.709 matrix but leave transfer or primaries
    # unspecified. Adding those tags during a fade can change browser playback
    # even when FFmpeg outputs the same YUV samples. Preserve a shared description.
    common = None
    for path,kind,frames in segments:
        if frames<=0 or kind=="black":
            continue
        if kind!="video":
            return None
        try:
            info=inspect(path)
        except (OSError,ValueError):
            return None  # The segment loop reports the error with its scene ID.
        fields=("color_range","color_space","color_transfer","color_primaries")
        tags={k:info[k] for k in fields if k in info}
        if (tags.get("color_range")!="tv" or tags.get("color_space")!="bt709"
                or any(tags.get(k) not in (None,"bt709") for k in fields[2:])
                or len(tags)==4 or (common is not None and tags!=common)):
            return None
        common=tags
    return common


VERIFY_EXPORT = "書き出した動画の尺を確認 / Verifying exported video"


def final_format(options, encoding):
    """Validate final-only geometry. The canvas and any upscaled files stay unchanged."""
    keys=("output_size","output_fit","output_zoom")
    if not any(k in options for k in keys):
        return {}
    if encoding!="convert":
        raise ValueError("画面の調整には「変換して結合」を選んでください / Choose Convert and join for framing")
    fit=options.get("output_fit","contain")
    zoom=options.get("output_zoom",100)
    if fit not in ("contain","cover"):
        raise ValueError("縦横比の合わせ方を確認してください / Invalid output fit")
    if type(zoom) not in (int,float) or not 100<=zoom<=110 or round(zoom,1)!=zoom:
        raise ValueError("拡大率は100～110%を0.1%単位で指定してください / Use 100–110% in 0.1% steps")
    result=dict(output_fit=fit,output_zoom=zoom)
    if "output_size" in options:
        size=options["output_size"]
        if ("size_from" in options or not isinstance(size,(tuple,list)) or len(size)!=2
                or any(type(n) is not int or not 2<=n<=8192 or n%2 for n in size)):
            raise ValueError("幅と高さは2～8192の偶数を指定してください / Use even dimensions from 2 to 8192")
        result["size"]=list(size)
    return result


def assemble(plan,output,report=None,*,progress=None,processes=None):
    w,h = plan["size"]
    fps = Fraction(str(plan["fps"]))
    mode=plan.get("encoding","convert")
    # Use identical display-aspect and rounding rules for graded and plain shots.
    framing=final_format(plan,mode)
    framed=bool(framing)
    fit,zoom=framing.get("output_fit","contain"),framing.get("output_zoom",100)
    song=plan.get("original_song")
    audio_kbps=audio_bitrate(plan.get("audio_kbps",256))
    audio_args=["-c:a","copy"] if song else ["-c:a","aac","-b:a",f"{audio_kbps}k"]
    copy_video=mode=="copy"
    match=mode=="match"
    reference=None
    reference_label=""
    problems=[]
    copied=converted=colored=0
    edges={int(i):edge for i,edge in plan.get("transitions",{}).items()}
    if not plan.get("preview") and processes is None:
        processes=ExportProcesses()
    tracker=ExportProgress(plan,edges,progress,processes)
    transitioning=set(edges) | {i+1 for i in edges}
    shifted={int(i) for i,opt in plan.get("segment_options",{}).items() if opt.get("timing_fit")}
    has_color=any(scene_color.has_grade(opt) for opt in plan.get("segment_options",{}).values())
    if match:
        reference_label=plan["reference_scene"]
        ref_path=next((path for i,(path,kind,_) in enumerate(plan["segments"]) if kind=="video"
                       and plan["segment_options"].get(str(i),{}).get("scene")==reference_label),None)
        if ref_path is None:
            raise ValueError("基準シーンに採用動画がありません / No adopted reference clip")
        reference=video_info(ref_path)
        check_join_reference(reference,reference_label)
        if (w,h)!=(reference["width"],reference["height"]) or fps!=Fraction(reference["fps"]):
            raise ValueError(reference_label+" · 基準動画が変更されました / Reference video changed; reopen export")
        encoding,sar,output_info=encoding_like(ref_path,reference,fps)
    elif copy_video and (has_color or edges or shifted or any(kind=="black" for _,kind,_ in plan["segments"])):
        encoding,sar,output_info=color_encoding(plan,fps,transitioning|shifted)
    else:
        quality=plan.get("quality") if mode=="convert" and not plan.get("preview") else None
        encoding,sar,output_info=delivery_args(fps,size=(w,h),quality=quality),"1",None
    # Scope the probe cache to this export so replacing an imported asset is visible on retry.
    inspect=lru_cache(maxsize=None)(video_info)
    tags=output_info
    if tags is None and (edges or shifted):
        tags=transition_color_tags(plan["segments"],inspect)
        if tags:
            for flag,key in (("-color_trc","color_transfer"),("-color_primaries","color_primaries")):
                encoding[encoding.index(flag)+1]=tags.get(key,"unknown")
    tags=tags or dict(color_range="tv",color_space="bt709",color_transfer="bt709",color_primaries="bt709")
    matrix=tags.get("color_space","bt709" if h>=720 or w>=1280 else "smpte170m")
    color_range=tags.get("color_range","tv")
    frame_tags=frame_color_tags(tags)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work=Path(tmp)
        @lru_cache(maxsize=1)
        def clock_ok():
            try:
                return gpu_color.check_clock(work,partial(run,processes=processes))
            except (ShaderError,subprocess.TimeoutExpired,OSError):
                return False

        segments=[]
        renders={}
        ordinary=[]
        for i,(path,kind,frames) in enumerate(plan["segments"]):
            if processes:
                processes.check()
            if frames<=0:
                continue
            tracker.show("prepare",i)
            if report:
                report(f"区間を準備 / Preparing segment · {i+1}/{len(plan['segments'])}")
            target=work/(str(i)+".mp4")
            options=plan.get("segment_options",{}).get(str(i),{})
            timing=options.get("timing_fit")
            lead,tail=transition_margins(edges,i)
            freeze=options.get("freeze")
            window_args=dict(offset=0 if freeze else -lead,handles=options.get("handles"),processes=processes)
            color=scene_color.has_grade(options)
            label=options.get("scene",f"区間 / Segment {i+1}")
            copy_segment=copy_video
            temporal=f"fps={fps}"
            if kind=="black":
                source=["-f","lavfi","-i",f"color=black:s={w}x{h}:r={fps}"]
            elif kind=="still":
                from PIL import Image, ImageOps
                with Image.open(path) as im:
                    iw,ih=im.size
                    if ("A" in im.getbands() or "transparency" in im.info
                            or ((color or framed) and im.getexif().get(274,1)!=1)):
                        rgba=ImageOps.exif_transpose(im).convert("RGBA")
                        iw,ih=rgba.size
                        # Composite before scaling or grading so hidden RGB never bleeds into the picture.
                        matte=Image.new("RGB",rgba.size,"black")
                        matte.paste(rgba,mask=rgba.getchannel("A"))
                        path=work/f"{i}-matte.png"
                        matte.save(path)
                source=["-loop","1","-framerate",fps,"-i",path]
            else:
                source=["-i",path]
                try:
                    info=reference if match and path==ref_path else inspect(path)
                except (ValueError,OSError) as exc:
                    if not (copy_video or match): raise
                    problems.append(f"{label} · {exc}")
                    continue
                if match:
                    copy_segment=(not timing and i not in transitioning and not color and not copy_issues(info,(w,h),fps,frames)
                                  and signature(info,COPY_FIELDS)==signature(reference,COPY_FIELDS))
                    if not copy_segment:
                        if info.get("color_transfer") in ("smpte2084","arib-std-b67"):
                            raise ValueError(f"{label} · SDRにトーンマッピングした素材を使用してください / An SDR version is needed for this HDR source")
                        source,temporal=fit_video(path,info,lead+frames+tail,fps,options.get("fit","hold"),work,str(i),timing,**window_args)
                        # Convert known differences in SDR primaries/transfer before filtering or retagging.
                        space=info.get("color_space") or ("bt709" if info["height"]>=720 else "smpte170m")
                        primaries=tags.get("color_primaries") or matrix
                        transfer=tags.get("color_transfer") or "bt709"
                        if (info.get("color_primaries",primaries)!=primaries or info.get("color_transfer",transfer)!=transfer):
                            temporal+=(f",colorspace=ispace={space}:iprimaries={info.get('color_primaries',primaries)}"
                                       f":itrc={info.get('color_transfer',transfer)}:space={matrix}:primaries={primaries}:trc={transfer}")
                elif copy_video:
                    reasons=copy_issues(info,(w,h),fps,info["frames"] if timing or i in transitioning else frames)
                    if reasons:
                        problems.append(label+" · "+", ".join(reasons))
                        continue
                    if timing or i in transitioning:
                        copy_segment=False
                        source,temporal=fit_video(path,info,lead+frames+tail,fps,options.get("fit","hold"),work,str(i),timing,**window_args)
                elif timing or i in transitioning or "fit" in options or plan.get("preview"):
                    source,temporal=fit_video(path,info,lead+frames+tail,fps,options.get("fit","hold"),work,str(i),timing,**window_args)
                elif info["frames"]!=frames:
                    raise ValueError(label+" · クリップの尺が一致しません / Frame count mismatch")
            if freeze:
                # Repeat the selected visible frame, including both effect margins.
                temporal+=f",trim=end_frame=1,tpad=stop_mode=clone:stop={lead+frames+tail-1}"
            accelerated=None
            if copy_segment and kind=="video" and not color and i not in transitioning:
                timescale=["-video_track_timescale",str(Fraction(reference["time_base"]).denominator)] if match else []
                command=["-y",*source,"-map","0:v:0","-an","-c:v","copy",*timescale,target]
                copied+=1
            else:
                retro_filter=None
                if (color or framed) and kind!="black":
                    if kind!="still":
                        iw,ih=display_size(info)
                    ratio=(max if fit=="cover" else min)(w/iw,h/ih)*(zoom/100)
                    width,height=max(2,2*round(iw*ratio/2)),max(2,2*round(ih*ratio/2))
                    if options.get("retro"):
                        retro_filter=retro_export.grade(work,options["retro"],width,height)
                def build_filters(first=0,count=None):
                    # Select on the fitted timeline (including handles and padding)
                    # before scaling or grading. Preserve the placement's effect clock.
                    window=temporal
                    if count is not None:
                        window+=f",trim=start_frame={first}:end_frame={first+count},setpts=PTS-STARTPTS"
                    if color and kind!="black":
                        def graded(combined=None):
                            extra,graph=scene_color.graph(scene_color.normalize(options.get("color",{})),width,height,
                                                          window,(w,h),fps,sar,matrix,color_range,
                                                          frame_tags,tags.get("pix_fmt","yuv420p"),options,lead-first,
                                                          retro_filter=retro_filter,gpu_filter=combined)
                            device=retro_export.DEVICE if retro_filter or combined else ()
                            return [*device,*source,*extra],graph,["-filter_complex",graph,"-map","[v]"]
                        variants=[graded()]
                        if (not plan.get("preview") and gpu_color.preferred(options,width,height,count or frames)
                                and (not gpu_color.animated(options) or clock_ok())):
                            shader=gpu_color.shader(options,width,height,fps,lead-first)
                            variants.append(graded(retro_export.shader_filter(work,shader)))
                        return variants
                    if framed and kind!="black":
                        vf=(f"{window},scale={width}:{height}:flags=lanczos:out_color_matrix={matrix}:out_range={color_range},"
                            +scene_color.frame_output(width,height,(w,h),sar))
                    else:
                        vf=f"{window},scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos:out_color_matrix={matrix}:out_range={color_range},pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar={sar}"
                    if has_color or match or edges or shifted: vf+=","+frame_tags
                    graph=f"[0:v]{vf},format={tags.get('pix_fmt','yuv420p')}[v]"
                    return [(source,graph,["-map","0:v:0","-vf",vf])]
                variants=build_filters()
                colored+=color and kind!="black"
                converted+=kind=="video"
                if i in transitioning:
                    windows=[(side,n,build_filters(first,n))
                             for side,first,n in (("first",0,lead),("last",lead+frames,tail)) if n]
                    renders[i]=(variants,frames,label,windows)
                    continue
                commands=[["-y",*inputs,*filters,"-an","-frames:v",frames,*encoding,target]
                          for inputs,_,filters in variants]
                command=commands[0]
                if len(commands)>1:
                    accelerated=commands[1]
            job=(command,"copy" if copy_segment and kind=="video" and not color else "encode",i,0,accelerated)
            if plan.get("preview"):
                tracker.render_all([job])
            else:
                ordinary.append(job)
        if not problems:
            tracker.render_all(ordinary)
            render_transitions(work,renders,edges,fps,encoding,sar,tags,(w,h),report,tracker)
        for i,(_,_,frames) in enumerate(plan["segments"]):
            target=work/f"{i}.mp4"
            if frames<=0 or not target.exists():
                continue
            label=plan.get("segment_options",{}).get(str(i),{}).get("scene",f"区間 / Segment {i+1}")
            if copy_video or match:
                tracker.show("check",i,checked=len(segments))
                current=video_info(target)
                if match and (current["frames"]!=frames or not current["cfr"]):
                    problems.append(f"{label} · 変換後の尺・FPSが不一致 / Segment timing differs after conversion")
                if reference is None:
                    reference,reference_label=current,label
                elif signature(current)!=signature(reference):
                    fields=", ".join(k for k in SIGNATURE_FIELDS if reference.get(k)!=current.get(k))
                    problems.append(f"{reference_label} ↔ {label} · 映像形式 / stream headers differ ({fields})")
            segments.append("file '"+target.name+"'\n" + f"duration {float(frames/fps):.9f}\n")
        if problems:
            if match:
                raise ValueError(f"基準 {reference_label} に揃えられません。別の基準を選ぶか「変換して結合」を使用してください / Could not match {reference_label}. Choose another reference or re-encode all.\n"+"\n".join(problems))
            raise ValueError("全曲の無劣化結合不可。「変換して結合」を選択してください / Cannot stream-copy the whole MV. Choose conversion.\n"+"\n".join(problems))
        manifest=work/"list.txt"
        manifest.write_text("".join(segments),encoding="ascii")
        target=work/"out.mp4"
        if report:
            report("映像を結合・音声を処理 / Joining segments and muxing audio")
        join_timescale=["-video_track_timescale",str(Fraction(reference["time_base"]).denominator)] if match else []
        # A 1-2 frame H.264 fragment can have zero decoder delay even
        # when adjacent GOPs reorder two frames. Keep the presentation times
        # and normalize the decoding clock across the join, without encoding.
        if plan.get("edit_revision") and any(n <= 2 for _,_,n in plan["segments"]):
            stream=json.loads(run("ffprobe",["-select_streams","v:0","-show_entries",
                "stream=codec_name,has_b_frames,time_base","-of","json",work/"0.mp4"]))["streams"][0]
            ticks=1/(fps*Fraction(stream["time_base"]))
            delay=stream.get("has_b_frames",0)
            if stream["codec_name"]=="h264" and delay and ticks.denominator==1:
                join_timescale+=["-bsf:v",f"setts=pts=PTS:dts=(N-{delay})*{ticks}:duration={ticks}"]
        tracker.render(["-y","-f","concat","-safe",1,"-i",manifest,"-i",song or plan["audio"],"-map","0:v:0","-map","1:a:0",
                        "-c:v","copy",*join_timescale,*audio_args,"-movflags","+faststart",target],"mux")
        if song:
            import project_store
            if project_store.digest(song)!=Path(plan["audio"]).stem:
                raise ValueError("原音源が変更されました / Original song changed during export")
            check_song_copy(target,plan["audio"])
        if report:
            report(VERIFY_EXPORT)
        tracker.show("verify")
        if inspect_clip(target)[2]!=sum(x[2] for x in plan["segments"]):
            raise ValueError("書き出しのフレーム数が不一致 / Export frame count differs")
        if match:
            joined=video_info(target)
            if not joined["cfr"] or Fraction(joined["fps"])!=fps or signature(joined)!=signature(reference):
                raise ValueError(f"{reference_label} · 結合結果が基準の形式・FPSと一致しません / Final stream does not match the reference")
        os.replace(target,output)
    return {"encoding":mode, "copied_clips":copied,"colored_clips":colored,"transition_count":len(edges),"shifted_clips":len(shifted),
            "gpu_color_clips":tracker.gpu_clips, "gpu_color_fallback":tracker.gpu_failed.is_set(),
            "reencoded_clips":converted, "size":[w,h], "fps":plan["fps"],
            "audio":"original song stream copied" if song else f"continuous master encoded once to AAC {audio_kbps}k"}
