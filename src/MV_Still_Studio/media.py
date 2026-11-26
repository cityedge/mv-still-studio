"""Frame-accurate review and final export, using one continuous master track."""
import json
import os
import shutil
import subprocess
import tempfile
import wave
import zipfile
from fractions import Fraction
from pathlib import Path


def run(tool,args):
    exe = shutil.which(tool)
    if not exe:
        raise ValueError(tool+" がPATHに必要です / Install FFmpeg and ffprobe on PATH")
    p = subprocess.run([exe,"-hide_banner","-v","error",*map(str,args)],stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if p.returncode:
        raise ValueError(tool+" · "+p.stderr.decode("utf-8","replace")[-1500:])
    return p.stdout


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


def ltx_audio(master, work, first, last, fps, before, tail):
    """Produce a natural playback WAV and audio conditioning on the LTX frame grid."""
    before = min(before, first)
    natural = before + last - first + tail
    frames = 1 + 8 * ((natural - 1 + 7) // 8)
    with wave.open(str(master), "rb") as src:
        rate = src.getframerate()
        def sample(frame):
            return round(Fraction(frame * rate, fps))
        with wave.open(str(work / "scene.wav"), "wb") as dest:
            write_pcm_window(src, dest, sample(first), sample(last))
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            window = Path(tmp) / "natural.wav"
            with wave.open(str(window), "wb") as dest:
                write_pcm_window(src, dest, sample(first-before), sample(last+tail))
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
    duration=pts[-1]-pts[0]+float(last.get("duration_time") or 1/float(fps))
    info.update(frames=len(packets), fps=str(fps), duration=duration,
                cfr=all(abs(t-i/float(fps))<.0001 for i,t in enumerate(pts)),
                first_key="K" in packets[0].get("flags",""))
    return info


def delivery_args(fps, crf=16):
    """A fixed H.264 delivery contract shared by upscaling and gap generation."""
    rate=Fraction(str(fps))
    return ["-c:v","libx264","-preset","medium","-crf",str(crf),"-pix_fmt","yuv420p",
            "-profile:v","high","-level:v","4.2","-g",str(round(float(rate)*2)),
            "-keyint_min",str(round(float(rate)*2)),"-sc_threshold","0",
            "-x264-params","open-gop=0:force-cfr=1","-colorspace","bt709",
            "-color_primaries","bt709","-color_trc","bt709","-color_range","tv",
            "-video_track_timescale",str(rate.numerator*1000)]


SIGNATURE_FIELDS=("codec_name","codec_tag_string","profile","level","width","height","pix_fmt",
                  "sample_aspect_ratio","time_base","fps","color_range","color_space","color_transfer",
                  "color_primaries","extradata_hash")


def signature(info):
    return tuple(info.get(k) for k in SIGNATURE_FIELDS)


def display_size(info):
    # FFmpeg autorotates on decode. Express the resulting display aspect in square pixels.
    w,h=info["width"],info["height"]
    sar=info.get("sample_aspect_ratio")
    if sar not in (None,"0:1","1:1","N/A"):
        w=max(2,2*round(w*Fraction(sar.replace(":","/"))/2))
    rotation=next((float(s["rotation"]) for s in info.get("side_data_list",[]) if "rotation" in s),0)
    if abs(rotation)%180==90: w,h=h,w
    return w,h


def fit_video(path, info, frames, fps, fit, work, label):
    # Drop the clip's audio before looping. Its track can outlast the picture.
    source=["-i",path]
    if fit=="loop" and info["duration"] < frames/fps:
        cycle=work/(label+"-cycle"+(".webm" if Path(path).suffix.lower()==".webm" else ".mp4"))
        run("ffmpeg",["-y","-i",path,"-map","0:v:0","-an","-c:v","copy",cycle])
        source=["-stream_loop","-1","-i",cycle]
    # Pad before resampling so even a single very short frame survives.
    vf=f"setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={frames/fps+1},fps={fps},trim=end_frame={frames},setpts=PTS-STARTPTS"
    if info.get("sample_aspect_ratio") not in (None,"0:1","1:1","N/A"):
        w,h=display_size(info)
        vf+=f",scale={w}:{h},setsar=1"
    return source,vf


def assemble(plan,output):
    w,h = plan["size"]
    fps = plan["fps"]
    copy_video=plan.get("encoding","convert")=="copy"
    reference=None
    reference_label=""
    problems=[]
    copied=converted=0
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work=Path(tmp)
        segments=[]
        for i,(path,kind,frames) in enumerate(plan["segments"]):
            if frames<=0:
                continue
            target=work/(str(i)+".mp4")
            options=plan.get("segment_options",{}).get(str(i),{})
            label=options.get("scene",f"区間 / Segment {i+1}")
            temporal=f"fps={fps}"
            if kind=="black":
                source=["-f","lavfi","-i",f"color=black:s={w}x{h}:r={fps}"]
            elif kind=="still":
                source=["-loop","1","-framerate",fps,"-i",path]
            else:
                source=["-i",path]
                try:
                    info=video_info(path)
                except (ValueError,OSError) as exc:
                    if not copy_video: raise
                    problems.append(f"{label} · {exc}")
                    continue
                if copy_video:
                    reasons=[]
                    if info["frames"]!=frames:
                        reasons.append(f"尺 / Frame count mismatch ({info['frames']} → {frames})")
                    if (info["width"],info["height"])!=(w,h):
                        reasons.append(f"解像度 / incompatible size ({info['width']}×{info['height']} → {w}×{h})")
                    if Fraction(info["fps"])!=fps or not info["cfr"]:
                        reasons.append(f"FPS ({info['fps']} → {fps} CFR)")
                    if not info["first_key"] or info["codec_name"]!="h264":
                        reasons.append("H.264・先頭キーフレーム / H.264 and initial keyframe required")
                    if any(float(x.get("rotation",0)) for x in info.get("side_data_list",[])):
                        reasons.append("回転補正 / video rotation")
                    if info.get("sample_aspect_ratio") not in (None,"0:1","1:1","N/A"):
                        reasons.append("画素縦横比 / square pixels required")
                    if reasons:
                        problems.append(label+" · "+", ".join(reasons))
                        continue
                elif "fit" in options or plan.get("preview"):
                    source,temporal=fit_video(path,info,frames,fps,options.get("fit","hold"),work,str(i))
                elif info["frames"]!=frames:
                    raise ValueError(label+" · クリップの尺が一致しません / Frame count mismatch")
            if copy_video and kind=="video":
                run("ffmpeg",["-y",*source,"-map","0:v:0","-an","-c:v","copy",target])
                copied+=1
            else:
                vf=f"{temporal},scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos:out_color_matrix=bt709:out_range=tv,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
                run("ffmpeg",["-y",*source,"-map","0:v:0","-an","-vf",vf,"-frames:v",frames,
                              *delivery_args(fps),target])
                converted+=kind=="video"
            if copy_video:
                current=video_info(target)
                if reference is None:
                    reference,reference_label=current,label
                elif signature(current)!=signature(reference):
                    fields=", ".join(k for k in SIGNATURE_FIELDS if reference.get(k)!=current.get(k))
                    problems.append(f"{reference_label} ↔ {label} · 映像形式 / stream headers differ ({fields})")
            segments.append("file '"+target.name+"'\n" + f"duration {frames/fps:.9f}\n")
        if problems:
            raise ValueError("全曲の無劣化結合不可。「変換して結合」を選択してください / Cannot stream-copy the whole MV. Choose conversion.\n"+"\n".join(problems))
        manifest=work/"list.txt"
        manifest.write_text("".join(segments),encoding="ascii")
        target=work/"out.mp4"
        run("ffmpeg",["-y","-f","concat","-safe",1,"-i",manifest,"-i",plan["audio"],"-map","0:v:0","-map","1:a:0",
                      "-c:v","copy","-c:a","aac","-b:a","256k","-movflags","+faststart",target])
        if inspect_clip(target)[2]!=sum(x[2] for x in plan["segments"]):
            raise ValueError("書き出しのフレーム数が不一致 / Export frame count differs")
        os.replace(target,output)
    return {"encoding":"copy" if copy_video else "convert", "copied_clips":copied,
            "reencoded_clips":converted, "size":[w,h], "fps":fps,
            "audio":"continuous master encoded once to AAC 256k"}
