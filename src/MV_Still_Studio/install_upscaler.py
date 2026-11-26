"""Install the pinned official portable runtime beside Studio (stdlib only)."""
import argparse
import hashlib
import io
import urllib.request
import zipfile
from pathlib import Path

URL="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-windows.zip"
SHA256="abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d"


def install(archive=None):
    data=Path(archive).read_bytes() if archive else urllib.request.urlopen(URL,timeout=120).read()
    if hashlib.sha256(data).hexdigest()!=SHA256:
        raise ValueError("配布ファイルのハッシュが一致しません / Archive checksum mismatch")
    dest=Path(__file__).parent/"tools/realesrgan-ncnn-vulkan"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files=[i for i in z.infolist() if not i.is_dir() and
               (i.filename in ("realesrgan-ncnn-vulkan.exe","vcomp140.dll","README_windows.md")
                or i.filename.startswith("models/realesr-animevideov3-")
                or i.filename in ("models/realesrgan-x4plus.bin","models/realesrgan-x4plus.param"))]
        for item in files:
            target=dest/item.filename
            if not target.resolve().is_relative_to(dest.resolve()):
                raise ValueError("Invalid archive path")
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(z.read(item))
    print("Installed / 導入済み: "+str(dest))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive")
    install(parser.parse_args().archive)
