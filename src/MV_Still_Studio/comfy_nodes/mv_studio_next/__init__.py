"""MV Studio Next: checkpoints stored inside the owning project folder."""
import json
import os
import re
import uuid
from pathlib import Path

import torch
from safetensors import safe_open
from safetensors.torch import save_file


def cache_path(key):
    path=Path(key)
    if not path.is_absolute(): raise ValueError("Expected an absolute project checkpoint path")
    path=path.resolve()
    if path.suffix!=".safetensors" or path.parent.name!="latents" or path.parent.parent.name!="_studio":
        raise ValueError("Checkpoint must be inside a project's _studio/latents folder")
    return path


def pack(value, tensors):
    if isinstance(value, torch.Tensor):
        key = str(len(tensors))
        tensors[key] = value.detach().to("cpu").contiguous().clone()
        return ["tensor", key]
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        return ["dict", {k: pack(v, tensors) for k, v in value.items()}]
    if isinstance(value, (tuple, list)):
        return ["tuple" if isinstance(value, tuple) else "list", [pack(v, tensors) for v in value]]
    if value is None or isinstance(value, (float, bool, str, int)):
        return ["value", value]
    raise TypeError("Unsupported latent metadata: " + type(value).__name__)


def unpack(node, archive):
    kind, value = node
    if kind == "tensor":
        return archive.get_tensor(value)
    if kind == "dict":
        return {k: unpack(v, archive) for k, v in value.items()}
    if kind in ("list", "tuple"):
        items = [unpack(v, archive) for v in value]
        return tuple(items) if kind == "tuple" else items
    if kind == "value":
        return value
    raise ValueError("Unknown latent field")


class SavePair:
    CATEGORY = "MV Studio"
    FUNCTION = "save"
    RETURN_TYPES = ()
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"video": ("LATENT",), "audio": ("LATENT",), "key": ("STRING",)}}

    def save(self, video, audio, key):
        path = cache_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tensors = {}
        layout = pack((video, audio), tensors)
        temp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
        try:
            save_file(tensors, str(temp), metadata={"mv_studio_v1": json.dumps(layout)})
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        return {"ui": {"mv_cache": [str(path)]}, "result": ()}


class LoadPair:
    CATEGORY = "MV Studio"
    FUNCTION = "load"
    RETURN_TYPES = ("LATENT", "LATENT")
    RETURN_NAMES = ("video", "audio")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"key": ("STRING",)}}

    @classmethod
    def IS_CHANGED(cls, key):
        return str(cache_path(key).stat().st_mtime_ns)

    def load(self, key):
        with safe_open(str(cache_path(key)), framework="pt", device="cpu") as archive:
            return unpack(json.loads(archive.metadata()["mv_studio_v1"]), archive)


NODE_CLASS_MAPPINGS = {"MVStudioNextSaveAV": SavePair, "MVStudioNextLoadAV": LoadPair}

from .trial import TrialVideo
NODE_CLASS_MAPPINGS["MVStudioNextTrialVideo"] = TrialVideo
NODE_DISPLAY_NAME_MAPPINGS = {"MVStudioNextTrialVideo": "MV Studio · Trial video inputs / お試し入力"}

# Read-only capability check in the Python process that will run the SR node.
try:
    from aiohttp import web
    from server import PromptServer
except ImportError:
    pass
else:
    if getattr(PromptServer, "instance", None) is not None:
        @PromptServer.instance.routes.get("/mv-studio/kandinsky-runtime")
        async def kandinsky_runtime(request):
            try:
                import triton
                import triton.language
                import comfy.model_management
                device = comfy.model_management.get_torch_device()
                ready = device.type == "cuda" and torch.version.cuda is not None and torch.cuda.get_device_capability(device)[0] >= 8
                detail = f"Triton {triton.__version__} · {device}"
            except (ImportError, OSError, RuntimeError, AttributeError) as exc:
                ready, detail = False, str(exc)
            return web.json_response({"ready":ready, "detail":detail})
