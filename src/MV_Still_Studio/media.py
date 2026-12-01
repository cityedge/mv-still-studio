"""Frame-accurate review and final export, using one continuous master track."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import wave
import zipfile
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import scene_color


def run(tool,args):
    exe = shutil.which(tool)
    if not exe:
        raise ValueError(tool+" がPATHに必要です / Install FFmpeg and ffprobe on PATH")
    p = subprocess.run([exe,"-hide_banner","-v","error",*map(str,args)],stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if p.returncode:
        raise ValueError(tool+" · "+p.stderr.decode("utf-8","replace")[-1500:])
    return p.stdout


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


def ltx_window(first, last, before, tail):
    before = min(before, first)
    natural = before + last - first + tail
    return before, 1 + 8 * ((natural - 1 + 7) // 8)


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


def delivery_args(fps, crf=16, size=None, *, reference_level=None):
    """A fixed H.264 delivery contract shared by upscaling and gap generation."""
    rate=Fraction(str(fps))
    level=["-level:v",reference_level or "4.2"]
    if size and not reference_level:
        blocks=((size[0]+15)//16)*((size[1]+15)//16)
        if blocks>8704 or blocks*rate>522240:
            level=[]  # Let libx264 signal the level required by this larger output.
    return ["-c:v","libx264","-preset","medium","-crf",str(crf),"-pix_fmt","yuv420p",
            "-profile:v","high",*level,"-g",str(round(float(rate)*2)),
            "-keyint_min",str(round(float(rate)*2)),"-sc_threshold","0",
            "-x264-params","open-gop=0:force-cfr=1","-colorspace","bt709",
            "-color_primaries","bt709","-color_trc","bt709","-color_range","tv",
            "-video_track_timescale",str(rate.numerator*1000)]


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


def fit_video(path, info, frames, fps, fit, work, label):
    # Drop the clip's audio before looping. Its track can outlast the picture.
    source=["-i",path]
    if fit=="loop" and info["duration"] < frames/fps:
        cycle=work/(label+"-cycle"+(".webm" if Path(path).suffix.lower()==".webm" else ".mp4"))
        run("ffmpeg",["-y","-i",path,"-map","0:v:0","-an","-c:v","copy",cycle])
        source=["-stream_loop","-1","-i",cycle]
    # Pad before resampling so even a single very short frame survives.
    vf=f"setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={float(frames/fps)+1},fps={fps},trim=end_frame={frames},setpts=PTS-STARTPTS"
    if info.get("sample_aspect_ratio") not in (None,"0:1","1:1","N/A"):
        w,h=display_size(info)
        vf+=f",scale={w}:{h},setsar=1"
    return source,vf


def color_encoding(plan, fps):
    """Use an untouched clip as the target for graded segments, regardless of scene order."""
    for i,(path,kind,frames) in enumerate(plan["segments"]):
        if kind!="video" or frames<=0 or plan["segment_options"].get(str(i),{}).get("color"):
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
    if (info["pix_fmt"]=="yuv420p" and info["time_base"]==f"1/{fps*1000}" and info["level"]>=42
            and info.get("color_space")=="bt709"
            and all(info.get(key) in (None,"bt709") for key in ("color_transfer","color_primaries"))
            and info.get("color_range")=="tv" and info.get("sample_aspect_ratio")=="1:1"
            and params.get("keyint")==str(fps*2) and (info["level"]==42 or params.get("scenecut")=="0")):
        return delivery_args(fps,crf,reference_level=f"{info['level']/10:.1f}"), "1", info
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


def assemble(plan,output,report=None):
    w,h = plan["size"]
    fps = Fraction(str(plan["fps"]))
    mode=plan.get("encoding","convert")
    copy_video=mode=="copy"
    match=mode=="match"
    reference=None
    reference_label=""
    problems=[]
    copied=converted=colored=0
    has_color=any(opt.get("color") for opt in plan.get("segment_options",{}).values())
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
    else:
        encoding,sar,output_info=(color_encoding(plan,fps) if copy_video and has_color else (delivery_args(fps,size=(w,h)),"1",None))
    tags=output_info or dict(color_range="tv",color_space="bt709",color_transfer="bt709",color_primaries="bt709")
    matrix=tags.get("color_space","bt709" if h>=720 or w>=1280 else "smpte170m")
    color_range=tags.get("color_range","tv")
    frame_tags=frame_color_tags(tags)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work=Path(tmp)
        segments=[]
        for i,(path,kind,frames) in enumerate(plan["segments"]):
            if frames<=0:
                continue
            if report:
                report(f"区間を準備 / Preparing segment · {i+1}/{len(plan['segments'])}")
            target=work/(str(i)+".mp4")
            options=plan.get("segment_options",{}).get(str(i),{})
            color=scene_color.normalize(options.get("color",{}))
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
                            or (color and im.getexif().get(274,1)!=1)):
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
                    info=reference if match and path==ref_path else video_info(path)
                except (ValueError,OSError) as exc:
                    if not (copy_video or match): raise
                    problems.append(f"{label} · {exc}")
                    continue
                if match:
                    copy_segment=(not color and not copy_issues(info,(w,h),fps,frames)
                                  and signature(info,COPY_FIELDS)==signature(reference,COPY_FIELDS))
                    if not copy_segment:
                        if info.get("color_transfer") in ("smpte2084","arib-std-b67"):
                            raise ValueError(f"{label} · SDRにトーンマッピングした素材を使用してください / An SDR version is needed for this HDR source")
                        source,temporal=fit_video(path,info,frames,fps,options.get("fit","hold"),work,str(i))
                        # Convert known differences in SDR primaries/transfer before filtering or retagging.
                        space=info.get("color_space") or ("bt709" if info["height"]>=720 else "smpte170m")
                        primaries=tags.get("color_primaries") or matrix
                        transfer=tags.get("color_transfer") or "bt709"
                        if (info.get("color_primaries",primaries)!=primaries or info.get("color_transfer",transfer)!=transfer):
                            temporal+=(f",colorspace=ispace={space}:iprimaries={info.get('color_primaries',primaries)}"
                                       f":itrc={info.get('color_transfer',transfer)}:space={matrix}:primaries={primaries}:trc={transfer}")
                elif copy_video:
                    reasons=copy_issues(info,(w,h),fps,frames)
                    if reasons:
                        problems.append(label+" · "+", ".join(reasons))
                        continue
                elif "fit" in options or plan.get("preview"):
                    source,temporal=fit_video(path,info,frames,fps,options.get("fit","hold"),work,str(i))
                elif info["frames"]!=frames:
                    raise ValueError(label+" · クリップの尺が一致しません / Frame count mismatch")
            if copy_segment and kind=="video" and not color:
                timescale=["-video_track_timescale",str(Fraction(reference["time_base"]).denominator)] if match else []
                command=["-y",*source,"-map","0:v:0","-an","-c:v","copy",*timescale,target]
                copied+=1
            elif color and kind!="black":
                if kind!="still":
                    iw,ih=display_size(info)
                ratio=min(w/iw,h/ih)
                width,height=max(2,2*round(iw*ratio/2)),max(2,2*round(ih*ratio/2))
                extra,graph=scene_color.graph(color,width,height,temporal,(w,h),fps,sar,matrix,color_range,
                                              frame_tags,tags.get("pix_fmt","yuv420p"))
                command=["-y",*source,*extra,"-filter_complex",graph,"-map","[v]","-an",
                         "-frames:v",frames,*encoding,target]
                colored+=1
                converted+=kind=="video"
            else:
                vf=f"{temporal},scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos:out_color_matrix={matrix}:out_range={color_range},pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar={sar}"
                if has_color or match: vf+=","+frame_tags
                command=["-y",*source,"-map","0:v:0","-an","-vf",vf,"-frames:v",frames,*encoding,target]
                converted+=kind=="video"
            try:
                run("ffmpeg",command)
            except ValueError as exc:
                raise ValueError(f"{label} · {exc}") from exc
            if copy_video or match:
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
        run("ffmpeg",["-y","-f","concat","-safe",1,"-i",manifest,"-i",plan["audio"],"-map","0:v:0","-map","1:a:0",
                      "-c:v","copy",*join_timescale,"-c:a","aac","-b:a","256k","-movflags","+faststart",target])
        if report:
            report("書き出した動画の尺を確認 / Verifying exported video")
        if inspect_clip(target)[2]!=sum(x[2] for x in plan["segments"]):
            raise ValueError("書き出しのフレーム数が不一致 / Export frame count differs")
        if match:
            joined=video_info(target)
            if not joined["cfr"] or Fraction(joined["fps"])!=fps or signature(joined)!=signature(reference):
                raise ValueError(f"{reference_label} · 結合結果が基準の形式・FPSと一致しません / Final stream does not match the reference")
        os.replace(target,output)
    return {"encoding":mode, "copied_clips":copied,"colored_clips":colored,
            "reencoded_clips":converted, "size":[w,h], "fps":plan["fps"],
            "audio":"continuous master encoded once to AAC 256k"}
