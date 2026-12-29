"""Per-scene display effects. The empty object is the identity transform."""
import json
import math
from pathlib import Path

LIMITS = {"mono": (0, 100), "sepia": (0, 100), "hue": (-180, 180), "temperature": (-150, 150),
          "saturation": (-100, 100), "gamma": (-100, 100),
          "brightness": (-100, 100), "contrast": (-100, 100),
          "soft_fine": (0, 100), "soft": (0, 100), "vignette": (0, 100), "flip_horizontal": (0, 1)}
MASK = Path(__file__).parent / "static" / "scene-vignette.png"
SEPIA = ((.393,.769,.189), (.349,.686,.168), (.272,.534,.131))
LUMA = (.2126,.7152,.0722)
SOFT_RADII = (("soft_fine",.003), ("soft",.012))


def normalize(values):
    if not isinstance(values, dict) or any(
        key not in LIMITS or type(value) is not int or not LIMITS[key][0] <= value <= LIMITS[key][1]
        for key, value in values.items()
    ):
        raise ValueError("カラーの設定値を確認してください / Invalid scene color settings")
    result = {key: values[key] for key in LIMITS if values.get(key)}
    # Old scenes used a positive grayscale amount at this exact point in the chain.
    if "mono" in result:
        if "saturation" in result:
            raise ValueError("モノクロと彩度は同時に指定できません / Conflicting saturation settings")
        result["saturation"] = -result.pop("mono")
    return result


RETRO_LOOKS = ("none", "kodacolor", "agfacolor", "showa", "cinema", "vhs", "heisei", "crt", "show",
               "archive", "mono_tv", "classic",
               "teal", "silver", "slate", "pastel", "amber", "moon", "neon", "aqua", "rose", "scarlet", "ink")
RETRO_PRESETS = (*RETRO_LOOKS, "old_lens", "halation")
RETRO_EFFECTS = ("aberration", "halation", "red_bleed", "tape", "tube", "edge")
RETRO_EXTRA_OPTICS = ("lens_soft", "lens_shade", "flare")


def retro(values):
    """Freeze the actual recipe. Preset names never supply missing settings on load."""
    if values == {}:
        return ()
    knobs = ("strength", "tone_strength", *RETRO_EFFECTS)
    if (not isinstance(values, dict)
            or set(values).difference(RETRO_EXTRA_OPTICS) != {"version", "enabled", "preset", "tone", *knobs}
            or type(values.get("version")) is not int or values["version"] != 1
            or type(values.get("enabled")) is not bool
            or values.get("preset") not in RETRO_PRESETS or values.get("tone") not in RETRO_LOOKS
            or any(type(values.get(k, 0)) is not int or not 0 <= values.get(k, 0) <= (150 if k == "strength" else 100)
                   for k in (*knobs, *RETRO_EXTRA_OPTICS))):
        raise ValueError("映像プリセットの設定値を確認してください / Invalid retro settings (video preset)")
    return tuple(sorted(values.items()))


def retro_active(recipe):
    r = dict(recipe)
    return bool(r and r["enabled"] and r["strength"] and
                ((r["tone"] != "none" and r["tone_strength"]) or
                 any(r.get(k) for k in (*RETRO_EFFECTS, *RETRO_EXTRA_OPTICS))))


def effects(values):
    """Validate before saving or compiling. Only bounded integers reach FFmpeg."""
    def invalid():
        raise ValueError("エフェクトの設定値を確認してください / Invalid clip effects")
    if not isinstance(values,dict):
        invalid()
    result = []
    for key,settings in sorted(values.items()):
        if not isinstance(settings,dict):
            invalid()
        if key=="camera":
            if settings.get("ease") not in ("linear","smooth"):
                invalid()
            fields = {axis+side:limits for axis,limits in (("zoom",(100,400)),("x",(0,100)),("y",(0,100)))
                      for side in ("Start","End")}
        elif key in ("soft","brightness","saturation") and settings.get("mode") in ("in","out","both","full"):
            fields = dict(start=LIMITS[key],end=LIMITS[key],inFrames=(1,9999),outFrames=(1,9999))
        else:
            invalid()
        if len(settings)!=len(fields)+1 or any(type(settings.get(k)) is not int or not lo<=settings[k]<=hi
                                               for k,(lo,hi) in fields.items()):
            invalid()
        result.append((key,tuple(sorted(settings.items()))))
    return tuple(result)


def has_grade(options):
    return bool(options.get("color") or options.get("global_color") or options.get("effects") or options.get("retro"))


def ensure_schema(c):
    if "scene_color" not in {r[1] for r in c.execute("PRAGMA table_info(cuts)")}:
        c.execute("ALTER TABLE cuts ADD COLUMN scene_color TEXT NOT NULL DEFAULT '{}'")


def read(row):
    return normalize(json.loads(row["scene_color"])) if "scene_color" in row.keys() else {}


def save(c, pid, cut, values, original):
    updated = normalize(values)
    row = c.execute("SELECT * FROM cuts WHERE pid=? AND id=? AND archived=0", (pid, cut)).fetchone()
    if not row or read(row) != normalize(original):
        raise ValueError("シーンが更新されています。開き直してください / Scene changed. Reopen the color settings.")
    if updated == read(row):
        return
    changed = c.execute("UPDATE cuts SET scene_color=? WHERE pid=? AND id=? AND archived=0 AND scene_color=?",
                        (json.dumps(updated),pid,cut,row["scene_color"])).rowcount
    if not changed:
        raise ValueError("シーンが更新されています。開き直してください / Scene changed. Reopen the color settings.")


def _mix(matrix, amount):
    return [[amount*value + (1-amount if i == j else 0) for j,value in enumerate(row)]
            for i,row in enumerate(matrix)]


def mix_matrix(matrix, amount=1):
    return "colorchannelmixer=" + ":".join(
        f"{'rgb'[i]}{'rgb'[j]}={value:.9f}"
        for i,row in enumerate(_mix(matrix,amount)) for j,value in enumerate(row))


def color_matrices(values):
    """Both renderers clamp after each matrix. Combining matrices would lose that clipping."""
    if "temperature" in values:
        shift = .003 * values["temperature"]
        scale = min(1, 1.3 / (1 + abs(shift)))
        yield "temperature", [[(1+shift)*scale,0,0], [0,scale,0], [0,0,(1-shift)*scale]]
    if "saturation" in values:
        yield "saturation", _mix([LUMA]*3, -values["saturation"]/100)
    if "sepia" in values:
        yield "sepia", _mix(SEPIA, values["sepia"]/100)
    if "hue" in values:
        angle = math.radians(values["hue"])
        a, b = math.cos(angle), math.sin(angle)
        yield "hue", [
            [.213+.787*a-.213*b, .715-.715*a-.715*b, .072-.072*a+.928*b],
            [.213-.213*a+.143*b, .715+.285*a+.14*b, .072-.072*a-.283*b],
            [.213-.213*a-.787*b, .715-.715*a+.715*b, .072+.928*a+.072*b]]


def _filters(values):
    grading = [mix_matrix(matrix) for _,matrix in color_matrices(values)]
    for key in ("brightness","contrast"):
        if key in values:
            factor = 1 + values[key]/100
            expr = f"val*{factor}" if key == "brightness" else f"(val-maxval/2)*{factor}+maxval/2"
            grading.append("lutrgb="+":".join(c+"="+expr for c in "rgb"))
    if "gamma" in values:
        exponent = 2 ** (-values["gamma"]/100)
        grading.append("lutrgb="+":".join(f"{c}=maxval*(val/maxval)^{exponent}" for c in "rgb"))
    if values.get("flip_horizontal"):
        grading.append("hflip")
    return grading


def _animation(options, fps, lead, *, glsl=False):
    # Measure from the trimmed placement, never from a fragment exposed by a cut-in.
    fx = {k:dict(v) for k,v in effects(options.get("effects",{}))}
    if not fx:
        return "", {}
    window = options["effect_window"]
    start,end,at,rate = (int(window[k]) for k in ("start","end","at","fps"))
    span = end-start-1
    first = round(start*fps/rate)
    length = round(end*fps/rate)-first-1
    offset = round(at*fps/rate)-first-lead
    def progress(clock):
        if span<=0 or length<=0:
            return "0"
        return f"clip(({clock}+({offset}))/{length},0,1)"
    camera = ""
    if "camera" in fx:
        c = fx.pop("camera")
        # perspective counts the current output frame starting at one.
        t = progress("on-1")
        if c["ease"]=="smooth":
            t = f"({t}*{t}*(3-2*{t}))"
        def axis(k):
            a,b = c[k+"Start"],c[k+"End"]
            return f"({a}+({b-a})*{t})" if a!=b else str(a)
        zoom,x,y = axis("zoom"),axis("x"),axis("y")
        if options.get("color",{}).get("flip_horizontal"):
            x = f"(100-{x})"
        corners = []
        for i in range(4):
            for key,size,pos,edge in (("x","W",x,i%2),("y","H",y,i//2)):
                corners.append(f"{key}{i}='{size}*((1-100/{zoom})*{pos}/100+{edge}*100/{zoom})'")
        camera = ",perspective=eval=frame:interpolation=cubic:"+":".join(corners)
    if glsl:
        progress_expr = (f"clamp((studioFrame+({offset}.0))/{length}.0,0.0,1.0)"
                         if span>0 and length>0 else "0.0")
    else:
        progress_expr = progress(f"round(T*{fps})")
    curves = {}
    for key,e in fx.items():
        normal = 0 if key=="brightness" else normalize(options.get("color",{})).get(key,0)
        a,b,mode = e["start"],e["end"],e["mode"]
        if mode=="full":
            value = f"{a}+({b-a})*{progress_expr}"
        elif span<=0:
            value = str(b if mode=="out" else a)
        else:
            head = 0 if mode=="out" else e["inFrames"]
            tail = 0 if mode=="in" else e["outFrames"]
            duration = max(span,head+tail)
            value = str(normal)
            if head:
                value += f"+({a-normal})*max(0,1-{progress_expr}*{duration}/{head})"
            if tail:
                value += f"+({b-normal})*max(0,1-(1-{progress_expr})*{duration}/{tail})"
        curves[key] = f"(({value})/100.0)" if glsl else f"(({value})/100)"
    return camera,curves


def frame_output(width,height,size,sar):
    """Size each plate before compositing transitions, with no additional resampling."""
    w,h=size
    crop=""
    if width>w or height>h:
        crop=f"crop={min(width,w)}:{min(height,h)}:(iw-ow)/2:(ih-oh)/2:exact=1,"
    return f"{crop}pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar={sar}"


def graph(values, width, height, temporal, size, fps, sar, matrix, color_range, frame_tags, pix_fmt,
          options=None, lead=0, *, retro_filter=None, gpu_filter=None):
    """Frame -> placement grade -> MV grade -> retro -> black/white fade -> letterbox."""
    options = options or {}
    master = normalize(options.get("global_color",{}))
    camera,curves = _animation(options,fps,lead)
    delivery=frame_output(width,height,size,sar)+","+frame_tags+"[v]"
    if options.get("retro") and not (retro_filter or gpu_filter):
        raise ValueError("映像プリセットの描画処理がありません / Missing video preset filter")
    rgb=f"[0:v]{temporal},scale={width}:{height}:flags=lanczos:out_range=pc{camera},format=gbrp16le"
    yuv=f"scale=out_color_matrix={matrix}:in_range=pc:out_range={color_range},format={pix_fmt},{delivery}"
    if gpu_filter:
        return [], f"{rgb},{gpu_filter},{yuv}"
    if values=={"flip_horizontal":1} and not (master or camera or curves or retro_filter):
        return [], (f"[0:v]{temporal},scale={width}:{height}:flags=lanczos:out_color_matrix={matrix}:out_range={color_range},"
                    f"format={pix_fmt},hflip,{delivery}")
    parts = [rgb+"[base]"]
    inputs = []
    current = "base"
    def apply(filters):
        nonlocal current
        if filters:
            nxt = f"grade{len(parts)}"
            parts.append(f"[{current}]"+",".join(filters)+f"[{nxt}]")
            current = nxt
    def mix(filter_b,expression):
        nonlocal current
        n = len(parts)
        parts.extend([f"[{current}]split[keep{n}][copy{n}]",f"[copy{n}]{filter_b}[mix{n}]",
                      f"[keep{n}][mix{n}]blend={expression}[grade{n}]"])
        current = f"grade{n}"
    for grade,animated in ((values,curves),(master,{})):
        if not (grade or animated):
            continue
        # As in SceneColorView, blend the small-radius pass first. Existing
        # soft animations continue to control only the original wider pass.
        for key,scale in SOFT_RADII:
            if not grade.get(key) and key not in animated:
                continue
            # FFmpeg's normal opacity is the weight of A (the sharp picture).
            expr = ("all_expr='A+(B-A)*"+animated[key]+"'" if key in animated else
                    f"all_mode=normal:all_opacity={(100-grade[key])/100}")
            mix(f"gblur=sigma={min(width,height)*scale}:steps=4",expr)
        if "saturation" in animated:
            # Interpolate against the individual grade. A monochrome endpoint
            # also suppresses that grade's sepia tint, as in Clip Studio Web.
            grade = dict(grade)
            apply(_filters({"temperature":grade.pop("temperature")} if "temperature" in grade else {}))
            sat = animated["saturation"]
            normal = grade.pop("saturation",0)/100
            mix(mix_matrix([LUMA]*3),f"all_expr='clip(A+(A-B)*{sat},0,65535)'")
            if grade.get("sepia") and normal>-1:
                amount = grade.pop("sepia")/100
                # Full sepia can exceed white. Keep headroom in the 16-bit
                # intermediate and clamp only after blending, as in CSS sepia().
                half_sepia = [[v/2 for v in row] for row in SEPIA]
                mix(mix_matrix(half_sepia),
                    f"all_expr='clip(A+(2*B-A)*{amount}*min(1,(1+{sat})/{1+normal}),0,65535)'")
        apply(_filters(grade))
        if grade.get("vignette"):
            amount = grade["vignette"]/100
            slot = inputs.count("-i")+1
            inputs.extend(["-framerate",fps,"-i",MASK])
            parts.extend([f"[{slot}:v]scale={width}:{height}:flags=bilinear,format=gbrp16le[mask{slot}]",
                          f"[{current}][mask{slot}]blend=all_expr='A*(1-{amount}+{amount}*B/65535)'[shaded{slot}]"])
            current = f"shaded{slot}"
    if retro_filter:
        apply([retro_filter])
    if "brightness" in curves:
        mix("null",f"all_expr='st(0,{curves['brightness']});A*(1-abs(ld(0)))+65535*max(ld(0),0)'")
    parts.append(f"[{current}]{yuv}")
    return inputs, ";".join(parts)
