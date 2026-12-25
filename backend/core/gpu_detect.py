"""Torch-free GPU discovery, so mixed-vendor rigs (e.g. NVIDIA + AMD) are visible even before
PyTorch is installed.

* NVIDIA: ``nvidia-smi`` (vendor binary, argument list) -> ``cuda:N`` in CUDA ordinal order.
* Windows, any vendor: DXGI adapter enumeration via ``ctypes`` -> non-NVIDIA adapters become
  ``dml:N`` (N = DXGI adapter index, which is the ordinal ``torch_directml.device(N)`` uses).
"""

from __future__ import annotations

import ctypes
import logging
import platform
import shutil
import subprocess
from typing import Any

log = logging.getLogger(__name__)

VENDORS = {0x10DE: "nvidia", 0x1002: "amd", 0x1022: "amd", 0x8086: "intel", 0x1414: "microsoft"}


def _sysctl(name: str) -> str:
    try:
        out = subprocess.run(["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def apple_gpu_budget_gb(ram_gb: float) -> float:
    """Memory macOS lets the GPU use by default: about two thirds of RAM up to 36 GB, three quarters above."""
    return round(ram_gb * (0.67 if ram_gb <= 36 else 0.75), 1)


def apple_silicon_info(sysctl: Any = None) -> dict[str, Any]:
    """``{"chip": "Apple M1 Max", "ram_gb": 32.0, "gpu_budget_gb": 21.4}`` on a Mac (empty values elsewhere).
    Unified memory is shared by CPU and GPU, so the budget, not the total, decides which models fit."""
    read = sysctl or _sysctl
    chip = read("machdep.cpu.brand_string") or "Apple Silicon"
    try:
        ram_gb = round(int(read("hw.memsize")) / 1024**3, 1)
    except ValueError:
        ram_gb = 0.0
    return {"chip": chip, "ram_gb": ram_gb or None, "gpu_budget_gb": apple_gpu_budget_gb(ram_gb) if ram_gb else None}


def nvidia_smi_devices() -> list[dict[str, Any]]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        proc = subprocess.run(
            [exe, "--query-gpu=index,name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    devices = []
    for line in proc.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3 and parts[0].isdigit():
            mem = round(float(parts[2]) / 1024, 1) if parts[2].replace(".", "", 1).isdigit() else None
            devices.append({"id": f"cuda:{parts[0]}", "name": parts[1], "memory_gb": mem, "vendor": "nvidia", "runtime": "cuda"})
    return devices


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", ctypes.c_uint32), ("HighPart", ctypes.c_int32)]


class _DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [
        ("Description", ctypes.c_wchar * 128),
        ("VendorId", ctypes.c_uint),
        ("DeviceId", ctypes.c_uint),
        ("SubSysId", ctypes.c_uint),
        ("Revision", ctypes.c_uint),
        ("DedicatedVideoMemory", ctypes.c_size_t),
        ("DedicatedSystemMemory", ctypes.c_size_t),
        ("SharedSystemMemory", ctypes.c_size_t),
        ("AdapterLuid", _LUID),
        ("Flags", ctypes.c_uint),
    ]


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]


# IID_IDXGIFactory1 = {770aae78-f26f-4dba-a829-253c83d1b387}
_IID_IDXGIFactory1 = _GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
_DXGI_ADAPTER_FLAG_SOFTWARE = 2
_DXGI_ERROR_NOT_FOUND = 0x887A0002


def _com_method(obj: ctypes.c_void_p, index: int, restype: Any, *argtypes: Any) -> Any:
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(vtable[index])


def dxgi_adapters() -> list[dict[str, Any]]:
    """All hardware display adapters on Windows (empty elsewhere or on failure)."""
    if platform.system() != "Windows":
        return []
    try:
        dxgi = ctypes.WinDLL("dxgi")
        factory = ctypes.c_void_p()
        hr = dxgi.CreateDXGIFactory1(ctypes.byref(_IID_IDXGIFactory1), ctypes.byref(factory))
        if hr != 0 or not factory:
            return []
        adapters = []
        # IDXGIFactory1 vtable: IUnknown(0-2) IDXGIObject(3-6) IDXGIFactory(7-11) EnumAdapters1=12
        enum_adapters1 = _com_method(factory, 12, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
        index = 0
        while index < 16:
            adapter = ctypes.c_void_p()
            hr = enum_adapters1(factory, index, ctypes.byref(adapter))
            if ctypes.c_uint32(hr).value == _DXGI_ERROR_NOT_FOUND or hr != 0:
                break
            desc = _DXGI_ADAPTER_DESC1()
            # IDXGIAdapter1 vtable: IUnknown(0-2) IDXGIObject(3-6) IDXGIAdapter(7-9) GetDesc1=10
            _com_method(adapter, 10, ctypes.c_long, ctypes.POINTER(_DXGI_ADAPTER_DESC1))(adapter, ctypes.byref(desc))
            _com_method(adapter, 2, ctypes.c_ulong)(adapter)  # Release
            if not desc.Flags & _DXGI_ADAPTER_FLAG_SOFTWARE:
                adapters.append(
                    {
                        "dxgi_index": index,
                        "name": desc.Description.strip(),
                        "vendor": VENDORS.get(desc.VendorId, f"0x{desc.VendorId:04x}"),
                        "memory_gb": round(desc.DedicatedVideoMemory / 1024**3, 1) or None,
                    }
                )
            index += 1
        _com_method(factory, 2, ctypes.c_ulong)(factory)  # Release
        return adapters
    except (OSError, AttributeError, ValueError) as exc:
        log.debug("DXGI enumeration failed: %s", exc)
        return []


def directml_available() -> bool:
    try:
        import torch_directml  # type: ignore[import-not-found]  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


def secondary_gpus() -> list[dict[str, Any]]:
    """Non-NVIDIA hardware GPUs usable as an auxiliary lane (``dml:N`` on Windows)."""
    dml = directml_available()
    return [
        {
            "id": f"dml:{a['dxgi_index']}",
            "name": a["name"],
            "memory_gb": a["memory_gb"],
            "vendor": a["vendor"],
            "runtime": "directml" if dml else "none",
        }
        for a in dxgi_adapters()
        if a["vendor"] not in ("nvidia", "microsoft")
    ]
