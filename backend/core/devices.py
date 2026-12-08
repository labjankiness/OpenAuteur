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
    return device
