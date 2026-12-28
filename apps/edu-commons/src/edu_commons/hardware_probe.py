"""Distro-ready hardware probing (pure Python stdlib).

``llama-server --list-devices`` prints one line per accelerator, for example::

    Vulkan0: AMD Radeon RX Vega 64 (8176 MiB, 7600 MiB free)
    CUDA0: NVIDIA GeForce RTX 3060 (12288 MiB, 11500 MiB free)

This module turns that text into :class:`DetectedDevice` records, picks the
launch tier the manifest allows, and returns a declarative
:class:`HardwareLaunchPlan` — the CLI flags plus the environment overrides a
launcher needs.

The CPU fallback is not just "no ``--device`` flag": ``GGML_VK_VISIBLE_DEVICES``
is explicitly set to the empty string so a Vulkan-enabled build does not try to
open a device and die with an out-of-memory error on a machine that has no
VRAM to give. ``CUDA_VISIBLE_DEVICES`` is cleared for the same reason.

An Intel integrated GPU reports less free VRAM than the manifest's 5500 MiB
floor, so the probe selects ``cpu_fallback``: ``-ngl 0``, ``-c 4096``, no flash
attention, no ``--device``, and the empty device-visibility overrides above.
:mod:`edu_commons.llama_launcher` is the ``python -m`` entry point that prints
or runs the plan this module selects.

Stdlib only: ``dataclasses``, ``re``, ``subprocess``, ``urllib``.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from .manifest_schema import CPU_TIER, EduCartridgeManifest, HardwareTier

DEFAULT_LLAMA_SERVER = "llama-server"

#: ``--list-devices`` must answer inside this budget or we fall back to CPU.
LIST_DEVICES_TIMEOUT_S = 3.0

#: Which manifest tier each llama.cpp backend maps to.
BACKEND_TIER = {"cuda": "gpu_cuda", "vulkan": "gpu_vulkan"}

#: Deterministic tie-break between equally-free devices.
BACKEND_RANK = {"cuda": 0, "vulkan": 1}

_BACKEND_ALIASES = {
    "cuda": "cuda",
    "vulkan": "vulkan",
    "metal": "metal",
    "sycl": "sycl",
    "rocm": "rocm",
    "hip": "rocm",
}

_DEVICE_RE = re.compile(
    r"^(?P<device>(?P<backend>[A-Za-z]+)(?P<index>\d+))\s*:\s*(?P<name>.+?)\s*"
    r"\((?P<total>\d+)\s*MiB,\s*(?P<free>\d+)\s*MiB\s+free\)\s*$"
)


@dataclass(frozen=True)
class DetectedDevice:
    """One accelerator line from ``llama-server --list-devices``."""

    device_id: str
    backend: str
    index: int
    name: str
    total_mib: int
    free_mib: int


@dataclass(frozen=True)
class HardwareLaunchPlan:
    """Declarative launch: tier name, CLI flags, environment overrides."""

    tier: str
    device_id: str | None
    args: tuple[str, ...]
    env_overrides: Mapping[str, str]
    ctx_size: int
    n_gpu_layers: int
    recommended_model: str
    flash_attn: bool
    port: int

    @property
    def env(self) -> dict[str, str]:
        """``env_overrides`` as a plain dict (for ``subprocess``)."""
        return dict(self.env_overrides)

    @property
    def is_cpu_fallback(self) -> bool:
        return self.tier == CPU_TIER

    def command(
        self, binary: str = DEFAULT_LLAMA_SERVER, model_path: Path | str | None = None
    ) -> list[str]:
        """The argv to launch ``llama-server`` with this plan."""
        argv = [binary]
        if model_path is not None:
            argv.extend(["-m", str(model_path)])
        argv.extend(self.args)
        return argv


def parse_llama_devices_output(stdout: str) -> list[DetectedDevice]:
    """Parse ``llama-server --list-devices`` output.

    Lines that are not device lines (``Available devices:``, ggml warnings,
    blank lines) are ignored; a device line with an unknown backend is skipped
    rather than guessed at.
    """
    devices: list[DetectedDevice] = []
    for raw in (stdout or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _DEVICE_RE.match(line)
        if not match:
            continue
        backend = _BACKEND_ALIASES.get(match.group("backend").lower())
        if backend is None:
            continue
        devices.append(
            DetectedDevice(
                device_id=match.group("device"),
                backend=backend,
                index=int(match.group("index")),
                name=match.group("name").strip(),
                total_mib=int(match.group("total")),
                free_mib=int(match.group("free")),
            )
        )
    return devices


def _base_args(tier: HardwareTier, port: int) -> list[str]:
    return [
        "--port",
        str(port),
        "-c",
        str(tier.ctx_size),
        "-ngl",
        str(tier.n_gpu_layers),
        "--cache-type-k",
        tier.cache_type_k,
        "--cache-type-v",
        tier.cache_type_v,
    ]


def _gpu_plan(
    device: DetectedDevice, tier_name: str, tier: HardwareTier, port: int
) -> HardwareLaunchPlan:
    args = _base_args(tier, port) + ["--device", device.device_id]
    if tier.flash_attn:
        args.append("--flash-attn")
    if device.backend == "cuda":
        env = {"CUDA_VISIBLE_DEVICES": str(device.index)}
    else:
        env = {"GGML_VK_VISIBLE_DEVICES": str(device.index)}
    return HardwareLaunchPlan(
        tier=tier_name,
        device_id=device.device_id,
        args=tuple(args),
        env_overrides=env,
        ctx_size=tier.ctx_size,
        n_gpu_layers=tier.n_gpu_layers,
        recommended_model=tier.recommended_model,
        flash_attn=tier.flash_attn,
        port=port,
    )


def _cpu_plan(manifest: EduCartridgeManifest, port: int) -> HardwareLaunchPlan:
    tier = manifest.hardware_tiers.tier(CPU_TIER)
    return HardwareLaunchPlan(
        tier=CPU_TIER,
        device_id=None,
        args=tuple(_base_args(tier, port)),
        # Empty string, not "unset": a Vulkan build with a stale device index
        # in the environment tries to allocate on it and fails with OOM.
        env_overrides={"GGML_VK_VISIBLE_DEVICES": "", "CUDA_VISIBLE_DEVICES": ""},
        ctx_size=tier.ctx_size,
        n_gpu_layers=tier.n_gpu_layers,
        recommended_model=tier.recommended_model,
        flash_attn=tier.flash_attn,
        port=port,
    )


def select_hardware_profile(
    devices: Sequence[DetectedDevice], manifest: EduCartridgeManifest
) -> HardwareLaunchPlan:
    """Pick the best eligible GPU tier, else the CPU fallback.

    Eligible means: the device's backend maps to a tier in the manifest *and*
    its free VRAM meets that tier's ``min_free_vram_mib``. The highest free
    VRAM wins; ties break CUDA before Vulkan, then lowest index, then device
    id — so the same host always gets the same plan.
    """
    tiers = manifest.hardware_tiers.tiers
    port = manifest.hardware_tiers.port
    candidates: list[tuple[DetectedDevice, str, HardwareTier]] = []
    for device in devices:
        tier_name = BACKEND_TIER.get(device.backend)
        if tier_name is None or tier_name not in tiers:
            continue
        tier = tiers[tier_name]
        if device.free_mib < tier.min_free_vram_mib:
            continue
        candidates.append((device, tier_name, tier))
    if not candidates:
        return _cpu_plan(manifest, port)
    candidates.sort(
        key=lambda item: (
            -item[0].free_mib,
            BACKEND_RANK.get(item[0].backend, 99),
            item[0].index,
            item[0].device_id,
        )
    )
    device, tier_name, tier = candidates[0]
    return _gpu_plan(device, tier_name, tier, port)


@dataclass(frozen=True)
class HardwareProbeResult:
    """What the probe found and which plan it chose."""

    plan: HardwareLaunchPlan
    devices: tuple[DetectedDevice, ...]
    binary: str
    error: str | None = None

    @property
    def used_cpu_fallback(self) -> bool:
        return self.plan.is_cpu_fallback


def probe_host_hardware(
    manifest: EduCartridgeManifest, llama_server_bin: str = DEFAULT_LLAMA_SERVER
) -> HardwareProbeResult:
    """Run ``llama-server --list-devices`` and choose a launch plan.

    A missing binary, a non-zero exit, a decode failure or a timeout all end in
    the same place: an empty device list and the ``cpu_fallback`` plan, with
    the reason kept in ``error``.
    """
    try:
        completed = subprocess.run(
            [llama_server_bin, "--list-devices"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=LIST_DEVICES_TIMEOUT_S,
            check=False,
        )
    except FileNotFoundError:
        error = "llama-server binary not found: %s" % llama_server_bin
    except subprocess.TimeoutExpired:
        error = "llama-server --list-devices timed out after %.1fs" % LIST_DEVICES_TIMEOUT_S
    except OSError as exc:
        error = "llama-server --list-devices failed: %s" % exc
    else:
        if completed.returncode != 0:
            error = "llama-server --list-devices exited %d: %s" % (
                completed.returncode,
                (completed.stderr or "").strip()[:200],
            )
        else:
            devices = tuple(parse_llama_devices_output(completed.stdout))
            return HardwareProbeResult(
                plan=select_hardware_profile(devices, manifest),
                devices=devices,
                binary=llama_server_bin,
            )
    return HardwareProbeResult(
        plan=select_hardware_profile((), manifest),
        devices=(),
        binary=llama_server_bin,
        error=error,
    )
