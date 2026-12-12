# SPDX-License-Identifier: GPL-3.0-only
"""Face-centered reference crop, shared by the two LTX passes."""
from pathlib import Path

import cv2
import numpy as np


def detector(size):
    path = Path(__file__).with_name("assets") / "face_detection_yunet_2023mar.onnx"
    return cv2.FaceDetectorYN.create(str(path), "", size, 0.8, 0.3)


def crop_box(rgb, width, height):
    h, w = rgb.shape[:2]
    # Preserve the tested 960px detection height on portrait references.
    scale = min(960 / h, 1920 / w)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    bgr = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), size)
    faces = detector(size).detect(bgr)[1]
    if faces is None or not len(faces):
        raise ValueError("Best Face ID: 顔を検出できません。顔が大きく写る参照画像を選んでください / "
                         "No face detected. Choose a closer portrait for the reference.")
    x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])[:4]
    cx, cy = (x + fw / 2) * w / size[0], (y + fh / 2) * h / size[1]
    cw = max(1, w - 2 * round(max(0, w - h * width / height) / 2))
    ch = max(1, h - 2 * round(max(0, h - w * height / width) / 2))
    return max(0, min(w - cw, round(cx - cw / 2))), max(0, min(h - ch, round(cy - ch / 2))), cw, ch


class FaceCrop:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",), "width": ("INT", {"min": 1, "default": 896}),
                             "height": ("INT", {"min": 1, "default": 512})}}

    CATEGORY = "MV Studio/Best Face ID"
    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "crop"

    def crop(self, image, width, height):
        rgb = np.rint(image[0, :, :, :3].detach().cpu().numpy().clip(0, 1) * 255).astype(np.uint8)
        x, y, w, h = crop_box(rgb, width, height)
        return (image[:1, y:y+h, x:x+w, :3].contiguous(),)
