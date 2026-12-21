"""Per-scene display effects. The empty object is the identity transform."""
import json
import math
from pathlib import Path

LIMITS = {"mono": (0, 100), "sepia": (0, 100), "hue": (-180, 180), "temperature": (-150, 150),
          "saturation": (-100, 100), "gamma": (-100, 100),
          "brightness": (-100, 100), "contrast": (-100, 100),
          "soft": (0, 100), "vignette": (0, 100), "flip_horizontal": (0, 1)}
MASK = Path(__file__).parent / "static" / "scene-vignette.png"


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


def mix_matrix(matrix, amount=1):
    terms = []
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            coefficient = amount*value + (1-amount if i == j else 0)
            terms.append(f"{'rgb'[i]}{'rgb'[j]}={coefficient:.9f}")
    return "colorchannelmixer=" + ":".join(terms)


def graph(values, width, height, temporal, size, fps, sar, matrix, color_range, frame_tags, pix_fmt):
    """Grade fitted picture pixels, then pad the delivery frame. Operate in nonlinear RGB."""
    delivery=f"pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2,setsar={sar},{frame_tags}[v]"
    if values == {"flip_horizontal": 1}:
        # Mirroring by itself needs no RGB grading round trip.
        return [], (f"[0:v]{temporal},scale={width}:{height}:flags=lanczos:out_color_matrix={matrix}:out_range={color_range},"
                    f"format={pix_fmt},hflip,{delivery}")
    parts = [f"[0:v]{temporal},scale={width}:{height}:flags=lanczos:out_range=pc,format=gbrp16le[base]"]
    current = "base"
    soft = values.get("soft", 0) / 100
    if soft:
        sigma = min(width, height)*.012
        parts.extend(["[base]split[sharp][copy]", f"[copy]gblur=sigma={sigma}:steps=4[blurred]",
                      f"[blurred][sharp]blend=all_mode=normal:all_opacity={soft}[soft]"])
        current = "soft"

    grading = []
    if "temperature" in values:
        shift = .003 * values["temperature"]
        scale = min(1, 1.3 / (1 + abs(shift)))
        grading.append(mix_matrix([[(1+shift)*scale,0,0], [0,scale,0], [0,0,(1-shift)*scale]]))
    if "saturation" in values:
        grading.append(mix_matrix([[.2126,.7152,.0722]]*3, -values["saturation"]/100))
    if "sepia" in values:
        grading.append(mix_matrix([[.393,.769,.189],[.349,.686,.168],[.272,.534,.131]], values["sepia"]/100))
    if "hue" in values:
        angle = math.radians(values["hue"])
        a, b = math.cos(angle), math.sin(angle)
        grading.append(mix_matrix([
            [.213+.787*a-.213*b, .715-.715*a-.715*b, .072-.072*a+.928*b],
            [.213-.213*a+.143*b, .715+.285*a+.14*b, .072-.072*a-.283*b],
            [.213-.213*a-.787*b, .715-.715*a+.715*b, .072+.928*a+.072*b]]))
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
    if grading:
        parts.append(f"[{current}]"+",".join(grading)+"[graded]")
        current = "graded"
    inputs = []
    if "vignette" in values:
        amount = values["vignette"]/100
        # framesync repeats the single mask frame; the picture drives timestamps.
        inputs = ["-framerate", fps, "-i", MASK]
        parts.extend([f"[1:v]scale={width}:{height}:flags=bilinear,format=gbrp16le[mask]",
                      f"[{current}][mask]blend=all_expr='A*(1-{amount}+{amount}*B/65535)'[shaded]"])
        current = "shaded"
    parts.append(f"[{current}]scale=out_color_matrix={matrix}:in_range=pc:out_range={color_range},format={pix_fmt},{delivery}")
    return inputs, ";".join(parts)
