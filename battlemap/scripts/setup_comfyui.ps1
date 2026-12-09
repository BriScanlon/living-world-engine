# Set up ComfyUI for the battle-map painter on a Windows PC with an AMD GPU (ROCm), reachable from the worker's PC on
# the LAN. Run in an Administrator PowerShell; needs git and Python 3.11 on PATH. Downloads the models (~10 GB).
#   .\setup_comfyui.ps1 [-ComfyDir D:\tools\ComfyUI] [-Nvidia]
param([string]$ComfyDir = "D:\tools\ComfyUI", [switch]$Nvidia)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force (Split-Path $ComfyDir) | Out-Null

if (-not (Test-Path "$ComfyDir\main.py")) {
    git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git $ComfyDir
}
Set-Location $ComfyDir
if (-not (Test-Path .\venv)) { python -m venv venv }
.\venv\Scripts\python -m pip install --upgrade pip
if ($Nvidia) {
    .\venv\Scripts\python -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124
} else {
    # PyTorch for AMD on Windows (ROCm, RDNA3). If AMD's wheel index has moved, follow the AMD section of
    # https://github.com/comfyanonymous/ComfyUI#amd-gpus and keep the rest of this script.
    .\venv\Scripts\python -m pip install --pre torch torchvision torchaudio --index-url https://rocm.nightlies.amd.com/v2/gfx110X-dgpu/
}
.\venv\Scripts\python -m pip install -r requirements.txt
.\venv\Scripts\python -c "import torch; print('GPU:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"

# the painter's models (names as battlemap/paint.py asks for them), unless they are already there
$m = "$ComfyDir\models"
$get = [ordered]@{
  "$m\checkpoints\DreamShaperXL_Lightning.safetensors" = "https://huggingface.co/Lykon/dreamshaper-xl-lightning/resolve/main/DreamShaperXL_Lightning.safetensors";
  "$m\controlnet\xinsir_tile_sdxl.safetensors" = "https://huggingface.co/xinsir/controlnet-tile-sdxl-1.0/resolve/main/diffusion_pytorch_model.safetensors";
  "$m\loras\dnd_battlemap_sdxl.safetensors" = "https://huggingface.co/Fixedbot/sdxl_dnd_battlemap_lora/resolve/main/pytorch_lora_weights.safetensors";
  "$m\vae\sdxl_vae_fp16_fix.safetensors" = "https://huggingface.co/madebyollin/sdxl-vae-fp16-fix/resolve/main/sdxl_vae.safetensors"
}
foreach ($f in $get.Keys) {
    New-Item -ItemType Directory -Force (Split-Path $f) | Out-Null
    if (-not (Test-Path $f)) { Write-Host "downloading $f"; curl.exe -L -o $f $get[$f] }
}

# let the worker's PC reach ComfyUI on the LAN
New-NetFirewallRule -DisplayName "ComfyUI 8188 (LAN)" -Direction Inbound -Protocol TCP -LocalPort 8188 -Action Allow -Profile Private,Domain -ErrorAction SilentlyContinue | Out-Null

Write-Host "Done. Start ComfyUI (and leave it running) with:"
Write-Host "  $ComfyDir\venv\Scripts\python $ComfyDir\main.py --listen 0.0.0.0 --port 8188"
