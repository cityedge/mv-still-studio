"""Compile the preview's SDR grade into one multi-pass libplacebo filter."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re

import scene_color


DEVICE = ("-init_hw_device", "vulkan=retro", "-filter_hw_device", "retro")
REQUIREMENTS = ("映像プリセットの描画にはlibplacebo対応のFFmpegとVulkan対応のGPU・ドライバーが必要です。"
                "通常の書き出しに戻すには、全体と各クリップの映像プリセットをオフにして保存してください。"
                " / Video presets require FFmpeg with libplacebo and a Vulkan GPU driver. "
                "Disable both global and clip presets to export without them.")


@lru_cache(maxsize=1)
def _blocks():
    # Read only marked, static GLSL. Project data supplies bounded numbers,
    # never shader text, texture bindings or paths.
    text = (Path(__file__).parent / "static" / "retro-gl.js").read_text(encoding="utf-8")
    parts = dict(re.findall(r"^// STUDIO (\w+)\n(.*?)^// END STUDIO$", text, re.M | re.S))
    if set(parts) != {"common", "optics", "stock", "videotape", "signal", "chroma", "finish"}:
        raise ValueError("映像プリセットの描画ファイルを確認してください / Missing video preset shader blocks")
    return parts


def shader(values, portrait):
    r = dict(scene_color.retro(values))
    look = scene_color.RETRO_LOOKS.index(r["tone"])
    parameters = ["const int look=%d;" % look]
    for key in ("strength", "tone_strength", *scene_color.RETRO_EFFECTS, *scene_color.RETRO_EXTRA_OPTICS):
        parameters.append(f"const float {key}={r.get(key, 0)/100:.2f};")
    blocks = _blocks()
    passes = []

    def stage(name, source, save=None, size=None):
        bindings = ["HOOKED", source]
        lines = ["//!HOOK MAIN"]
        if name == "finish" and r["tube"]:
            bindings += ["TV_SIGNAL", "TV_CHROMA"]
        lines.extend("//!BIND " + key for key in dict.fromkeys(bindings))
        if save:
            lines.append("//!SAVE " + save)
        if size:
            lines.extend([f"//!WIDTH {size[0]}", f"//!HEIGHT {size[1]}"])
        lines.extend(parameters)
        if name == "optics" and r.get("flare"):
            lines.append("#define STUDIO_WIDE_GLOW")
        if size:
            lines.append(f"const vec2 destination=vec2({size[0]},{size[1]});")
        lines.extend([f"vec2 pictureSize(){{return {source}_size;}}",
                      f"vec3 sampleRGB(vec2 p){{return {source}_tex(p).rgb;}}"])
        if name == "finish":
            signal, chroma = ("TV_SIGNAL", "TV_CHROMA") if r["tube"] else (source, source)
            lines.extend([f"vec2 signalSize(){{return {signal}_size;}}",
                          f"vec3 readSignal(vec2 p){{return {signal}_tex(p).rgb;}}",
                          f"vec3 readChroma(vec2 p){{return {chroma}_tex(p).rgb;}}",
                          "vec3 readOriginal(vec2 p){return HOOKED_tex(p).rgb;}"])
        lines.extend([blocks["common"], blocks[name], "vec4 hook(){return filterPixel(HOOKED_pos);}"])
        passes.append("\n".join(lines))
        return save

    current = "HOOKED"
    if (1 <= look <= 4 or r["aberration"] or r["red_bleed"]
            or any(r.get(k) for k in scene_color.RETRO_EXTRA_OPTICS)
            or r["halation"] and (not 6 <= look <= 8 or r["tone_strength"] < 100)):
        current = stage("optics", current, "LENS")
    if look >= 9 and r["tone_strength"]:
        current = stage("stock", current, "STOCK")
    if r["tape"] or look == 5:
        current = stage("videotape", current, "TAPE")
    if r["tube"]:
        x, y = (384, 560) if portrait else (560, 384)
        stage("signal", current, "TV_SIGNAL", (x,y))
        stage("chroma", "TV_SIGNAL", "TV_CHROMA", (x//4,y//2))
    stage("finish", current)
    return "\n\n".join(passes) + "\n"


def grade(work, values, width, height):
    """Called while preparing jobs, before workers start. Share per-export files."""
    return shader_filter(work, shader(values, height > width))


def shader_filter(work, text):
    source = text.encode("utf-8")
    path = work / ("retro-" + sha256(source).hexdigest()[:16] + ".glsl")
    if not path.exists():
        path.write_bytes(source)
    # Escape AVOption delimiters, then quote that string for the filter graph.
    name = re.sub(r"([':\\])", r"\\\1", path.resolve().as_posix()).replace("'", "'\\''")
    return ("setparams=range=full:colorspace=gbr:color_trc=bt709:color_primaries=bt709,"
            "hwupload,libplacebo=format=gbrp16le:peak_detect=0:deband=0:"
            f"custom_shader_path='{name}',hwdownload,format=gbrp16le")
