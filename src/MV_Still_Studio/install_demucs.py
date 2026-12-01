"""Optional local CPU runtime. The Studio and ComfyUI Python installations stay independent."""
import os
from pathlib import Path
import subprocess
import sys
import venv


HOME = Path(__file__).resolve().parents[2] / ".demucs"
PYTHON = HOME / "Scripts/python.exe"
CACHE = HOME / "model-cache"
WEIGHT = CACHE / "hub/checkpoints/955717e8-8726e21a.th"
READY = HOME / "htdemucs-4.0.1.ready"


def environment():
    return {**os.environ, "TORCH_HOME": str(CACHE), "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1",
            "PYTHONPATH": "", "OMP_NUM_THREADS": "6"}


def installed():
    return PYTHON.is_file() and READY.is_file() and WEIGHT.is_file()


def install():
    if not (3, 10) <= sys.version_info[:2] <= (3, 12) or sys.maxsize <= 2**32:
        raise SystemExit("Demucsには64-bit Python 3.10～3.12を使ってください / Use 64-bit Python 3.10–3.12")
    if not PYTHON.exists():
        venv.EnvBuilder(with_pip=True).create(HOME)
    READY.unlink(missing_ok=True)
    env = environment()
    pip = [str(PYTHON), "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check"]
    subprocess.run([*pip, "--index-url", "https://download.pytorch.org/whl/cpu",
                    "torch==2.7.1+cpu", "torchaudio==2.7.1+cpu"], env=env, check=True)
    subprocess.run([*pip, "demucs==4.0.1", "soundfile"], env=env, check=True)
    subprocess.run([str(PYTHON), "-c", "import demucs.separate, soundfile; from demucs.pretrained import get_model; get_model('htdemucs')"],
                   env=env, check=True)
    if not WEIGHT.is_file():
        raise SystemExit("htdemucsモデルを確認できません / Model download incomplete")
    READY.touch()
    print("Demucsの準備ができました / Demucs is ready")


if __name__ == "__main__":
    install()
