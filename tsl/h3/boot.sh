#!/bin/bash
# RunPod pod boot for MiniMax H3 in ComfyUI. Log is served on :19123/boot.log; ComfyUI on :8188.
# Ends the log with MODELS_READY (or FAILED). Models go on the container disk (local NVMe), never a network volume.
mkdir -p /workspace/log && cd /workspace/log && (python3 -m http.server 19123 >/dev/null 2>&1 &)
exec > >(tee -a /workspace/log/boot.log) 2>&1
set -x
trap 'echo FAILED at line $LINENO' ERR
set -e
cd /workspace
pip install -q --upgrade pip
pip install -q torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu130
git clone -q https://github.com/comfyanonymous/ComfyUI
cd ComfyUI && pip install -q -r requirements.txt && cd ..
pip install -q -U "huggingface_hub[hf_transfer]"
export HF_HUB_ENABLE_HF_TRANSFER=1
M=/workspace/ComfyUI/models
dl() { hf download Comfy-Org/MiniMax-H3 "$1" --local-dir /workspace/dl >/dev/null && mkdir -p "$M/$2" && ln -sf "/workspace/dl/$1" "$M/$2/"; }
dl diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors diffusion_models &
dl diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors diffusion_models &
dl text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors text_encoders &
dl vae/minimax_h3_video_vae_int8_convrot.safetensors vae &
dl vae/minimax_h3_video_vae_fp16.safetensors vae &
dl vae/minimax_h3_audio_vae_fp32.safetensors vae &
dl loras/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors loras &
dl loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors loras &
wait
for f in $(find $M -name "*.safetensors"); do test -s "$f" || { echo "FAILED missing $f"; exit 1; }; done
[ $(find $M -name "*.safetensors" | wc -l) -eq 8 ] || { echo "FAILED only $(find $M -name "*.safetensors" | wc -l) of 8 models"; exit 1; }
ls -laL $M/*/ | grep safetensors
cd /workspace/ComfyUI && (python3 main.py --listen 0.0.0.0 --port 8188 > /workspace/log/comfy.log 2>&1 &)
until curl -s localhost:8188/object_info/MiniMaxH3ReferenceToVideo | grep -q MiniMaxH3ReferenceToVideo; do sleep 5; done
echo MODELS_READY
