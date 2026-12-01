"""Install only the optional standalone face nodes into a chosen ComfyUI."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


PACKAGE = Path(__file__).resolve().parent / "comfy_nodes" / "mv_studio_face_fix"
FILES = ("__init__.py", "nodes.py", "LICENSE", "README.md", "setup_detector.py",
         "workflow_api.json", "example_workflows/Qwen-LTX25-Face-Repair.json")


def install(root):
    root = root.expanduser().resolve()
    if not (root / "main.py").is_file() or not (root / "custom_nodes").is_dir():
        raise ValueError("main.py と custom_nodes がある ComfyUI フォルダーを指定してください / Select the ComfyUI folder containing main.py and custom_nodes")
    target = root / "custom_nodes" / PACKAGE.name
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".face-install-") as tmp:
        stage = Path(tmp)
        for name in FILES:
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PACKAGE / name, stage / name)
        subprocess.run([sys.executable, "-X", "utf8", str(stage / "setup_detector.py"),
                        str(target / "assets"), str(PACKAGE / "assets")], check=True)
        for path in stage.rglob("*"):
            if path.is_file():
                dest = target / path.relative_to(stage)
                dest.parent.mkdir(parents=True, exist_ok=True)
                path.replace(dest)
    print(f"Installed: {target}\nComfyUIを再起動し、Studioの導入環境で顔補修を確認してください / Restart ComfyUI and check Face repair in Studio.")


if __name__ == "__main__":
    try:
        location = sys.argv[1] if len(sys.argv) > 1 else input("動画生成に使う ComfyUI のフォルダー / ComfyUI folder: ")
        install(Path(location.strip().strip('"')))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
