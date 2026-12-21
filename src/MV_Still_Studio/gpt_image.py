"""Optional Images API renderer. Credentials never enter project settings or snapshots."""
import base64
import ctypes
import hashlib
import io
import json
import math
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps


PROFILE = "gpt-image-2.6"
TARGET = "MVStillStudio-OpenAI"
DEFAULT = "flare-high"
PRESETS = ("flare-high", "sunburst-medium", "sunburst-high", "sunburst-xhigh")
DEFAULT_SIZE = [1280, 720]
SETTING = 5
MISSING = "画像生成設定でOpenAI APIキーを登録してください / Set your OpenAI API key in Image settings"


def vault(action="read", key=""):
    if os.name != "nt":
        raise ValueError("Windows 資格情報マネージャーが必要です / Windows Credential Manager required")
    from ctypes import wintypes as w

    class Credential(ctypes.Structure):
        _fields_ = [("flags", w.DWORD), ("kind", w.DWORD), ("name", w.LPWSTR),
                    ("comment", w.LPWSTR), ("modified", w.FILETIME), ("size", w.DWORD),
                    ("blob", ctypes.c_void_p), ("persist", w.DWORD), ("count", w.DWORD),
                    ("attrs", ctypes.c_void_p), ("alias", w.LPWSTR), ("user", w.LPWSTR)]

    api = ctypes.WinDLL("advapi32", use_last_error=True)
    ptr = ctypes.POINTER(Credential)()
    api.CredReadW.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(type(ptr)))
    api.CredFree.argtypes = (ctypes.c_void_p,)
    api.CredFree.restype = None
    api.CredWriteW.argtypes = (ctypes.POINTER(Credential), w.DWORD)
    api.CredDeleteW.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD)
    if action == "save":
        if not isinstance(key, str) or not re.fullmatch(r"sk-[a-zA-Z0-9_-]{12,1000}", key.strip()) or key.strip().startswith("sk-admin"):
            raise ValueError("プロジェクト用のAPIキーを確認してください / Check your project API key")
        data = key.strip().encode("utf-16-le")
        buf = ctypes.create_string_buffer(data)
        item = Credential(kind=1, name=TARGET, user="OpenAI", size=len(data),
                          blob=ctypes.cast(buf, ctypes.c_void_p), persist=2)
        if api.CredWriteW(ctypes.byref(item), 0):
            return
    elif action == "remove":
        if api.CredDeleteW(TARGET, 1, 0) or ctypes.get_last_error() == 1168:
            return
    elif action == "read":
        if api.CredReadW(TARGET, 1, 0, ctypes.byref(ptr)):
            try:
                return ctypes.string_at(ptr.contents.blob, ptr.contents.size).decode(
                    "utf-16-le", errors="replace").strip().rstrip("\0")
            finally:
                api.CredFree(ptr)
        if ctypes.get_last_error() == 1168:
            return ""
    else:
        raise ValueError("Invalid credential operation")
    raise ValueError(f"Windows 資格情報へのアクセス失敗 / Credential Manager error {ctypes.get_last_error()}")


def registered():
    try:
        return bool(vault())
    except (OSError, ValueError):
        return False


def preset(c):
    row = c.execute("SELECT config FROM settings WHERE id=?", (SETTING,)).fetchone()
    value = json.loads(row[0]).get("preset") if row else None
    return value if value in PRESETS else DEFAULT


def api_size(size):
    """GPT has its own native raster. Only inherit the project aspect ratio."""
    w,h = size
    divisor = math.gcd(w,h)
    a,b = w // divisor, h // divisor
    if (a,b) == (16,9): return [1280,720]
    if (a,b) == (9,16): return [720,1280]
    if a == b: return [1024,1024]
    step = 16 * math.ceil(math.sqrt(921600 / (a*b)) / 16)
    if max(a,b) > 3*min(a,b) or max(a,b)*step > 3840 or a*b*step*step > 8294400:
        raise ValueError("GPT Imageではこの画面比を使えません。画像サイズを変更 / Unsupported GPT Image aspect ratio")
    return [a*step, b*step]


def config(c, size=None):
    size = api_size(size or DEFAULT_SIZE)
    model, quality = preset(c).split("-")
    return dict(profile=PROFILE, model=PROFILE+"-"+model, quality=quality, still_size=size)


def output_estimate(cfg):
    w,h = cfg["still_size"]
    quality = cfg["quality"]
    # Observed output tokens for 1280 × 720, five samples per preset.
    if (w,h) == (1280,720):
        tokens = 948 if cfg["model"].endswith("-flare") else {"medium":812, "high":947, "xhigh":1683}[quality]
        return tokens * 30 / 1e6
    edge = {"medium":24, "high":48, "xhigh":64}[quality]
    units = edge * round(edge * min(w,h)/max(w,h))
    tokens = math.ceil(units*(2000000+w*h)/4000000)
    return math.ceil(tokens * (3.3 if quality == "medium" else 1)) * 30 / 1e6


class Quote(Exception):
    """Raised inside the transaction to roll back editor changes and the tentative batch."""


def confirm(requests, supplied):
    if not requests:
        return
    digest = hashlib.sha256(json.dumps(requests, sort_keys=True).encode()).hexdigest()
    if supplied != digest:
        cfg = requests[0]["config"]
        raise Quote(dict(digest=digest, config=cfg, count=len(requests),
                         refs=sum(len(item["sources"]) for item in requests),
                         output_usd=round(output_estimate(cfg)*len(requests), 6),
                         scenes=list(dict.fromkeys(item["cut"] for item in requests))))


def usage_info(usage):
    parts = usage.get("input_tokens_details") or {}
    out = usage.get("output_tokens_details") or {}
    result = dict(text=parts.get("text_tokens"), images=parts.get("image_tokens"),
                  output=out.get("image_tokens", usage.get("output_tokens")))
    if (all(type(x) is int and x >= 0 for x in result.values())
            and usage.get("input_tokens", result["text"]+result["images"]) == result["text"]+result["images"]
            and usage.get("output_tokens", result["output"]) == result["output"]
            and not usage.get("cached_tokens") and not parts.get("cached_tokens")):
        result["usd"] = (result["text"]*5 + result["images"]*8 + result["output"]*30) / 1e6
    return result


def totals(c, pid):
    row = c.execute("""SELECT count(*), count(json_extract(snapshot,'$.gpt_usage.usd')),
                     sum(json_extract(snapshot,'$.gpt_usage.usd')) FROM takes
                     WHERE pid=? AND json_type(snapshot,'$.gpt_usage')='object'""", (pid,)).fetchone()
    return dict(count=row[0], priced=row[1], usd=row[2] or 0)


def png(image):
    out = io.BytesIO()
    image.info.clear()
    image.save(out, "PNG")
    return out.getvalue()


def reference(root, path):
    if not path.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError("作品外の画像は送信できません / Image outside project")
    with Image.open(path) as src:
        if src.format not in ("PNG","JPEG","WEBP") or getattr(src, "is_animated", False):
            raise ValueError("PNG・JPEG・WebPの静止画を選択 / Use a still PNG, JPEG or WebP")
        # Never send EXIF, local paths, Studio recipes or other embedded text.
        raw = png(ImageOps.exif_transpose(src).convert("RGBA" if "A" in src.getbands() or "transparency" in src.info else "RGB"))
    url = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
    if len(url) > 20971520:
        raise ValueError("参照画像が大きすぎます / Reference image too large")
    return {"image_url":url}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def send(payload):
    key = vault()
    if not key:
        raise ValueError(MISSING)
    endpoint = "edits" if "images" in payload else "generations"
    req = urllib.request.Request("https://api.openai.com/v1/images/"+endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization":"Bearer "+key, "Content-Type":"application/json"})
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=420) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        # Do not echo request headers or service error bodies (may contain key fragments).
        msg = {400:"入力内容・画像形式を確認 / Check prompt and images",
               401:"APIキーを確認 / Check API key", 403:"組織とモデル権限を確認 / Check project access",
               429:"残高・利用制限を確認 / Check credits and rate limits"}.get(e.code, "利用履歴を確認 / Check usage")
        raise ValueError(f"OpenAI HTTP {e.code} · {msg}") from None
    except Exception:
        raise ValueError("API応答を確認できません。再生成前に利用履歴を確認 / No confirmed response. Check usage before retrying.") from None


def generate(root, cfg, text, paths, save_usage):
    payload = dict(model=cfg["model"], quality=cfg["quality"], complexity="high", n=1,
                   size="%dx%d" % tuple(cfg["still_size"]), output_format="png",
                   prompt=re.sub(r"<image(\d+)>", r"image \1", text, flags=re.I))
    if paths:
        payload.update(images=[reference(root, path) for path in paths], store=False)
    response = send(payload)
    save_usage(usage_info(response.get("usage") or {}))
    try:
        raw = base64.b64decode(response["data"][0]["b64_json"], validate=True)
        with Image.open(io.BytesIO(raw)) as src:
            if src.format != "PNG" or list(src.size) != cfg["still_size"]:
                raise ValueError
            src.load()
            return raw
    except (KeyError, TypeError, IndexError, OSError, ValueError):
        raise ValueError("API出力が不完全です。再生成前に利用履歴を確認 / Invalid API image. Check usage before retrying.") from None
