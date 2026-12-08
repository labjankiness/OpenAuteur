"""Chat models for the Showrunner, grouped by how much GPU memory they need (Prompt A11).

Every entry is an Ollama tag (pulled with ``ollama pull`` / the Settings "Pull" button). LM Studio
users download the same families from LM Studio's own catalog; their loaded models come from its
``/v1/models`` endpoint and are listed separately.

VRAM figures are for the default Q4_K_M quantisation with an 8k context, rounded up, so a model in
the "8 GB" group runs fully on an 8 GB card. A model larger than the card still works but spills
to the CPU and gets much slower.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class ChatModel:
    id: str  # Ollama tag
    label: str
    family: str  # qwen | llama | gemma | mistral | phi
    params_b: float  # billions of parameters
    vram_gb: float  # rough need at Q4 with an 8k context
    lmstudio_search: str  # what to type in LM Studio's model search
    note: str = ""


CATALOG: list[ChatModel] = [
    # ~2-4 GB: laptops, integrated graphics, CPU
    ChatModel("qwen2.5:1.5b", "Qwen 2.5 1.5B", "qwen", 1.5, 2, "qwen2.5-1.5b-instruct", "very fast, simple plans only"),
    ChatModel("llama3.2:3b", "Llama 3.2 3B", "llama", 3, 3, "llama-3.2-3b-instruct"),
    ChatModel("qwen2.5:3b", "Qwen 2.5 3B", "qwen", 3, 3, "qwen2.5-3b-instruct"),
    ChatModel("gemma3:4b", "Gemma 3 4B", "gemma", 4, 4, "gemma-3-4b-it"),
    ChatModel("phi4-mini", "Phi-4 Mini 3.8B", "phi", 3.8, 4, "phi-4-mini-instruct"),
    # ~6-8 GB
    ChatModel("qwen2.5:7b", "Qwen 2.5 7B", "qwen", 7, 6, "qwen2.5-7b-instruct", "the default"),
    ChatModel("qwen3:8b", "Qwen 3 8B", "qwen", 8, 7, "qwen3-8b"),
    ChatModel("llama3.1:8b", "Llama 3.1 8B", "llama", 8, 7, "meta-llama-3.1-8b-instruct"),
    ChatModel("mistral:7b", "Mistral 7B", "mistral", 7, 6, "mistral-7b-instruct-v0.3"),
    # ~10-12 GB
    ChatModel("gemma3:12b", "Gemma 3 12B", "gemma", 12, 10, "gemma-3-12b-it"),
    ChatModel("mistral-nemo:12b", "Mistral Nemo 12B", "mistral", 12, 10, "mistral-nemo-instruct-2407"),
    ChatModel("qwen2.5:14b", "Qwen 2.5 14B", "qwen", 14, 11, "qwen2.5-14b-instruct"),
    ChatModel("qwen3:14b", "Qwen 3 14B", "qwen", 14, 12, "qwen3-14b"),
    # ~16 GB
    ChatModel("mistral-small:24b", "Mistral Small 24B", "mistral", 24, 16, "mistral-small-24b-instruct"),
    ChatModel("gemma3:27b", "Gemma 3 27B", "gemma", 27, 18, "gemma-3-27b-it"),
    # ~24 GB
    ChatModel("qwen2.5:32b", "Qwen 2.5 32B", "qwen", 32, 22, "qwen2.5-32b-instruct"),
    ChatModel("qwen3:32b", "Qwen 3 32B", "qwen", 32, 22, "qwen3-32b"),
    # 48 GB+: workstations, multi-GPU or big unified memory
    ChatModel("llama3.3:70b", "Llama 3.3 70B", "llama", 70, 44, "llama-3.3-70b-instruct", "workstation / 64 GB Mac"),
    ChatModel("qwen2.5:72b", "Qwen 2.5 72B", "qwen", 72, 48, "qwen2.5-72b-instruct", "workstation / 64 GB Mac"),
]
CATALOG_BY_ID = {m.id: m for m in CATALOG}

# Groups shown in the picker: (upper VRAM bound in GB, label)
GROUPS: list[tuple[float, str]] = [
    (4, "Up to 4 GB · laptops & CPU"),
    (8, "6-8 GB"),
    (12, "10-12 GB"),
    (16, "16 GB"),
    (24, "24 GB"),
    (1e9, "48 GB+ · workstations"),
]

# TODO(B10): replace with the hardware tiers from Prompt B10 (backend/core) once it is merged, so the
# chat-model default and the render defaults agree on one tier per machine.
# (min VRAM in GB, tier id, tier label, recommended Ollama tag). A 6 GB card keeps a 3B model so
# ComfyUI still has room when the two share the GPU.
_TIER_TABLE: list[tuple[float, str, str, str]] = [
    (0, "cpu", "No usable GPU", "qwen2.5:3b"),
    (5.5, "6gb", "6 GB GPU", "qwen2.5:3b"),
    (7.5, "8gb", "8 GB GPU", "qwen2.5:7b"),
    (11.5, "12gb", "12 GB GPU", "qwen3:8b"),
    (15.5, "16gb", "16 GB GPU", "qwen3:14b"),
    (23.5, "24gb", "24 GB GPU", "qwen3:32b"),
    (47.5, "48gb", "48 GB+ GPU", "llama3.3:70b"),
]


def tier_for_vram(vram_gb: Optional[float]) -> dict[str, Any]:
    """The machine's tier and recommended chat model from the visual GPU's memory (None = no GPU)."""
    vram = vram_gb or 0.0
    chosen = _TIER_TABLE[0]
    for row in _TIER_TABLE:
        if vram >= row[0]:
            chosen = row
    _, tier_id, label, model = chosen
    return {"id": tier_id, "label": label, "vram_gb": vram_gb, "recommended": model, "source": "a11_local_table"}


def group_label(vram_gb: float) -> str:
    for bound, label in GROUPS:
        if vram_gb <= bound:
            return label
    return GROUPS[-1][1]


def fits(model: ChatModel, vram_gb: Optional[float]) -> bool:
    return vram_gb is not None and model.vram_gb <= vram_gb


def grouped(vram_gb: Optional[float], installed: set[str]) -> list[dict[str, Any]]:
    """Catalog entries grouped by VRAM need, each marked with ``fits`` and ``installed``."""
    out: list[dict[str, Any]] = []
    for bound, label in GROUPS:
        lower = max((b for b, _ in GROUPS if b < bound), default=0)
        members = [m for m in CATALOG if lower < m.vram_gb <= bound]
        if not members:
            continue
        out.append(
            {
                "label": label,
                "max_vram_gb": None if bound >= 1e9 else bound,
                "models": [
                    {
                        **asdict(m),
                        "fits": fits(m, vram_gb),
                        "installed": is_installed(m.id, installed),
                    }
                    for m in members
                ],
            }
        )
    return out


def is_installed(model_id: str, installed: set[str]) -> bool:
    return model_id in installed or f"{model_id}:latest" in installed


def visual_vram_gb(compute: Any) -> Optional[float]:
    """Memory of the first GPU (the visual lane, where the chat model shares space with ComfyUI)."""
    for device in getattr(compute, "devices", None) or []:
        if getattr(device, "id", "") != "cpu" and getattr(device, "memory_gb", None):
            return float(device.memory_gb)
    return None
