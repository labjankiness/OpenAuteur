"""Chat models for the Showrunner, grouped by how much GPU memory they need (Prompt A11).

Every entry is an Ollama tag (pulled with ``ollama pull`` / the Settings "Pull" button). LM Studio
users download the same families from LM Studio's own catalog; their loaded models come from its
``/v1/models`` endpoint and are listed separately.

VRAM figures are for the default Q4_K_M quantisation with an 8k context, rounded up, so a model in
the "8 GB" group runs fully on an 8 GB card. A model larger than the card still works but spills
to the CPU and gets much slower.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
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

# Headings of the picker, by the model's VRAM need. The user can pick ANY model under any heading:
# the detected GPU only marks one as recommended and warns about models that won't fit.
# (upper VRAM bound in GB, fallback tier id, fallback label, fallback recommended Ollama tag)
# Fallback until Prompt B10's shared/model_catalog.json is present; it mirrors B10's tiers and defaults.
_FALLBACK_TIERS: list[tuple[float, str, str, str]] = [
    (7.5, "6gb", "Up to 6 GB", "llama3.2:3b"),
    (13.5, "12gb", "8 to 12 GB", "qwen2.5:7b"),
    (22, "16gb", "16 GB", "qwen2.5:7b"),
    (40, "24gb", "24 GB", "qwen2.5:14b"),
    (1e9, "48gb", "48 GB or more", "qwen2.5:32b"),
]
# Model VRAM need -> heading index (≤6, 8-12, 16, 24, 48+)
_HEADING_BOUNDS = [6, 12, 16, 24, 1e9]
SHARED_CATALOG = Path(__file__).resolve().parents[2] / "shared" / "model_catalog.json"


def load_tiers(path: Optional[Path] = None) -> tuple[list[dict[str, Any]], str]:
    """Tiers as ``[{id, label, min_vram_gb, max_vram_gb, recommended}]`` and where they came from.

    Reads B10's ``shared/model_catalog.json`` when it exists and parses; otherwise the fallback table.
    """
    path = path or SHARED_CATALOG
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        tiers = [
            {
                "id": str(t["id"]),
                "label": str(t["label"]),
                "min_vram_gb": float(t.get("min_vram_gb") or 0),
                "max_vram_gb": None if t.get("max_vram_gb") is None else float(t["max_vram_gb"]),
                "recommended": str((t.get("defaults") or {}).get("plan_llm") or ""),
            }
            for t in data["tiers"]
        ]
        if tiers:
            return tiers, "shared/model_catalog.json"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    out, low = [], 0.0
    for bound, tier_id, label, model in _FALLBACK_TIERS:
        out.append({"id": tier_id, "label": label, "min_vram_gb": low, "max_vram_gb": None if bound >= 1e9 else bound, "recommended": model})
        low = bound
    return out, "fallback"


def shared_plan_models(path: Optional[Path] = None) -> list[ChatModel]:
    """Plan-writer LLMs listed in B10's shared catalog (so both lists stay in step)."""
    path = path or SHARED_CATALOG
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for m in data.get("models") or []:
        if not isinstance(m, dict) or m.get("task") != "plan_llm" or m.get("engine") != "ollama" or m.get("supported") is False:
            continue
        tag = str(m.get("engine_model") or m.get("id"))
        size = re.search(r"(\d+(?:\.\d+)?)b", tag.split(":")[-1])
        out.append(ChatModel(tag, str(m.get("name") or tag), tag.split(":")[0].rstrip("0123456789.").split("-")[0] or "other",
                             float(size.group(1)) if size else 0.0, float(m.get("min_vram_gb") or 0), tag.replace(":", "-"),
                             str(m.get("notes") or "")))
    return out


def all_models() -> list[ChatModel]:
    """The built-in list plus any plan-writer model only B10's catalog has."""
    extra = [m for m in shared_plan_models() if m.id not in CATALOG_BY_ID]
    return CATALOG + extra


def tier_for_vram(vram_gb: Optional[float]) -> dict[str, Any]:
    """The machine's tier and recommended chat model from the visual GPU's memory (None = no GPU)."""
    tiers, source = load_tiers()
    vram = vram_gb or 0.0
    chosen = tiers[0]
    for tier in tiers:
        if vram >= tier["min_vram_gb"]:
            chosen = tier
    return {"id": chosen["id"], "label": chosen["label"], "vram_gb": vram_gb, "recommended": chosen["recommended"], "source": source}


def heading_index(vram_need: float) -> int:
    for i, bound in enumerate(_HEADING_BOUNDS):
        if vram_need <= bound:
            return i
    return len(_HEADING_BOUNDS) - 1


def fits(model: ChatModel, vram_gb: Optional[float]) -> bool:
    return vram_gb is not None and model.vram_gb <= vram_gb


def grouped(vram_gb: Optional[float], installed: set[str]) -> list[dict[str, Any]]:
    """Every model, grouped under the tier headings by VRAM need, marked with ``fits`` and ``installed``."""
    tiers, _ = load_tiers()
    groups: list[dict[str, Any]] = [
        {"label": t["label"], "max_vram_gb": None if i == len(_HEADING_BOUNDS) - 1 else _HEADING_BOUNDS[i], "models": []}
        for i, t in enumerate(tiers[: len(_HEADING_BOUNDS)])
    ]
    for m in sorted(all_models(), key=lambda m: (m.vram_gb, m.params_b, m.id)):
        idx = min(heading_index(m.vram_gb), len(groups) - 1)
        groups[idx]["models"].append({**asdict(m), "fits": fits(m, vram_gb), "installed": is_installed(m.id, installed)})
    return [g for g in groups if g["models"]]


def is_installed(model_id: str, installed: set[str]) -> bool:
    return model_id in installed or f"{model_id}:latest" in installed


def visual_vram_gb(compute: Any) -> Optional[float]:
    """Memory of the first GPU (the visual lane, where the chat model shares space with ComfyUI)."""
    for device in getattr(compute, "devices", None) or []:
        if getattr(device, "id", "") != "cpu" and getattr(device, "memory_gb", None):
            return float(device.memory_gb)
    return None
