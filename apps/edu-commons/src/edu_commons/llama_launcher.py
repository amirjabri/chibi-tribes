"""Manifest-driven llama-server launcher (pure stdlib).

    python -m edu_commons.llama_launcher --json
    python -m edu_commons.llama_launcher --model ~/edu-packs/models/1.5b-q4_k_m.gguf --run

The manifest stays the single source of truth. :func:`hardware_probe.probe_host_hardware`
reads ``llama-server --list-devices`` and selects ``gpu_vulkan`` / ``gpu_cuda``
only when a device clears that tier's 5500 MiB free-VRAM floor; otherwise it
selects ``cpu_fallback`` (``-ngl 0``, ``-c 4096``, no flash attention, no
``--device``, and empty ``GGML_VK_VISIBLE_DEVICES`` / ``CUDA_VISIBLE_DEVICES``
so a GPU build does not try to open an unusable integrated GPU).

Without ``--run`` the plan is printed so it can be copied or parsed; with
``--run`` the binary is exec'd directly (``shell=False``) with the plan's
environment merged over ``os.environ``.

Stdlib only (like ``studio_launcher``): ``argparse``, ``json``, ``os``,
``shutil``, ``subprocess``, ``sys``.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from typing import Any, Sequence

from .hardware_probe import DEFAULT_LLAMA_SERVER, DetectedDevice, probe_host_hardware
from .manifest_schema import load_manifest


def _device_payload(device: DetectedDevice) -> dict[str, Any]:
    """JSON-ready view of one :class:`DetectedDevice`."""
    return {
        "backend": device.backend,
        "device_id": device.device_id,
        "free_mib": device.free_mib,
        "index": device.index,
        "name": device.name,
        "total_mib": device.total_mib,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m edu_commons.llama_launcher`` — print or run the host plan."""
    parser = argparse.ArgumentParser(
        prog="python -m edu_commons.llama_launcher",
        description="Probe llama-server devices and print or run the manifest launch plan.",
    )
    parser.add_argument(
        "--binary",
        default=DEFAULT_LLAMA_SERVER,
        help="llama-server executable to probe and run (default: %(default)s)",
    )
    parser.add_argument("--model", help="path to a .gguf model (required with --run)")
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the plan as JSON instead of human-readable lines",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="exec llama-server with the selected plan (shell=False)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.run and not args.model:
        print(
            "llama_launcher: --run requires --model PATH/to/model.gguf",
            file=sys.stderr,
        )
        return 2

    result = probe_host_hardware(load_manifest(), llama_server_bin=args.binary)
    plan = result.plan
    command = plan.command(args.binary, model_path=args.model)

    if args.json:
        print(
            json.dumps(
                {
                    "binary": result.binary,
                    "command": command,
                    "devices": [_device_payload(device) for device in result.devices],
                    "env": plan.env,
                    "error": result.error,
                    "port": plan.port,
                    "recommended_model": plan.recommended_model,
                    "tier": plan.tier,
                },
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(
            "llama_launcher: tier=%s port=%d device=%s"
            % (plan.tier, plan.port, plan.device_id or "-")
        )
        if result.error:
            print("llama_launcher: probe note: %s" % result.error, file=sys.stderr)
        print(
            "llama_launcher: env %s"
            % " ".join(
                "%s=%s" % (key, value) for key, value in sorted(plan.env.items())
            )
        )
        print("llama_launcher: command %s" % " ".join(command))

    if not args.run:
        return 0
    resolved = shutil.which(args.binary)
    if resolved is None:
        print(
            "llama_launcher: llama-server binary not found: %s — install llama.cpp"
            " (Ubuntu: apt install llama.cpp-tools) or pass --binary PATH" % args.binary,
            file=sys.stderr,
        )
        return 2
    command[0] = resolved
    merged = dict(os.environ)
    merged.update(plan.env)
    print("llama_launcher: running %s" % " ".join(command), file=sys.stderr)
    try:
        completed = subprocess.run(command, env=merged, check=False)
    except OSError as exc:
        print("llama_launcher: could not start %s: %s" % (resolved, exc), file=sys.stderr)
        return 2
    return int(completed.returncode)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["main"]
