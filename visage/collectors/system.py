"""Static system-spec collector — full system context for benchmark results.

Captured once per benchmark run (not per sample) so every result carries the
machine identity needed to compare or reproduce it later:

- CPU model, logical/physical core counts, cpufreq governor state at run time
- Memory capacity and speed
- Disk models
- GPU model (if present)
- OS name/version, kernel version

Every field is sourced locally (``/proc``, ``/sys``, ``platform``,
``dmidecode`` when readable) and reuses data already read elsewhere where
practical. Fields that cannot be read are recorded as the explicit sentinel
string :data:`UNAVAILABLE` — never silently omitted, never fabricated.
"""

from __future__ import annotations

import datetime
import logging
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

UNAVAILABLE = "unavailable"

_PROC_CPUINFO = Path("/proc/cpuinfo")
_CPUFREQ_GOV_FMT = "/sys/devices/system/cpu/cpu{}/cpufreq/scaling_governor"
_SYS_BLOCK = Path("/sys/class/block")


# ---------------------------------------------------------------------------
# small local readers
# ---------------------------------------------------------------------------


def _read_cpu_model(cpuinfo_path: Path = _PROC_CPUINFO) -> str:
    """Model name from /proc/cpuinfo (mirrors collectors.cpu parsing)."""
    try:
        with open(cpuinfo_path) as f:
            for line in f:
                key, _, val = line.partition(":")
                if key.strip() == "model name":
                    return val.strip()
    except OSError as exc:
        log.debug("cpuinfo model unreadable: %s", exc)
    return UNAVAILABLE


def _read_core_counts(
    cpuinfo_path: Path = _PROC_CPUINFO,
) -> tuple[int | str, int | str]:
    """(physical, logical) core counts.

    Physical requires ``physical id``/``core id`` pairs in /proc/cpuinfo,
    which some architectures and VMs do not expose.
    """
    logical = 0
    physical_ids: set[tuple[str, str]] = set()
    saw_topology = False
    try:
        with open(cpuinfo_path) as f:
            topo: dict[str, str] = {}
            for line in f:
                line = line.strip()
                if not line:
                    # End of one processor block.
                    if topo:
                        phys = topo.get("physical id")
                        core = topo.get("core id")
                        if phys is not None and core is not None:
                            saw_topology = True
                            physical_ids.add((phys, core))
                        topo = {}
                    continue
                key, _, val = line.partition(":")
                key = key.strip()
                if key in ("physical id", "core id"):
                    topo[key] = val.strip()
                elif key == "processor":
                    logical += 1
            if topo:
                phys = topo.get("physical id")
                core = topo.get("core id")
                if phys is not None and core is not None:
                    saw_topology = True
                    physical_ids.add((phys, core))
    except OSError as exc:
        log.debug("cpuinfo topology unreadable: %s", exc)
        return UNAVAILABLE, UNAVAILABLE

    if logical == 0:
        return UNAVAILABLE, UNAVAILABLE
    physical: int | str = len(physical_ids) if saw_topology else UNAVAILABLE
    return physical, logical


def _format_governors(governors: set[str]) -> str:
    """Join per-CPU governor values into one scalar (or 'unavailable')."""
    if not governors:
        return UNAVAILABLE
    if len(governors) == 1:
        return next(iter(governors))
    return ",".join(sorted(governors))


def _read_governor() -> str:
    """cpufreq governor state across all logical CPUs at read time."""
    governors: set[str] = set()
    n_cpus = _logical_count_for_iter()
    for i in range(n_cpus):
        try:
            with open(_CPUFREQ_GOV_FMT.format(i)) as f:
                governors.add(f.read().strip())
        except OSError:
            return UNAVAILABLE
    return _format_governors(governors)


def _logical_count_for_iter() -> int:
    """Cheap logical-CPU count used to probe per-core sysfs paths."""
    return os.cpu_count() or 0


def _read_memory_speed(dmi_cmd: str | None = "auto") -> str:
    """Memory speed via dmidecode (requires root); unavailable otherwise.

    Pass ``dmi_cmd=None`` (or an empty lookup) to force the unavailable path.
    """
    if dmi_cmd == "auto":
        dmi = shutil.which("dmidecode")
    else:
        dmi = dmi_cmd
    if not dmi:
        return UNAVAILABLE
    try:
        out = subprocess.run(
            [dmi, "-t", "17"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("dmidecode failed: %s", exc)
        return UNAVAILABLE
    if out.returncode != 0:
        return UNAVAILABLE
    speeds: set[str] = set()
    for line in out.stdout.splitlines():
        key, _, val = line.partition(":")
        if key.strip().lower() == "speed":
            val = val.strip()
            if val and not val.lower().startswith(("unknown", "config")):
                speeds.add(val)
    return _format_governors(speeds)


def _read_disk_models(block_dir: Path = _SYS_BLOCK) -> list[str] | str:
    """Physical disk models from /sys/class/block/*/device/model."""
    models: list[str] = []
    try:
        entries = sorted(Path(block_dir).iterdir())
    except OSError as exc:
        log.debug("/sys/class/block unreadable: %s", exc)
        return UNAVAILABLE
    for dev in entries:
        name = dev.name
        if name.startswith(("loop", "ram", "zram", "dm-", "sr")):
            continue
        model_file = dev / "device" / "model"
        try:
            model = model_file.read_text().strip()
        except OSError:
            continue
        if model and model not in models:
            models.append(model)
    return models if models else UNAVAILABLE


def _read_os_release(path: Path = Path("/etc/os-release")) -> dict[str, str]:
    """OS name/version from an os-release style file."""
    info: dict[str, str] = {}
    try:
        with open(path) as f:
            for line in f:
                key, _, val = line.partition("=")
                info[key.strip()] = val.strip().strip('"')
    except OSError as exc:
        log.debug("/etc/os-release unreadable: %s", exc)
    name = info.get("NAME") or info.get("PRETTY_NAME") or UNAVAILABLE
    version = info.get("VERSION_ID") or info.get("BUILD_ID") or UNAVAILABLE
    return {"name": name, "version": version}


def _read_gpu_model() -> dict[str, Any]:
    """GPU model name(s) via the existing GPU collector."""
    from visage.collectors import gpu as gpu_col

    try:
        data = gpu_col.collect()
    except Exception as exc:  # NVML/AMDSMI init can raise beyond OSError
        log.debug("gpu collector failed: %s", exc)
        return {"available": False, "model": UNAVAILABLE}
    finally:
        try:
            gpu_col.close()
        except Exception as exc:  # pragma: no cover - defensive
            log.debug("gpu close failed: %s", exc)

    return _gpu_model_from_payload(data)


def _gpu_model_from_payload(data: dict[str, Any]) -> dict[str, Any]:
    if not data.get("available"):
        return {"available": False, "model": UNAVAILABLE}

    names: list[str] = []
    for g in data.get("gpus") or []:
        n = g.get("name")
        if n:
            names.append(n)
    if not names and data.get("name"):
        names.append(data["name"])
    if not names:
        return {"available": True, "model": UNAVAILABLE}
    return {"available": True, "model": names[0] if len(names) == 1 else names}


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------


def collect_system_spec() -> dict[str, Any]:
    """Collect the static system specification, once per benchmark run.

    Returns a plain dict safe for JSON serialization. Unreadable fields hold
    the explicit :data:`UNAVAILABLE` sentinel.
    """
    from visage.collectors import memory as mem_col

    mem_total: Any
    try:
        mem_total = mem_col.collect().get("total", 0)
        if not mem_total:
            mem_total = UNAVAILABLE
    except Exception as exc:
        log.debug("memory collector failed: %s", exc)
        mem_total = UNAVAILABLE

    physical, logical = _read_core_counts()

    return {
        "captured_at_unix": datetime.datetime.now(
            datetime.timezone.utc
        ).timestamp(),
        "cpu": {
            "model": _read_cpu_model(),
            "cores_physical": physical,
            "cores_logical": logical,
            "governor": _read_governor(),
        },
        "memory": {
            "total_bytes": mem_total,
            "speed": _read_memory_speed(),
        },
        "disk_models": _read_disk_models(),
        "gpu": _read_gpu_model(),
        "os": _read_os_release(),
        "kernel": platform.release(),
    }


def collect_run_context(top_n: int = 10) -> dict[str, Any]:
    """Capture secondary-collector context OUTSIDE any isolated window.

    Attaches pressure-stall info, thermal/power sensors, and a top-process
    snapshot to a benchmark run so ambient system load is visible next to
    the numbers.
    """
    from visage.collectors import process as proc_col
    from visage.collectors.psi import collect as collect_psi
    from visage.collectors.sensors import collect as collect_sensors

    context: dict[str, Any] = {}
    for key, fn in (
        ("psi", collect_psi),
        ("sensors", collect_sensors),
        ("processes", lambda: proc_col.collect(top_n=top_n)),
    ):
        try:
            context[key] = fn()
        except Exception as exc:
            log.debug("context collector %s failed: %s", key, exc)
            context[key] = {"error": str(exc)}
    return context


def summarize_spec(spec: dict[str, Any]) -> list[str]:
    """Human-readable one-liners for embedding in reports/logs."""
    cpu = spec.get("cpu", {})
    mem = spec.get("memory", {})
    gpu = spec.get("gpu", {})
    os_info = spec.get("os", {})

    def fmt(val: Any) -> str:
        return str(val)

    return [
        f"CPU: {fmt(cpu.get('model'))} "
        f"(physical: {fmt(cpu.get('cores_physical'))}, logical: {fmt(cpu.get('cores_logical'))})",
        f"Governor: {fmt(cpu.get('governor'))}",
        f"Memory: {fmt(mem.get('total_bytes'))} bytes, speed: {fmt(mem.get('speed'))}",
        f"Disk: {fmt(spec.get('disk_models'))}",
        f"GPU: {fmt(gpu.get('model') if isinstance(gpu, dict) else gpu)}",
        f"OS: {fmt(os_info.get('name'))} {fmt(os_info.get('version'))}",
        f"Kernel: {fmt(spec.get('kernel'))}",
    ]
