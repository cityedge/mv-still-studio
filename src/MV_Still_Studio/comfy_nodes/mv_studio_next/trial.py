"""Next trial media preparation. Production uses the project's frozen cut timings."""
import math
import subprocess


class TrialVideo:
    CATEGORY = "MV Studio"
    FUNCTION = "prepare"
    RETURN_TYPES = ("AUDIO", "AUDIO", "INT", "INT", "INT", "INT", "INT", "INT", "FLOAT")
    RETURN_NAMES = ("conditioning_audio", "preview_audio", "pass1_width", "pass1_height",
                    "final_width", "final_height", "generation_frames", "preview_frames", "fps")
    DESCRIPTION = "Trial only / お試し専用。空の音源は無音。寸法・尺・素材はStudioの本番設定に取り込まれません。"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "width": ("INT", {"default": 768, "min": 64, "max": 4096, "step": 64}),
            "height": ("INT", {"default": 384, "min": 64, "max": 4096, "step": 64}),
            "fps": ("INT", {"default": 24, "min": 1, "max": 120}),
            "seconds": ("FLOAT", {"default": 4.0, "min": 0.1, "max": 30.0, "step": 0.1}),
            "audio_file": ("STRING", {"default": "", "tooltip": "Optional absolute audio path on the ComfyUI PC; blank = silence"}),
            "audio_start": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 86400.0})}}

    def prepare(self, width, height, fps, seconds, audio_file, audio_start):
        import torch
        if not all(math.isfinite(v) for v in (width, height, fps, seconds, audio_start)):
            raise ValueError("Invalid trial input")
        width, height, fps = int(width) // 64 * 64, int(height) // 64 * 64, int(fps)
        if not (64 <= width <= 4096 and 64 <= height <= 4096 and 1 <= fps <= 120
                and 0.1 <= seconds <= 30 and 0 <= audio_start <= 86400):
            raise ValueError("Trial values are out of range")
        count = max(1, round(seconds * fps))
        frames = max(9, math.ceil((count - 1) / 8) * 8 + 1)
        rate = 44100
        sample_count = round(count * rate / fps)
        generated_count = round(frames * rate / fps)
        waveform = torch.zeros((1, 2, generated_count), dtype=torch.float32)
        if audio_file.strip():
            # Read only; no conversion or writing beside the user's original audio.
            result = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", str(audio_start),
                                     "-i", audio_file.strip().strip('"'), "-t", str(count / fps),
                                     "-ac", "2", "-ar", str(rate), "-f", "f32le", "-"],
                                    check=True, capture_output=True, timeout=120)
            if result.stdout:
                samples = torch.frombuffer(bytearray(result.stdout), dtype=torch.float32).reshape(-1, 2).T
                end = min(samples.shape[1], sample_count)
                waveform[0, :, :end] = samples[:, :end]
        return ({"waveform": waveform, "sample_rate": rate},
                {"waveform": waveform[:, :, :sample_count].clone(), "sample_rate": rate},
                width // 2, height // 2, width, height, frames, count, float(fps))


NODE_CLASS_MAPPINGS = {"MVStudioNextTrialVideo": TrialVideo}
NODE_DISPLAY_NAME_MAPPINGS = {"MVStudioNextTrialVideo": "MV Studio · Trial video inputs / お試し入力"}
