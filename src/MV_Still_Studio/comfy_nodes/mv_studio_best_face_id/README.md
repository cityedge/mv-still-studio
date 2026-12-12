# MV Studio · Best Face ID (GPL-3.0)

Independent ComfyUI add-on. Run Install_Best_Face_ID.cmd in Studio, then restart ComfyUI.
Requires OpenCV with FaceDetectorYN in ComfyUI. The installer verifies and installs YuNet.
Download [Best_FaceID_v1.0_LoRA.safetensors](https://huggingface.co/Alissonerdx/LTX-Best-Face-ID)
separately to ComfyUI/models/loras. The LoRA and detector weights are not part of the GPL source.

Derived from [alisson-anjos/ComfyUI-BFSNodes, revision 4ea4418](https://github.com/alisson-anjos/ComfyUI-BFSNodes/tree/4ea441825732e0c3966d594db8220cfdd4daa8bc).
Changes on 2026-12-12 by MV Still Studio contributors include standalone registration,
removal of unused ArcFace/projector helpers and a new face-centered crop node.
The temporal offset helper is unchanged. See LICENSE and the original upstream NOTICE.
The crop planner, subject crop and H3 test fixture named in that notice are omitted here.

Studio本体とは独立したGPL-3.0のComfyUIノードです。BFSNodes一式・InsightFace・顔補修は不要です。
「顔を補修」と同じYuNetで最も大きい顔を選びます。人物が1人だけ大きく写った画像を使用してください。
LoRAの配布条件は作者のページをご確認ください。
