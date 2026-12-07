"""Cloud provider adapters (optional fallback)."""

from .base import CloudProvider, get_provider, register_provider, registered_providers

__all__ = ["CloudProvider", "get_provider", "register_provider", "registered_providers"]
