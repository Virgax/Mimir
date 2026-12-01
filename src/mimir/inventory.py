"""Hardware inventory: CPU, memory, GPU-usable memory, disk, and whether Python runs natively.

Spec section 3: model choice comes from this output, not from an assumed 128 GB.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import psutil

GB = 1024**3


@dataclass
class GPU:
    name: str
    memory_gb: float | None
    driver: str | None


@dataclass
class Inventory:
    os: str
    os_version: str
    machine: str  # what the OS reports for the hardware
    python_arch: str  # what this Python process was built for
    python_version: str
    emulated: bool | None  # True if Python runs under x64 emulation on an Arm64 machine
    cpu: str
    cores_physical: int | None
    cores_logical: int | None
    memory_total_gb: float
    memory_available_gb: float
    gpus: list[GPU]
    unified_memory: bool
    disk_free_gb: float
    disk_path: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def model_budget_gb(self) -> float:
        """Memory we can reasonably give to model weights + KV cache."""
        dedicated = [g.memory_gb for g in self.gpus if g.memory_gb]
        if dedicated and not self.unified_memory:
            return max(dedicated) * 0.9
        # Unified memory (Apple silicon, N1X-class Arm laptops): keep ~16 GB for the OS,
        # Office and Mimir itself, and use at most ~75% of the total for models.
        return max(0.0, min(self.memory_total_gb * 0.75, self.memory_total_gb - 16))


def _windows_hardware_arch() -> str:
    ident = os.environ.get("PROCESSOR_IDENTIFIER", "")
    if "ARM" in ident.upper():
        return "ARM64"
    return os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get(
        "PROCESSOR_ARCHITECTURE", platform.machine())


def _python_arch() -> str:
    if sys.platform == "win32":
        import sysconfig

        plat = sysconfig.get_platform()  # 'win-arm64' or 'win-amd64'
        return "ARM64" if "arm64" in plat else "AMD64" if "amd64" in plat else plat
    return platform.machine()


def _gpus() -> list[GPU]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            try:
                mem: float | None = round(float(parts[1]) / 1024, 1)
            except ValueError:
                mem = None  # unified-memory parts can report "[N/A]"
            gpus.append(GPU(parts[0], mem, parts[2]))
    return gpus


def collect(disk_path: Path | None = None) -> Inventory:
    machine = _windows_hardware_arch() if sys.platform == "win32" else platform.machine()
    py_arch = _python_arch()
    norm = {"aarch64": "ARM64", "arm64": "ARM64", "x86_64": "AMD64", "amd64": "AMD64"}
    hw, py = norm.get(machine.lower(), machine), norm.get(py_arch.lower(), py_arch)
    emulated = (hw == "ARM64" and py != "ARM64") if hw in {"ARM64", "AMD64"} else None
    vm = psutil.virtual_memory()
    path = disk_path or Path.home()
    try:
        free = shutil.disk_usage(path).free / GB
    except OSError:
        free = 0.0
    gpus = _gpus()
    unified = (sys.platform == "darwin" and hw == "ARM64") or (
        hw == "ARM64" and any(g.memory_gb is None for g in gpus)) or (hw == "ARM64" and not gpus)
    return Inventory(
        os=platform.system(), os_version=platform.version(), machine=hw, python_arch=py,
        python_version=platform.python_version(), emulated=emulated,
        cpu=platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER", "") or hw,
        cores_physical=psutil.cpu_count(logical=False), cores_logical=psutil.cpu_count(),
        memory_total_gb=round(vm.total / GB, 1), memory_available_gb=round(vm.available / GB, 1),
        gpus=gpus, unified_memory=unified, disk_free_gb=round(free, 1), disk_path=str(path),
    )


def recommend(inv: Inventory) -> dict[str, str]:
    """Model *classes* per role for this budget. Exact tags are chosen and verified by the
    operator (docs/models.md): local weights, native tool calling, licence, origin."""
    budget = inv.model_budget_gb()
    if budget >= 80:
        agent = "100B+ MoE class (~65 GB at 4-bit), e.g. gpt-oss-120b"
    elif budget >= 40:
        agent = "~30B class (~20 GB at 4-bit)"
    elif budget >= 14:
        agent = "~20B class (~13 GB), e.g. gpt-oss-20b"
    else:
        agent = "7-9B class; expect weak multi-step tool use"
    return {
        "budget_gb": f"{budget:.0f}",
        "agent": agent,
        "fast": "~20-30B class" if budget >= 40 else "same model as agent",
        "classifier": "4-9B class",
        "embed": "multilingual EN/FR embedding model (~0.6 GB)",
    }
