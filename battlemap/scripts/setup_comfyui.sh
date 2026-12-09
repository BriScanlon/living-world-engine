#!/usr/bin/env bash
# Set up ComfyUI for the battle-map painter on Linux (NVIDIA by default; ROCM=1 for AMD). Downloads ~10 GB of models.
#   COMFY_DIR=~/ComfyUI [ROCM=1] bash battlemap/scripts/setup_comfyui.sh
set -euo pipefail
COMFY_DIR=${COMFY_DIR:-$HOME/ComfyUI}
[ -f "$COMFY_DIR/main.py" ] || git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git "$COMFY_DIR"
cd "$COMFY_DIR"
[ -d venv ] || python3 -m venv venv
venv/bin/pip install --upgrade pip
if [ "${ROCM:-0}" = 1 ]; then
  venv/bin/pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/rocm6.2
else
  venv/bin/pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124
fi
venv/bin/pip install -r requirements.txt
m=models
get() { mkdir -p "$(dirname "$1")"; [ -f "$1" ] || { echo "downloading $1"; curl -L -o "$1" "$2"; }; }
get $m/checkpoints/DreamShaperXL_Lightning.safetensors https://huggingface.co/Lykon/dreamshaper-xl-lightning/resolve/main/DreamShaperXL_Lightning.safetensors
get $m/controlnet/xinsir_tile_sdxl.safetensors https://huggingface.co/xinsir/controlnet-tile-sdxl-1.0/resolve/main/diffusion_pytorch_model.safetensors
get $m/loras/dnd_battlemap_sdxl.safetensors https://huggingface.co/Fixedbot/sdxl_dnd_battlemap_lora/resolve/main/pytorch_lora_weights.safetensors
get $m/vae/sdxl_vae_fp16_fix.safetensors https://huggingface.co/madebyollin/sdxl-vae-fp16-fix/resolve/main/sdxl_vae.safetensors
echo "Done. Start ComfyUI with: $COMFY_DIR/venv/bin/python $COMFY_DIR/main.py --listen 0.0.0.0 --port 8188"
