"""Optional SDR grading before the existing H.264 encoder. No project state."""
from functools import lru_cache
import math

import retro_export
import scene_color


def animated(options):
    return any(key != "camera" for key in options.get("effects", {}))


def preferred(options, width, height, frames):
    """Avoid a new Vulkan context when its fixed cost exceeds the filter work."""
    grades = [scene_color.normalize(options.get(key, {})) for key in ("color", "global_color")]
    dynamic = animated(options)
    keys = [key for grade in grades for key in grade if key != "flip_horizontal"]
    if not (keys or dynamic) or min(width, height) > 8192:
        return False
    if options.get("retro"):
        return True  # Already paying for the upload, shader and download.
    # Approximate work in 1080p frames. In particular, short transition plates
    # and a single fixed soft pass are usually faster on the CPU.
    work = width * height * frames / (1920 * 1080)
    if dynamic or "vignette" in keys:
        return work >= 12
    soft = keys.count("soft_fine") + keys.count("soft")
    if soft == 2 and len(keys) == 2:
        return work >= 60
    return work >= 36 and (soft >= 2 or (soft and len(keys) >= 3) or len(keys) >= 5)


def _hook(body, *, bind="", save=""):
    head = "//!HOOK MAIN\n//!BIND HOOKED\n"
    if bind:
        head += "//!BIND " + bind + "\n"
    if save:
        head += "//!SAVE " + save + "\n"
    return head + "vec4 hook(){vec2 p=HOOKED_pos;\n" + body + "\n}\n"


def check_clock(work, run):
    """Require the observed one-based, per-hook counter on *every* channel."""
    source = "".join(_hook(f"vec4 c=HOOKED_tex(p); c.{channel}=float(frame)/32.; return c;")
                     for channel in "rgb")
    effect = retro_export.shader_filter(work, source)
    data = run("ffmpeg", [*retro_export.DEVICE, "-f", "lavfi", "-i", "color=gray:s=96x64:r=24",
                          "-vf", "format=gbrp16le," + effect, "-frames:v", 4,
                          "-pix_fmt", "gbrp16le", "-f", "rawvideo", "-"], timeout=10)
    plane = 96 * 64 * 2
    if len(data) != plane * 3 * 4:
        return False
    for i in range(12):
        counter = int.from_bytes(data[i*plane:i*plane+2], "little") * 32 / 65535
        expected = 3 * (i // 3) + (2, 3, 1)[i % 3]  # planar G, B, R
        if abs(counter - expected) > .1:
            return False
    return True


@lru_cache(maxsize=32)
def _kernel(sigma):
    # Impulse response of the CPU gblur (four forward/backward recursions).
    # Pair adjacent taps using hardware bilinear interpolation.
    radius = 2 * math.ceil(5.5 * sigma / 2)
    center = radius * 2 + 8
    weights = [0.] * (2 * center + 1)
    weights[center] = 1.
    lam = sigma * sigma / 8
    nu = 2 * lam / (1 + 2 * lam + math.sqrt(1 + 4 * lam))
    for _ in range(8):
        for i in range(1, len(weights)):
            weights[i] = (1-nu) * weights[i] + nu * weights[i-1]
        weights.reverse()
    w = weights[center:center+radius+1]
    total = 2 * sum(w) - w[0]
    taps = []
    for i in range(1, radius, 2):
        weight = w[i] + w[i+1]
        taps.append(f"vec2({i + w[i+1]/weight:.10f},{weight/total:.10f})")
    return w[0] / total, len(taps), ",".join(taps)


def _blur(sigma, strength, slot):
    center, count, offsets = _kernel(sigma)
    name = f"SOFT{slot}"

    def axis(tex, direction):
        return f"""vec2 stepUV=vec2({direction})/{tex}_size;
        const vec2 offsets[{count}]=vec2[]({offsets});
        vec3 c={tex}_tex(p).rgb*{center:.10f};
        for(int j=0;j<{count};j++){{
            vec2 dx=offsets[j].x*stepUV;
            c+=({tex}_tex(p+dx).rgb+{tex}_tex(p-dx).rgb)*offsets[j].y;
        }}"""

    return (_hook(axis("HOOKED", "1.,0.") + "return vec4(c,1.);", save=name)
            + _hook(axis(name, "0.,1.") + f"return vec4(mix(HOOKED_tex(p).rgb,c,{strength}),1.);", bind=name))


@lru_cache(maxsize=1)
def _vignette():
    from PIL import Image
    with Image.open(scene_color.MASK) as mask:
        return (f"//!TEXTURE VMASK\n//!SIZE {mask.width} {mask.height}\n//!FORMAT r8\n"
                "//!FILTER LINEAR\n//!BORDER CLAMP\n" + mask.convert("L").tobytes().hex() + "\n")


def _vector(row):
    return "vec3(" + ",".join(f"{v:.9f}" for v in row) + ")"


def _matrix(rows):
    return "vec3(" + ",".join(f"dot(c,{_vector(row)})" for row in rows) + ")"


def _color(grade, saturation):
    pos = "vec2(1.-p.x,p.y)" if grade.get("flip_horizontal") else "p"
    lines = [f"vec3 c=HOOKED_tex({pos}).rgb;"]

    def apply(expr):
        lines.append(f"c=clamp({expr},0.,1.);")

    # A saturation curve replaces the fixed value, and still needs a step
    # when neutral saturation was omitted from the normalized settings.
    normal = grade.get("saturation", 0)
    if saturation:
        grade = dict(grade, saturation=normal)
    for key, matrix in scene_color.color_matrices(grade):
        if saturation and key == "saturation":
            lines.append(f"float sat={saturation};")
            apply(f"mix(vec3(dot(c,{_vector(scene_color.LUMA)})),c,1.+sat)")
        elif saturation and key == "sepia" and normal > -100:
            apply(f"mix(c,{_matrix(scene_color.SEPIA)},{grade[key]/100:.2f}*min(1.,(1.+sat)/{1+normal/100:.2f}))")
        else:
            apply(_matrix(matrix))
    if "brightness" in grade:
        apply(f"c*{1+grade['brightness']/100:.2f}")
    if "contrast" in grade:
        apply(f"(c-.5)*{1+grade['contrast']/100:.2f}+.5")
    if "gamma" in grade:
        apply(f"pow(c,vec3({2**(-grade['gamma']/100):.10f}))")
    if "vignette" in grade:
        apply(f"c*mix(1.,texture(VMASK,p).r,{grade['vignette']/100:.2f})")
    if len(lines) == 1 and pos == "p":
        return ""
    return _hook("\n".join(lines) + "\nreturn vec4(c,1.);", bind="VMASK" if "vignette" in grade else "")


def shader(options, width, height, fps, lead):
    """Build one upload/download chain in the same order as scene_color.graph."""
    _, curves = scene_color._animation(options, fps, lead, glsl=True)
    passes = []
    mask = False
    for i, key in enumerate(("color", "global_color")):
        grade = scene_color.normalize(options.get(key, {}))
        motion = {} if i else curves
        for j, (name, radius) in enumerate(scene_color.SOFT_RADII):
            if name in grade or name in motion:
                strength = motion.get(name, f"{grade.get(name,0)/100:.2f}")
                passes.append(_blur(min(width, height) * radius, strength, i*2+j))
        mask |= "vignette" in grade
        passes.append(_color(grade, motion.get("saturation")))
    if options.get("retro"):
        passes.append(retro_export.shader(options["retro"], height > width))
    if "brightness" in curves:
        passes.append(_hook(f"float a={curves['brightness']};"
                            "return vec4(HOOKED_tex(p).rgb*(1.-abs(a))+max(a,0.),1.);"))
    source = "".join(passes)
    if curves:
        # check_clock verified this build. Include SAVE and retro passes.
        count = source.count("//!HOOK MAIN")
        source = source.replace("studioFrame", f"floor((float(frame)-1.)/{count}.0)")
    return (_vignette() if mask else "") + source
