"""Optional cloud fallback adapters (CLAUDE.md rule 4: local-first, cloud-optional).

A provider is used only when ``settings.cloud_provider`` names a registered adapter and the
local ComfyUI instance is unreachable. No adapters ship by default; add one by subclassing
:class:`CloudProvider` in a new module here and calling :func:`register_provider` on import
(then import that module from ``providers/__init__.py``).
"""

from __future__ import annotations

import abc
from pathlib import Path
from typing import Optional


class CloudProvider(abc.ABC):
    """Generates media remotely and writes the result to ``out_path`` (suffix chosen by the provider)."""

    name: str = "base"

    @abc.abstractmethod
    async def generate_video(
        self, prompt: str, duration_sec: float, width: int, height: int, out_path: Path, condition_image: Optional[Path] = None
    ) -> Path: ...

    @abc.abstractmethod
    async def generate_image(self, prompt: str, width: int, height: int, out_path: Path) -> Path: ...


_REGISTRY: dict[str, type[CloudProvider]] = {}


def register_provider(cls: type[CloudProvider]) -> type[CloudProvider]:
    _REGISTRY[cls.name] = cls
    return cls


def get_provider(name: Optional[str]) -> Optional[CloudProvider]:
    if not name:
        return None
    cls = _REGISTRY.get(name)
    return cls() if cls else None


def registered_providers() -> list[str]:
    return sorted(_REGISTRY)
