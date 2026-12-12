# SPDX-License-Identifier: GPL-3.0-only
from .face_crop import FaceCrop, detector
from .ltx_identity_overlap import LTXIdentityOverlapConditioning

# Fail registration if the detector cannot be used. Studio checks /object_info
# before queuing a batch, so missing OpenCV/assets do not cost a render.
detector((320, 320))
NODE_CLASS_MAPPINGS = {
    "MVStudioFaceIDCrop": FaceCrop,
    "MVStudioBestFaceID": LTXIdentityOverlapConditioning,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "MVStudioFaceIDCrop": "MV Studio · Best Face ID · Face crop",
    "MVStudioBestFaceID": "MV Studio · Best Face ID · LTX Identity",
}
