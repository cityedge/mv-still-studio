"""Install only the optional standalone face nodes into a chosen ComfyUI."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


PACKAGE = Path(__file__).resolve().parent / "comfy_nodes" / "mv_studio_face_fix"
FILES = ("__init__.py", "nodes.py", "LICENSE", "README.md", "setup_detector.py",
         "workflow_api.json", "example_workflows/Qwen-LTX25-Face-Repair.json")


def install(root, *, best_face_id=False):
    root = root.expanduser().resolve()
    if not (root / "main.py").is_file() or not (root / "custom_nodes").is_dir():
        raise ValueError("main.py と custom_nodes がある ComfyUI フォルダーを指定してください / Select the ComfyUI folder containing main.py and custom_nodes")
    package = PACKAGE.with_name("mv_studio_best_face_id") if best_face_id else PACKAGE
    files = ("__init__.py", "face_crop.py", "ltx_identity_overlap.py", "reference_temporal_offset.py",
             "README.md", "LICENSE", "NOTICE") if best_face_id else FILES
    target = root / "custom_nodes" / package.name
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".face-install-") as tmp:
        stage = Path(tmp)
        for name in files:
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(package / name, stage / name)
        if best_face_id:
            shutil.copyfile(PACKAGE / "setup_detector.py", stage / "setup_detector.py")
        subprocess.run([sys.executable, "-X", "utf8", str(stage / "setup_detector.py"),
                        str(target / "assets"), str(PACKAGE / "assets"),
                        *([str(target.parent / PACKAGE.name / "assets"), "--yunet-only"] if best_face_id else [])], check=True)
        for path in stage.rglob("*"):
            if path.is_file() and not (best_face_id and path.name == "setup_detector.py"):
                dest = target / path.relative_to(stage)
                dest.parent.mkdir(parents=True, exist_ok=True)
                path.replace(dest)
    if best_face_id:
        print("ComfyUI: OpenCV (YuNet) + models/loras/Best_FaceID_v1.0_LoRA.safetensors\n"
              "https://huggingface.co/Alissonerdx/LTX-Best-Face-ID")
    feature = "Best Face ID" if best_face_id else "顔補修 / Face repair"
    print(f"Installed: {target}\nComfyUIを再起動し、Studioの導入環境で確認してください / Restart ComfyUI and check in Studio: {feature}")


if __name__ == "__main__":
    try:
        args = sys.argv[1:]
        best = args[:1] == ["--best-face-id"]
        if best:
            args.pop(0)
        location = args[0] if args else input("動画生成に使う ComfyUI のフォルダー / ComfyUI folder: ")
        install(Path(location.strip().strip('"')), best_face_id=best)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
