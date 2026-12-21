"""Copy only the optional EfRLFN node. No package or checkpoint downloads."""
from pathlib import Path
import shutil
import sys
import tempfile


def install(root):
    root = root.expanduser().resolve()
    if not (root/"main.py").is_file() or not (root/"custom_nodes").is_dir():
        raise ValueError("main.py と custom_nodes のあるフォルダーを指定 / Select the ComfyUI root")
    app = Path(__file__).resolve().parent
    package = app/"comfy_nodes"/"mv_studio_efrlfn"
    target = root/"custom_nodes"/package.name
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".install-") as tmp:
        for src in (package/"__init__.py", package/"engine.py", package/"LICENSE", app/"sr_delivery.py"):
            shutil.copyfile(src, Path(tmp)/src.name)
        target.mkdir(exist_ok=True)
        for src in Path(tmp).iterdir():
            src.replace(target/src.name)
    print(f"Installed: {target}")
    print("モデル配置先 / Place weights here:", root/"models/upscale_models/EfRLFN-4x-model.pt")
    print("https://drive.google.com/file/d/1vJgrsz62IAMeS9i2ChDhQGO6UO1ZUXhr/view")
    print("ComfyUIを再起動し、Studioの導入環境で確認 / Restart ComfyUI and check Environment in Studio")


if __name__ == "__main__":
    try:
        path = sys.argv[1] if len(sys.argv)>1 else input("既定のComfyUIフォルダー / Default ComfyUI folder: ")
        install(Path(path.strip().strip('"')))
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
