"""Face tracking and compositing adapted from VRGDG_CustomNodePack (Apache-2.0).
Modified for MV Still Studio: tensor-only handoff, independent registration,
detector asset setup and removal of unrelated nodes and intermediate files.
"""
import os

import cv2
import torch
import torch.nn.functional as F
from comfy.utils import ProgressBar

FACE_FIX_CONTEXT = "MV_STUDIO_FACE_FIX_CONTEXT"

def _log(message):
    print(f"[MV Studio Face Fix] {message}", flush=True)


def _progress(index, total, label, bar, checkpoints=10):
    if total <= 0:
        return
    step = max(1, total // checkpoints)
    if index == 0 or index + 1 == total or (index + 1) % step == 0:
        _log(f"{label}: {index + 1}/{total}")
        bar.update_absolute(index + 1)


def _detector():
    assets = os.path.join(os.path.dirname(__file__), "assets")
    config = os.path.join(assets, "opencv_face_deploy.prototxt")
    model = os.path.join(assets, "opencv_face_res10_fp16.caffemodel")
    yunet_model = os.path.join(assets, "face_detection_yunet_2023mar.onnx")
    caffe_error = None
    if os.path.isfile(config) and os.path.isfile(model):
        try:
            caffe_loader = getattr(cv2.dnn, "readNetFromCaffe", None)
            if callable(caffe_loader):
                return {"kind": "caffe", "net": caffe_loader(config, model)}
            generic_loader = getattr(cv2.dnn, "readNet", None)
            if callable(generic_loader):
                return {"kind": "caffe", "net": generic_loader(model, config)}
        except Exception as exc:
            caffe_error = exc

    if os.path.isfile(yunet_model):
        face_detector_yn = getattr(cv2, "FaceDetectorYN", None)
        yunet_loader = getattr(face_detector_yn, "create", None) if face_detector_yn is not None else None
        if not callable(yunet_loader):
            yunet_loader = getattr(cv2, "FaceDetectorYN_create", None)
        if callable(yunet_loader):
            try:
                detector = yunet_loader(yunet_model, "", (320, 320), 0.1, 0.3, 5000)
                return {"kind": "yunet", "net": detector}
            except Exception as exc:
                raise RuntimeError(f"OpenCV could not load the YuNet ONNX face detector: {exc}") from exc

    detail = f" Caffe loader error: {caffe_error}" if caffe_error else ""
    raise RuntimeError(f"Could not load the OpenCV face detector. Run setup_detector.py.{detail}")


def _iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    overlap = max(0.0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0.0, min(ay + ah, by + bh) - max(ay, by))
    union = aw * ah + bw * bh - overlap
    return overlap / union if union > 0 else 0.0


def _detect(net, bgr, confidence, minimum_pixels):
    height, width = bgr.shape[:2]
    regions = [(0, 0, width, height)]
    if width >= 600 and height >= 400:
        tile_w, tile_h = int(width * 0.60), int(height * 0.70)
        regions += [(0, 0, tile_w, tile_h), (width - tile_w, 0, width, tile_h),
                    (0, height - tile_h, tile_w, height), (width - tile_w, height - tile_h, width, height)]
    found = []
    for left, top, right, bottom in regions:
        region = bgr[top:bottom, left:right]
        rh, rw = region.shape[:2]
        if net.get("kind") == "yunet":
            detector = net["net"]
            detector.setInputSize((rw, rh))
            result = detector.detect(region)
            faces = result[1] if isinstance(result, tuple) and len(result) > 1 else result
            for item in (() if faces is None else faces):
                score = float(item[-1])
                if score < confidence:
                    continue
                x1 = max(left, left + int(round(float(item[0]))))
                y1 = max(top, top + int(round(float(item[1]))))
                x2 = min(right, x1 + int(round(float(item[2]))))
                y2 = min(bottom, y1 + int(round(float(item[3]))))
                w, h = x2 - x1, y2 - y1
                if min(w, h) >= minimum_pixels:
                    found.append((float(x1), float(y1), float(w), float(h), score))
        else:
            detector = net["net"]
            blob = cv2.dnn.blobFromImage(cv2.resize(region, (300, 300)), 1.0, (300, 300),
                                         (104.0, 177.0, 123.0), swapRB=False, crop=False)
            detector.setInput(blob)
            for item in detector.forward()[0, 0]:
                score = float(item[2])
                if score < confidence:
                    continue
                x1 = max(left, left + int(float(item[3]) * rw))
                y1 = max(top, top + int(float(item[4]) * rh))
                x2 = min(right, left + int(float(item[5]) * rw))
                y2 = min(bottom, top + int(float(item[6]) * rh))
                w, h = x2 - x1, y2 - y1
                if min(w, h) >= minimum_pixels:
                    found.append((float(x1), float(y1), float(w), float(h), score))
    kept = []
    for item in sorted(found, key=lambda value: value[4], reverse=True):
        if not any(_iou(item[:4], other[:4]) > 0.35 for other in kept):
            kept.append(item)
    return kept


def _detect_with_rotation(net, bgr, confidence, minimum_pixels, rotation_assist):
    import numpy as np
    modes = {
        "Off (fastest)": [0],
        "Light: ±15°": [0, -15, 15],
        "Strong: ±15° and ±30°": [0, -15, 15, -30, 30],
    }
    angles = modes.get(str(rotation_assist), [0])
    height, width = bgr.shape[:2]
    center = (width / 2.0, height / 2.0)
    found = []
    for angle in angles:
        if angle == 0:
            rotated = bgr
            inverse = None
        else:
            matrix = cv2.getRotationMatrix2D(center, float(angle), 1.0)
            rotated = cv2.warpAffine(bgr, matrix, (width, height), flags=cv2.INTER_LINEAR,
                                     borderMode=cv2.BORDER_REPLICATE)
            inverse = cv2.invertAffineTransform(matrix)
        for x, y, w, h, score in _detect(net, rotated, confidence, minimum_pixels):
            if inverse is None:
                found.append((x, y, w, h, score))
                continue
            corners = np.array([[x, y, 1.0], [x + w, y, 1.0],
                                [x, y + h, 1.0], [x + w, y + h, 1.0]], dtype=np.float64)
            mapped = corners @ inverse.T
            x1, y1 = mapped[:, 0].min(), mapped[:, 1].min()
            x2, y2 = mapped[:, 0].max(), mapped[:, 1].max()
            x1, y1 = max(0.0, x1), max(0.0, y1)
            x2, y2 = min(float(width), x2), min(float(height), y2)
            if x2 > x1 and y2 > y1:
                # Slight penalty makes an equally confident upright detection win.
                found.append((x1, y1, x2 - x1, y2 - y1, score - abs(angle) * 0.0001))
    kept = []
    for item in sorted(found, key=lambda value: value[4], reverse=True):
        if not any(_iou(item[:4], other[:4]) > 0.35 for other in kept):
            kept.append(item)
    return kept


def _choose(candidates, previous, width, height):
    if not candidates:
        return None
    if previous is None:
        return max(candidates, key=lambda item: item[4])
    px, py, pw, ph = previous
    pcx, pcy = px + pw / 2, py + ph / 2
    def score(item):
        x, y, w, h, confidence = item
        distance = ((x + w / 2 - pcx) ** 2 + (y + h / 2 - pcy) ** 2) ** 0.5
        distance /= max(1.0, (width ** 2 + height ** 2) ** 0.5)
        return _iou(previous, item[:4]) * 3.0 + confidence - distance * 4.0
    return max(candidates, key=score)


def _crop_box(face, width, height, padding):
    x, y, fw, fh = face
    side = min(max(fw, fh) * (1.0 + 2.0 * padding), width, height)
    cx, cy = x + fw / 2, y + fh / 2
    left, top = int(round(cx - side / 2)), int(round(cy - side / 2))
    right, bottom = left + int(round(side)), top + int(round(side))
    if left < 0: right -= left; left = 0
    if top < 0: bottom -= top; top = 0
    if right > width: left -= right - width; right = width
    if bottom > height: top -= bottom - height; bottom = height
    return max(0, left), max(0, top), min(width, right), min(height, bottom)


def _interval(value):
    return int(str(value).split()[0])


def _ltx_guarded_frame_count(source_frame_count, warm_up_frames=0, cool_down_frames=8,
                             minimum_tail_guard=8):
    """Return an 8n+1 length with the requested disposable boundary frames."""
    source_frame_count = max(1, int(source_frame_count))
    warm_up_frames = max(0, int(warm_up_frames))
    cool_down_frames = max(0, int(cool_down_frames))
    minimum_tail_guard = max(8, int(minimum_tail_guard))
    minimum_total = warm_up_frames + source_frame_count + max(cool_down_frames, minimum_tail_guard)
    return minimum_total + ((1 - minimum_total) % 8)


def _distance_repair_strength(face_width_percent, preset, custom_threshold):
    ranges = {
        "Very far faces only": (4.0, 6.0),
        "Far faces (recommended)": (7.0, 9.0),
        "Far and medium faces": (10.0, 12.0),
    }
    if preset == "All detected faces":
        return 1.0
    if preset == "Custom":
        fade_end = max(0.1, float(custom_threshold))
        full_end = max(0.0, fade_end - 2.0)
    else:
        full_end, fade_end = ranges.get(str(preset), (7.0, 9.0))
    value = float(face_width_percent)
    if value <= full_end:
        return 1.0
    if value >= fade_end:
        return 0.0
    return (fade_end - value) / max(0.001, fade_end - full_end)


def _safe_indices(indices, frame_count):
    safe, used = [], set()
    for original in indices:
        candidates = [original]
        for distance in range(1, 9):
            candidates.extend((original - distance, original + distance))
        chosen = None
        for candidate in candidates:
            if candidate < 0 or candidate >= frame_count or candidate in used:
                continue
            if candidate % 8 != 1:
                chosen = candidate
                break
        if chosen is None:
            raise ValueError(f"Could not find a safe LTX conditioning position near anchor {original}.")
        safe.append(chosen)
        used.add(chosen)
    return safe

class StudioFacePrepare:
    @classmethod
    def INPUT_TYPES(cls):
        presets = ["8 frames", "16 frames (recommended)", "24 frames", "32 frames",
                   "48 frames", "64 frames", "96 frames", "120 frames"]
        distance_presets = ["All detected faces", "Very far faces only", "Far faces (recommended)",
                            "Far and medium faces", "Custom"]
        required = {
            "video_frames": ("IMAGE", {"tooltip": "Connect the IMAGE output from VHS Load Video. The complete batch is scanned for one primary face and retained for final full-resolution compositing."}),
            "detection_confidence": ("FLOAT", {"default": 0.70, "min": 0.10, "max": 0.99, "step": 0.01, "tooltip": "Minimum confidence accepted from the face detector. Higher values reduce false detections but may miss small, blurry, profile, or motion-blurred faces. Lower cautiously for distant faces. Recommended starting value: 0.70."}),
            "crop_padding": ("FLOAT", {"default": 0.10, "min": 0.0, "max": 1.5, "step": 0.01, "tooltip": "Extra area around the detected face, measured as a fraction of face size on every side. Lower values crop closer to facial features; higher values include more hair, neck, and background. Recommended starting range: 0.10–0.25."}),
            "minimum_face_pixels": ("INT", {"default": 20, "min": 4, "max": 1024, "tooltip": "Reject detections whose width or height is smaller than this many source pixels. Raising this filters tiny false positives; lowering it permits very distant faces but increases false-detection risk. Recommended starting value: 20."}),
            "rotation_assist": (["Off (fastest)", "Light: ±15°", "Strong: ±15° and ±30°"], {"default": "Light: ±15°", "tooltip": "Also scans rotated copies of each frame, then maps detections back to the original coordinates. Light helps mildly tilted/overhead faces at roughly 3× detection work. Strong adds ±30° for difficult angles at roughly 5× detection work. It affects detection only; output frames are never rotated."}),
            "repair_distance": (distance_presets, {"default": "Far faces (recommended)", "tooltip": "Controls which face sizes are repaired. Very Far fully repairs below 4% of frame width and fades out by 6%. Far fully repairs below 7% and fades out by 9%. Far and Medium fully repairs below 10% and fades out by 12%. All disables distance filtering. Close faces above the fade limit remain unchanged and are not selected as representative frames."}),
            "custom_distance_threshold": ("FLOAT", {"default": 9.0, "min": 0.1, "max": 50.0, "step": 0.1, "tooltip": "Used only when Repair Distance is Custom. Faces at or above this percentage of frame width remain unchanged. Repair fades in across the 2 percentage points below this value. Example: 9% gives full repair at 7% or smaller, fading to no repair at 9%."}),
            "anchor_interval": (presets, {"default": "16 frames (recommended)", "tooltip": "Approximate spacing between representative face images. Smaller intervals create more images to redraw. The nearest valid detected face is used, and boundary anchors are included automatically."}),
            "short_gap_tracking": ("INT", {"default": 2, "min": 0, "max": 8, "tooltip": "How many consecutive missed detections may reuse the last known face position. Strength fades across the gap. Use 0 to repair only freshly detected frames. The default 2 bridges brief blur without pasting a face into long no-face sections."}),
        }
        # These controls intentionally belong only to the proven original
        # workflow node.  The newer subclasses keep their existing interfaces.
        required["warm_up_frames"] = ("INT", {
            "default": 8, "min": 0, "max": 64, "step": 8,
            "tooltip": "Disposable copies added before the real face video. The first strong image guide is moved onto this outer boundary and the warm-up frames are trimmed after LTX. Use 8 to reduce an over-strong first real frame; use 0 for the original start behavior.",
        })
        required["cool_down_frames"] = ("INT", {
            "default": 8, "min": 0, "max": 64, "step": 8,
            "tooltip": "Minimum disposable copies added after the real face video. The last strong image guide is moved onto this outer boundary and the cool-down frames are trimmed after LTX. Face Fix may add up to seven more hidden frames for 8n+1 alignment and always keeps an eight-frame tail safety guard.",
        })
        return {"required": required}

    RETURN_TYPES = ("IMAGE", "IMAGE", "INT", "STRING", FACE_FIX_CONTEXT)
    RETURN_NAMES = ("face_video_512", "anchor_images", "anchor_count", "anchor_indices", "face_fix_context")
    RETURN_TOOLTIPS = (
        "Complete 512×512 tracked face sequence used as the LTX video source.",
        "Selected 512px source faces for image editing.",
        "Number of selected anchors. Use this count when collecting edited faces.",
        "Comma-separated positions used by LTX optional_cond_image_indices.",
        "Internal Face Fix job data containing original frames, crop positions, detection safety, and anchor mapping.",
    )
    FUNCTION = "prepare"
    CATEGORY = "MV Studio/Face Fix"
    DESCRIPTION = "Detects and tracks one primary face through a loaded video, makes a 512×512 face sequence, selects safe representative frames, and preserves the crop mapping needed to paste repaired faces back into the original frames."

    def prepare(self, video_frames, detection_confidence, crop_padding, minimum_face_pixels,
                rotation_assist, repair_distance, custom_distance_threshold,
                anchor_interval, short_gap_tracking, warm_up_frames=8, cool_down_frames=8):
        if video_frames.ndim != 4 or video_frames.shape[0] < 1:
            raise ValueError("Face Fix Prepare requires a non-empty IMAGE batch from a video loader.")
        net = _detector()
        count, height, width = video_frames.shape[:3]
        _log(
            f"Prepare started: {count} frame(s), {width}x{height}, confidence={detection_confidence:.2f}, "
            f"minimum_face_pixels={minimum_face_pixels}, padding={crop_padding:.2f}, "
            f"rotation={rotation_assist}, repair_distance={repair_distance}, anchor_interval={anchor_interval}."
        )
        entries, crops = [], []
        previous = None
        misses = 0
        fresh_count = tracked_count = missing_count = close_skipped_count = 0
        bar = ProgressBar(count)
        for index in range(count):
            rgb = (video_frames[index, ..., :3].detach().cpu().clamp(0, 1).numpy() * 255).round().astype("uint8")
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            candidates = _detect_with_rotation(net, bgr, float(detection_confidence),
                                               int(minimum_face_pixels), rotation_assist)
            chosen = _choose(candidates, previous, width, height)
            fresh = chosen is not None
            if fresh:
                fresh_count += 1
                current = chosen[:4]
                previous = current if previous is None else tuple(previous[i] * 0.35 + current[i] * 0.65 for i in range(4))
                misses = 0
                tracking_strength = 1.0
            else:
                misses += 1
                if previous is None or misses > int(short_gap_tracking):
                    previous = None
                    tracking_strength = 0.0
                    missing_count += 1
                else:
                    tracking_strength = 0.65 if misses == 1 else 0.30
                    tracked_count += 1
            face_width_percent = (float(previous[2]) / float(width) * 100.0) if previous is not None else 0.0
            distance_strength = (
                _distance_repair_strength(face_width_percent, repair_distance, custom_distance_threshold)
                if previous is not None else 0.0
            )
            strength = tracking_strength * distance_strength
            if fresh and distance_strength <= 0.0:
                close_skipped_count += 1
            box = _crop_box(previous, width, height, float(crop_padding)) if previous is not None else None
            crop = None
            if box:
                left, top, right, bottom = box
                item = video_frames[index:index + 1, top:bottom, left:right, :3].permute(0, 3, 1, 2)
                crop = F.interpolate(item, size=(512, 512), mode="bicubic", align_corners=False).permute(0, 2, 3, 1)[0].clamp(0, 1)
            entries.append({
                "index": index, "box": box, "fresh": fresh, "strength": strength,
                "tracking_strength": tracking_strength, "distance_strength": distance_strength,
                "face_width_percent": face_width_percent,
            })
            crops.append(crop)
            _progress(index, count, "Detecting/tracking faces", bar)
        valid = [i for i, crop in enumerate(crops) if crop is not None]
        if not valid:
            raise ValueError("No face was detected in the video. Lower confidence or minimum face pixels.")
        first_valid = crops[valid[0]]
        last = first_valid
        for i in range(count):
            if crops[i] is None:
                crops[i] = last
            else:
                last = crops[i]
        # Place the real sequence between disposable boundary frames.  The
        # first/last strong image guides are assigned to those outer frames,
        # then Composite trims the padding and maps the real frames exactly.
        # The cool-down side also retains the mandatory eight-frame short-tail
        # guard added for complete frame coverage.
        source_crops = list(crops)
        ltx_offset = max(0, int(warm_up_frames))
        requested_cool_down = max(0, int(cool_down_frames))
        ltx_count = _ltx_guarded_frame_count(count, ltx_offset, requested_cool_down)
        tail_padding = ltx_count - ltx_offset - count
        alignment_padding = tail_padding - max(requested_cool_down, 8)
        crops = (
            [source_crops[0]] * ltx_offset
            + source_crops
            + [source_crops[-1]] * tail_padding
        )
        step = _interval(anchor_interval)
        desired = list(range(0, count, step))
        if desired[-1] != count - 1:
            desired.append(count - 1)
        fresh_indices = [entry["index"] for entry in entries if entry["fresh"] and entry["strength"] > 0.0]
        if not fresh_indices:
            raise ValueError(
                "Faces were detected, but none are small enough for the selected Repair Distance preset. "
                "Choose a broader preset or All detected faces."
            )
        anchors = []
        for target in desired:
            nearest = min(fresh_indices, key=lambda value: abs(value - target))
            if nearest not in anchors:
                anchors.append(nearest)
        # Keep a final source anchor whenever the tracked crop is usable.  Its
        # enhanced image is later placed on the disposable cool-down boundary,
        # so it guides the ending without locking the final real frame itself.
        if crops[-1] is not None and float(entries[-1].get("strength") or 0.0) > 0.0:
            final_index = count - 1
            if final_index not in anchors:
                anchors.append(final_index)
        anchors.sort()
        anchor_source_indices = list(anchors)
        ltx_anchor_indices = [ltx_offset + value for value in anchor_source_indices]
        if ltx_anchor_indices and ltx_offset > 0:
            ltx_anchor_indices[0] = 0
        if ltx_anchor_indices and tail_padding > 0:
            if len(ltx_anchor_indices) == 1 and ltx_count > 1:
                anchor_source_indices.append(anchor_source_indices[0])
                ltx_anchor_indices.append(ltx_count - 1)
            else:
                ltx_anchor_indices[-1] = ltx_count - 1
        _log(
            f"Detection complete: {fresh_count} fresh detection(s), {tracked_count} short-gap tracked frame(s), "
            f"{missing_count} confirmed no-face frame(s), {close_skipped_count} close-face frame(s) excluded, "
            f"{len(anchor_source_indices)} anchor(s) from source indices "
            f"[{','.join(str(v) for v in anchor_source_indices)}], guiding LTX indices "
            f"[{','.join(str(v) for v in ltx_anchor_indices)}]."
        )
        ltx_anchor_indices = _safe_indices(ltx_anchor_indices, ltx_count)
        context = {
            "version": 1,
            "original_frames": video_frames, "entries": entries,
            "anchor_indices": ltx_anchor_indices, "anchor_source_indices": anchor_source_indices,
            "anchor_indices_are_ltx": True,
            "frame_count": int(ltx_count), "original_frame_count": int(count),
            "ltx_frame_offset": int(ltx_offset), "ltx_warm_up_frames": int(ltx_offset),
            "ltx_cool_down_frames": int(tail_padding),
            "ltx_requested_cool_down_frames": int(requested_cool_down),
            "ltx_alignment_padding": int(alignment_padding),
            "ltx_tail_padding": int(tail_padding),
            "width": int(width), "height": int(height),
        }
        crop_batch = torch.stack(crops)
        source_crop_batch = crop_batch[ltx_offset:ltx_offset + count]
        anchor_batch = source_crop_batch[
            torch.tensor(anchor_source_indices, device=source_crop_batch.device, dtype=torch.long)
        ]
        anchor_batch = (anchor_batch * 255).round() / 255
        return (
            crop_batch, anchor_batch, len(ltx_anchor_indices),
            ",".join(str(value) for value in ltx_anchor_indices), context,
        )


class StudioFaceComposite:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "ltx_face_frames": ("IMAGE", {"tooltip": "Connect the final IMAGE batch from the LTX VAE Decode node. Do not connect source crops or anchor images here."}),
            "face_fix_context": (FACE_FIX_CONTEXT, {"tooltip": "Connect the context from Prepare. It supplies original full-resolution frames, crop rectangles, and no-face safety decisions."}),
            "feather_pixels": ("INT", {"default": 18, "min": 0, "max": 256, "tooltip": "Softens the boundary where each repaired face crop meets the original frame. Higher values create a wider, smoother transition; too high may weaken facial detail. Lower values are sharper but can reveal a visible edge. Recommended starting value: 18."}),
            "color_match": ("FLOAT", {"default": 0.65, "min": 0.0, "max": 1.0, "step": 0.05, "tooltip": "Shifts the repaired crop's average color toward the original face region before blending. 0 disables matching; 1 applies the full measured correction. Increase for lighting/color seams, decrease if skin tone becomes dull or unstable. Recommended: 0.65."}),
        }}

    RETURN_TYPES = ("IMAGE", "MASK", "INT")
    RETURN_NAMES = ("repaired_video_frames", "applied_face_mask", "repaired_frame_count")
    RETURN_TOOLTIPS = (
        "Original full-resolution video frame batch with safe repaired faces composited in. Connect to VHS Video Combine images.",
        "Per-frame grayscale mask showing exactly where and how strongly Face Fix was applied. Optional diagnostic output.",
        "Number of frames that received a nonzero repaired-face composite. Optional diagnostic output.",
    )
    FUNCTION = "composite"
    CATEGORY = "MV Studio/Face Fix"
    DESCRIPTION = "Feathers LTX face frames back into the original video frames and requires complete LTX coverage for every real source frame."

    def composite(self, ltx_face_frames, face_fix_context, feather_pixels, color_match):
        originals = face_fix_context["original_frames"]
        entries = face_fix_context["entries"]
        offset = int(face_fix_context.get("ltx_frame_offset") or 0)
        source_count = int(face_fix_context.get("original_frame_count") or len(entries))
        if source_count != len(entries) or source_count != int(originals.shape[0]):
            raise ValueError(
                "Face Fix context frame counts do not agree: "
                f"context={source_count}, entries={len(entries)}, originals={originals.shape[0]}."
            )
        received_count = int(ltx_face_frames.shape[0])
        required_count = offset + source_count
        missing_count = max(0, required_count - received_count)
        discarded_tail = max(0, received_count - required_count)
        _log(
            f"Composite started. "
            f"source_frames={source_count}, LTX_frames={received_count}, offset={offset}, "
            f"discarded_padding={discarded_tail}, "
            f"feather={feather_pixels}, color_match={color_match:.2f}."
        )
        if missing_count:
            raise ValueError(
                f"LTX returned {received_count} frames, but Face Fix requires at least {required_count} "
                f"to cover all {source_count} source frames. {missing_count} source frame(s) would be "
                "left unfixed, so no partial composite was created."
            )
        output = originals.clone()
        masks = torch.zeros((originals.shape[0], originals.shape[1], originals.shape[2]), device=originals.device, dtype=originals.dtype)
        repaired = 0
        usable = source_count
        bar = ProgressBar(usable)
        for index in range(usable):
            entry = entries[index]
            box, strength = entry.get("box"), float(entry.get("strength", 0.0))
            if not box or strength <= 0:
                _progress(index, usable, "Compositing repaired faces", bar)
                continue
            left, top, right, bottom = box
            h, w = bottom - top, right - left
            ltx_index = index + offset
            face = ltx_face_frames[ltx_index:ltx_index + 1, ..., :3].to(output.device, output.dtype).permute(0, 3, 1, 2)
            face = F.interpolate(face, size=(h, w), mode="bicubic", align_corners=False).permute(0, 2, 3, 1)[0].clamp(0, 1)
            yy = torch.linspace(-1, 1, h, device=output.device, dtype=output.dtype)[:, None]
            xx = torch.linspace(-1, 1, w, device=output.device, dtype=output.dtype)[None, :]
            radial = 1.0 - torch.sqrt(xx * xx + yy * yy)
            feather_scale = max(1.0, float(feather_pixels) / max(1.0, min(w, h) / 2.0))
            alpha = torch.clamp(radial / feather_scale, 0, 1) * strength
            target = output[index, top:bottom, left:right, :3]
            selected = alpha > 0.35
            if color_match > 0 and int(selected.sum()) >= 16:
                face = torch.clamp(face + (target[selected].mean(0) - face[selected].mean(0)) * float(color_match), 0, 1)
            output[index, top:bottom, left:right, :3] = target * (1 - alpha[..., None]) + face * alpha[..., None]
            masks[index, top:bottom, left:right] = alpha
            repaired += 1
            _progress(index, usable, "Compositing repaired faces", bar)
        _log(
            f"Composite finished: repaired={repaired}, unchanged={len(entries) - repaired}, "
            f"discarded_LTX_padding={discarded_tail}."
        )
        return output.clamp(0, 1), masks, repaired
