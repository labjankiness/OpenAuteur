"""Lane device ids -> torch devices. Standard library only.

Kept free of pydantic / FastAPI imports so the audio worker process (which may run in a separate venv,
e.g. the AudioCraft one) can use it without the rest of the backend.
"""

from __future__ import annotations

from typing import Any


def torch_device(device: str) -> Any:
    """Map a lane device id to something torch accepts. ``dml:N`` -> DirectML, or ``"cpu"`` if unavailable."""
    if device.startswith("dml"):
        try:
            import torch_directml  # type: ignore[import-not-found]

            return torch_directml.device(int(device.split(":")[1]) if ":" in device else 0)
        except Exception:  # noqa: BLE001
            return "cpu"
    if device.startswith("cuda") or device == "mps":
        # A worker venv can have a CPU-only torch (the AudioCraft venv pins torch 2.1 CPU): asking it for
        # cuda raises "Torch not compiled with CUDA enabled", so run on the CPU instead of failing.
        try:
            import torch  # type: ignore[import-not-found]

            ok = torch.cuda.is_available() if device.startswith("cuda") else torch.backends.mps.is_available()
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            return "cpu"
    return device
