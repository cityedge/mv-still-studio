"""Install the OpenCV detector files used in the validated workflow."""
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
import sys

BASE = "https://raw.githubusercontent.com/vrgamegirl19/VRGDG_CustomNodePack/b00d2f64268a9aba6ec39d1fc4efce302df3b3c8/optional_nodes/face_fix/assets/"
FILES = {
    "face_detection_yunet_2023mar.onnx": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    "opencv_face_deploy.prototxt": "dcd661dc48fc9de0a341db1f666a2164ea63a67265c7f779bc12d6b3f2fa67e9",
    "opencv_face_res10_fp16.caffemodel": "510ffd2471bd81e3fcc88a5beb4eae4fb445ccf8333ebc54e7302b83f4158a76",
}

def install(cache_dirs=(), *, yunet_only=False):
    folder = Path(__file__).resolve().parent / "assets"
    folder.mkdir(exist_ok=True)
    for name, expected in FILES.items():
        if yunet_only and not name.endswith(".onnx"):
            continue
        target = folder / name
        if target.is_file() and sha256(target.read_bytes()).hexdigest() == expected:
            continue
        for cache in cache_dirs:
            candidate = cache / name
            if candidate.is_file():
                data = candidate.read_bytes()
                if sha256(data).hexdigest() == expected:
                    break
        else:
            with urlopen(BASE + name, timeout=60) as response:
                data = response.read()
            if sha256(data).hexdigest() != expected:
                raise ValueError(f"Checksum mismatch for {name}")
        with NamedTemporaryFile(dir=folder, delete=False) as tmp:
            tmp.write(data)
        Path(tmp.name).replace(target)
        print(f"Installed {name}")

if __name__ == "__main__":
    install([Path(p) for p in sys.argv[1:] if p != "--yunet-only"], yunet_only="--yunet-only" in sys.argv)
