"""Shared Studio / standalone ComfyUI node delivery settings. No app imports."""
from fractions import Fraction
from math import gcd


def contained_size(width, height, ow, oh):
    """Keep the full source and round to even dimensions for H.264 4:2:0."""
    ratio = min(ow / width, oh / height)
    return [max(2, round(n * ratio / 2) * 2) for n in (width, height)]


def center_crop(width, height, ow, oh):
    """Largest integer rectangle of the target aspect, as in Generator."""
    divisor = gcd(ow, oh)
    a, b = ow // divisor, oh // divisor
    units = min(width // a, height // b)
    if not units or divisor > units * 4:
        raise ValueError("中央切り抜き後の4倍を超えます。出力を小さくしてください / Target exceeds 4x after center crop")
    cw, ch = a * units, b * units
    return (width - cw) // 2, (height - ch) // 2, cw, ch


DEFAULT_QUALITY = {"mode": "crf", "value": 16}


def video_quality(raw=None):
    """CRF / CQP are integers. Store bitrates in kbps, independent of locale."""
    if raw is None:
        return DEFAULT_QUALITY.copy()
    if not isinstance(raw, dict):
        raise ValueError("Invalid video quality")
    mode, value = raw.get("mode"), raw.get("value")
    if mode in ("crf", "cqp"):
        bounds = 0, 51
    elif mode in ("vbr", "cbr"):
        bounds = 100, 200000
    else:
        raise ValueError("映像の指定方式を確認 / Unknown video rate control")
    if type(value) is not int or not bounds[0] <= value <= bounds[1]:
        raise ValueError("CRF・CQPは整数0～51、ビットレートは0.1～200 Mbps / Invalid quality or bitrate")
    return {"mode": mode, "value": value}


def delivery_args(fps, crf=16, size=None, *, reference_level=None, quality=None):
    """A fixed H.264 delivery contract shared by upscaling and gap generation."""
    rate=Fraction(str(fps))
    level=["-level:v",reference_level or "4.2"]
    if size and not reference_level:
        blocks=((size[0]+15)//16)*((size[1]+15)//16)
        if blocks>8704 or blocks*rate>522240:
            level=[]  # Let libx264 signal the level required by this larger output.
    params="open-gop=0:force-cfr=1"
    profile="high"
    rc=["-crf",str(crf)]
    if quality is not None:
        q=video_quality(quality)
        mode,value=q["mode"],q["value"]
        if mode in ("crf","cqp"):
            rc=["-crf" if mode=="crf" else "-qp",str(value)]
            if value==0:
                profile="high444"  # x264 lossless requires High 4:4:4 Predictive even for 4:2:0.
        else:
            bitrate=f"{value}k"
            rc=["-b:v",bitrate]
            if value>62500 and not reference_level:
                level=[]
            if mode=="cbr":
                rc+=["-minrate",bitrate,"-maxrate",bitrate,"-bufsize",bitrate]
                params+=":nal-hrd=cbr:vbv-init=1"
    return ["-c:v","libx264","-preset","medium",*rc,"-pix_fmt","yuv420p",
            "-profile:v",profile,*level,"-g",str(round(float(rate)*2)),
            "-keyint_min",str(round(float(rate)*2)),"-sc_threshold","0",
            "-x264-params",params,"-colorspace","bt709",
            "-color_primaries","bt709","-color_trc","bt709","-color_range","tv",
            "-video_track_timescale",str(rate.numerator*1000)]
