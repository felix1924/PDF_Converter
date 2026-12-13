"""Cross-PC hardware detection, VRAM tiering, and safe OCR defaults.

Handles any host machine cleanly:
- High-VRAM NVIDIA GPUs (>= 12 GB, e.g., RTX 4080/4090/3090) -> high-DPI VLM
- Standard NVIDIA GPUs (8-11 GB, e.g., RTX 3080 10 GB / RTX 4060 8 GB) -> balanced VLM (200 DPI, 2x2 A3 tiles)
- Compact NVIDIA GPUs (6-7 GB, e.g., laptop RTX 3060/4050 6 GB) -> conservative VLM (165 DPI, smaller max_side)
- Low-VRAM NVIDIA GPUs (< 6 GB, e.g., 4 GB GTX/RTX) -> Fast GPU mode (PP-OCRv5 EN/CJK routed, ~0.7 GB VRAM)
- No NVIDIA GPU / AMD / Intel / CPU-only Paddle -> safe CPU fallback (never crashes trying gpu:0)
"""
from __future__ import annotations

import subprocess
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class HardwareProfile:
    tier: str  # "high_vram", "standard_vram", "compact_vram", "low_vram", "cpu_only"
    cuda_available: bool
    paddle_cuda_ready: bool
    gpu_name: str | None
    compute_capability: str | None
    vram_total_mb: int
    vram_used_mb: int
    vram_free_mb: int
    device: str  # "gpu:0" or "cpu"
    recommended_mode: str  # "vlm", "hybrid", "fast"
    vlm_supported: bool
    vlm_dpi: int
    vlm_max_side: int
    vlm_tile_dpi: int
    fast_dpi: int
    fast_large_page_limit: int
    advisory: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def query_nvidia_smi() -> dict[str, Any]:
    """Query local NVIDIA GPU specs via nvidia-smi without initializing CUDA."""
    out_info: dict[str, Any] = {
        "has_nvidia_gpu": False,
        "gpu_name": None,
        "compute_capability": None,
        "vram_total_mb": 0,
        "vram_used_mb": 0,
        "vram_free_mb": 0,
    }
    try:
        raw = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,compute_cap,memory.total,memory.used,memory.free",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        ).strip()
        if raw:
            parts = [p.strip() for p in raw.splitlines()[0].split(",")]
            if len(parts) >= 5:
                out_info["has_nvidia_gpu"] = True
                out_info["gpu_name"] = parts[0]
                out_info["compute_capability"] = parts[1]
                out_info["vram_total_mb"] = int(float(parts[2]))
                out_info["vram_used_mb"] = int(float(parts[3]))
                out_info["vram_free_mb"] = int(float(parts[4]))
    except Exception:
        pass
    return out_info


def check_paddle_cuda_ready() -> tuple[bool, str | None]:
    """Verify whether the installed PaddlePaddle build actually has working CUDA support."""
    try:
        import paddle

        if not paddle.is_compiled_with_cuda():
            return False, "Installed PaddlePaddle is CPU-only."
        if paddle.device.cuda.device_count() < 1:
            return False, "No CUDA device visible to PaddlePaddle."
        return True, None
    except Exception as exc:
        return False, f"Paddle CUDA check failed: {type(exc).__name__}"


def build_hardware_profile(
    has_nvidia_gpu: bool,
    paddle_cuda_ready: bool,
    gpu_name: str | None = None,
    compute_capability: str | None = None,
    vram_total_mb: int = 0,
    vram_used_mb: int = 0,
    vram_free_mb: int = 0,
    paddle_note: str | None = None,
) -> HardwareProfile:
    """Pure function mapping measured hardware capabilities to safe OCR settings (unit-testable)."""
    cuda_usable = bool(has_nvidia_gpu and paddle_cuda_ready)

    # Check minimum CUDA compute capability (Pascal 6.0+ required for modern CUDA 12 / Paddle 3)
    cc_major = 0
    if compute_capability:
        try:
            cc_major = int(str(compute_capability).split(".")[0])
        except ValueError:
            cc_major = 0
    if cuda_usable and compute_capability and cc_major < 6:
        cuda_usable = False
        paddle_note = f"GPU compute capability {compute_capability} is older than CUDA 12 minimum (6.0)."

    if not cuda_usable:
        if has_nvidia_gpu and not paddle_cuda_ready:
            advisory = (
                f"Detected {gpu_name or 'NVIDIA GPU'}, but Paddle GPU runtime is unavailable "
                f"({paddle_note or 'CPU build installed'}). Falling back to CPU / Fast mode."
            )
        else:
            advisory = "No CUDA-capable NVIDIA GPU detected. Using CPU fallback (or switch to Browser Portable mode)."
        return HardwareProfile(
            tier="cpu_only",
            cuda_available=False,
            paddle_cuda_ready=False,
            gpu_name=gpu_name,
            compute_capability=compute_capability,
            vram_total_mb=vram_total_mb,
            vram_used_mb=vram_used_mb,
            vram_free_mb=vram_free_mb,
            device="cpu",
            recommended_mode="fast",
            vlm_supported=False,
            vlm_dpi=150,
            vlm_max_side=1600,
            vlm_tile_dpi=150,
            fast_dpi=250,
            fast_large_page_limit=2400,
            advisory=advisory,
        )

    # Tier by total VRAM and currently available VRAM (respecting Windows desktop allocation)
    if vram_total_mb >= 12000 and vram_free_mb >= 7500:
        return HardwareProfile(
            tier="high_vram",
            cuda_available=True,
            paddle_cuda_ready=True,
            gpu_name=gpu_name,
            compute_capability=compute_capability,
            vram_total_mb=vram_total_mb,
            vram_used_mb=vram_used_mb,
            vram_free_mb=vram_free_mb,
            device="gpu:0",
            recommended_mode="vlm",
            vlm_supported=True,
            vlm_dpi=240,
            vlm_max_side=2800,
            vlm_tile_dpi=240,
            fast_dpi=300,
            fast_large_page_limit=3500,
            advisory=f"{gpu_name} ({vram_total_mb // 1024} GB): High-VRAM VLM profile enabled.",
        )

    if vram_total_mb >= 8000 and vram_free_mb >= 4500:
        return HardwareProfile(
            tier="standard_vram",
            cuda_available=True,
            paddle_cuda_ready=True,
            gpu_name=gpu_name,
            compute_capability=compute_capability,
            vram_total_mb=vram_total_mb,
            vram_used_mb=vram_used_mb,
            vram_free_mb=vram_free_mb,
            device="gpu:0",
            recommended_mode="vlm",
            vlm_supported=True,
            vlm_dpi=150,
            vlm_max_side=1600,
            vlm_tile_dpi=200,
            fast_dpi=300,
            fast_large_page_limit=3000,
            advisory=f"{gpu_name} ({vram_total_mb // 1024} GB): Standard VLM profile enabled (<=1600px + 120s watchdog, zero WDDM hangs).",
        )

    if vram_total_mb >= 5800 and vram_free_mb >= 3500:
        return HardwareProfile(
            tier="compact_vram",
            cuda_available=True,
            paddle_cuda_ready=True,
            gpu_name=gpu_name,
            compute_capability=compute_capability,
            vram_total_mb=vram_total_mb,
            vram_used_mb=vram_used_mb,
            vram_free_mb=vram_free_mb,
            device="gpu:0",
            recommended_mode="vlm",
            vlm_supported=True,
            vlm_dpi=165,
            vlm_max_side=1800,
            vlm_tile_dpi=165,
            fast_dpi=250,
            fast_large_page_limit=2400,
            advisory=(
                f"{gpu_name} ({round(vram_total_mb / 1024, 1)} GB, {vram_free_mb} MB free): "
                "Compact VLM profile enabled (reduced render ceiling + OOM auto-fallback)."
            ),
        )

    return HardwareProfile(
        tier="low_vram",
        cuda_available=True,
        paddle_cuda_ready=True,
        gpu_name=gpu_name,
        compute_capability=compute_capability,
        vram_total_mb=vram_total_mb,
        vram_used_mb=vram_used_mb,
        vram_free_mb=vram_free_mb,
        device="gpu:0",
        recommended_mode="fast",
        vlm_supported=False,
        vlm_dpi=150,
        vlm_max_side=1500,
        vlm_tile_dpi=150,
        fast_dpi=250,
        fast_large_page_limit=2200,
        advisory=(
            f"{gpu_name} ({vram_free_mb} MB VRAM free): VRAM is tight for VLM (~3.6 GB needed). "
            "Fast GPU mode (PP-OCRv5 EN/CJK routed, ~0.7 GB VRAM) is recommended."
        ),
    )


_CACHED_PADDLE_CUDA: tuple[bool, str | None] | None = None


def detect_hardware_profile(verify_paddle: bool = True) -> HardwareProfile:
    """Detect current host GPU & Paddle CUDA state and return an adaptive HardwareProfile."""
    global _CACHED_PADDLE_CUDA
    smi = query_nvidia_smi()
    if smi["has_nvidia_gpu"] and verify_paddle:
        if _CACHED_PADDLE_CUDA is None:
            _CACHED_PADDLE_CUDA = check_paddle_cuda_ready()
        paddle_ok, note = _CACHED_PADDLE_CUDA
    else:
        paddle_ok, note = False, None

    return build_hardware_profile(
        has_nvidia_gpu=smi["has_nvidia_gpu"],
        paddle_cuda_ready=paddle_ok,
        gpu_name=smi["gpu_name"],
        compute_capability=smi["compute_capability"],
        vram_total_mb=smi["vram_total_mb"],
        vram_used_mb=smi["vram_used_mb"],
        vram_free_mb=smi["vram_free_mb"],
        paddle_note=note,
    )
