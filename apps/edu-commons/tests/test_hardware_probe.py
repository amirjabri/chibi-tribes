"""Hardware probing (gate 3): tier selection, VRAM floors and CPU fallback.

``test_hardware_probe_selects_valid_tier_and_cpu_fallback`` covers a Vulkan
8 GB card, a CUDA card, a low-VRAM card that must fall back to ``cpu_fallback``
(with ``GGML_VK_VISIBLE_DEVICES=""`` and ``-ngl 0``), and a missing
``llama-server`` binary. ``LlamaLauncherCliTests`` runs the
``python -m edu_commons.llama_launcher`` entry point against a fake
``llama-server`` that reports an Intel HD 4000 (integrated graphics) and
asserts the printed/executed CPU plan.
"""

from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from edu_commons.hardware_probe import (  # noqa: E402
    DetectedDevice,
    parse_llama_devices_output,
    probe_host_hardware,
    select_hardware_profile,
)
from edu_commons.llama_launcher import main  # noqa: E402
from edu_commons.manifest_schema import load_manifest  # noqa: E402

VULKAN_VEGA = "  Vulkan0: AMD Radeon RX Vega 64 (8176 MiB, 7600 MiB free)"
CUDA_3060 = "  CUDA0: NVIDIA GeForce RTX 3060 (12288 MiB, 11500 MiB free)"
INTEL_HD4000 = "  Vulkan0: Intel(R) HD Graphics 4000 (IVB GT2) (1536 MiB, 1200 MiB free)"


def flag_value(args: tuple[str, ...], flag: str) -> str:
    """Return the token after ``flag`` in an argv tuple."""
    position = args.index(flag)
    return args[position + 1]


class HardwareProbeTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest()

    def test_parse_llama_devices_output(self):
        stdout = "\n".join(
            [
                "ggml_vulkan: Found 1 Vulkan devices:",
                "Available devices:",
                VULKAN_VEGA,
                CUDA_3060,
                "",
                "not a device line at all",
                "  Metal0: Apple M2 (16384 MiB, 9000 MiB free)",
            ]
        )
        devices = parse_llama_devices_output(stdout)
        self.assertEqual([device.device_id for device in devices], ["Vulkan0", "CUDA0", "Metal0"])
        vulkan, cuda, metal = devices
        self.assertEqual(vulkan.backend, "vulkan")
        self.assertEqual(vulkan.name, "AMD Radeon RX Vega 64")
        self.assertEqual(vulkan.total_mib, 8176)
        self.assertEqual(vulkan.free_mib, 7600)
        self.assertEqual(vulkan.index, 0)
        self.assertEqual(cuda.backend, "cuda")
        self.assertEqual(cuda.name, "NVIDIA GeForce RTX 3060")
        self.assertEqual(cuda.free_mib, 11500)
        self.assertEqual(metal.backend, "metal")
        self.assertEqual(parse_llama_devices_output(""), [])

    def test_hardware_probe_selects_valid_tier_and_cpu_fallback(self):
        vulkan = parse_llama_devices_output(VULKAN_VEGA)
        cuda = parse_llama_devices_output(CUDA_3060)
        self.assertEqual(len(vulkan), 1)
        self.assertEqual(len(cuda), 1)

        # 1. Vulkan 8 GB: gpu_vulkan, q8_0 KV cache, flash attention, device flag.
        plan = select_hardware_profile(vulkan, self.manifest)
        self.assertEqual(plan.tier, "gpu_vulkan")
        self.assertEqual(plan.device_id, "Vulkan0")
        self.assertEqual(flag_value(plan.args, "-c"), "8192")
        self.assertEqual(flag_value(plan.args, "-ngl"), "99")
        self.assertEqual(flag_value(plan.args, "--cache-type-k"), "q8_0")
        self.assertEqual(flag_value(plan.args, "--cache-type-v"), "q8_0")
        self.assertEqual(flag_value(plan.args, "--device"), "Vulkan0")
        self.assertEqual(flag_value(plan.args, "--port"), "8080")
        self.assertIn("--flash-attn", plan.args)
        self.assertEqual(plan.env["GGML_VK_VISIBLE_DEVICES"], "0")
        self.assertEqual(plan.recommended_model, "4b-q4_k_m")
        self.assertEqual(
            plan.command(model_path="/packs/qwen.gguf")[:3],
            ["llama-server", "-m", "/packs/qwen.gguf"],
        )

        # 2. CUDA 12 GB: gpu_cuda.
        plan = select_hardware_profile(cuda, self.manifest)
        self.assertEqual(plan.tier, "gpu_cuda")
        self.assertEqual(plan.device_id, "CUDA0")
        self.assertEqual(flag_value(plan.args, "--device"), "CUDA0")
        self.assertEqual(flag_value(plan.args, "-ngl"), "99")
        self.assertEqual(plan.env["CUDA_VISIBLE_DEVICES"], "0")

        # 3. Both present: the card with the most free VRAM wins.
        plan = select_hardware_profile(vulkan + cuda, self.manifest)
        self.assertEqual(plan.tier, "gpu_cuda")
        self.assertEqual(plan.device_id, "CUDA0")

        # 4. Low free VRAM (below the 5500 MiB floor) falls back to CPU.
        starved = parse_llama_devices_output(
            "  Vulkan0: AMD Radeon RX Vega 64 (8176 MiB, 4096 MiB free)"
        )
        plan = select_hardware_profile(list(starved), self.manifest)
        self.assertEqual(plan.tier, "cpu_fallback")
        self.assertTrue(plan.is_cpu_fallback)
        self.assertIsNone(plan.device_id)
        self.assertEqual(flag_value(plan.args, "-ngl"), "0")
        self.assertEqual(flag_value(plan.args, "-c"), "4096")
        self.assertEqual(flag_value(plan.args, "--cache-type-k"), "q8_0")
        self.assertNotIn("--device", plan.args)
        self.assertNotIn("--flash-attn", plan.args)
        # The Vulkan build must be told to open no device at all.
        self.assertEqual(plan.env_overrides["GGML_VK_VISIBLE_DEVICES"], "")
        self.assertEqual(plan.env_overrides["CUDA_VISIBLE_DEVICES"], "")
        self.assertEqual(plan.recommended_model, "1.5b-3b-q4_k_m")

        # 5. No devices at all, or only an unsupported backend -> CPU.
        self.assertEqual(select_hardware_profile([], self.manifest).tier, "cpu_fallback")
        self.assertEqual(
            select_hardware_profile(
                parse_llama_devices_output("  Metal0: Apple M2 (16384 MiB, 9000 MiB free)"),
                self.manifest,
            ).tier,
            "cpu_fallback",
        )

        # 6. Missing binary falls back cleanly.
        missing = probe_host_hardware(
            self.manifest, llama_server_bin="/nonexistent/definitely-not-llama-server"
        )
        self.assertEqual(missing.plan.tier, "cpu_fallback")
        self.assertEqual(missing.devices, ())
        self.assertTrue(missing.used_cpu_fallback)
        self.assertIsNotNone(missing.error)
        self.assertIn("not found", missing.error)
        self.assertEqual(missing.plan.env_overrides["GGML_VK_VISIBLE_DEVICES"], "")

    def test_probe_host_hardware_parses_a_real_device_listing(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "llama-server"
            binary.write_text(
                "#!/bin/sh\n"
                'if [ "$1" = "--list-devices" ]; then\n'
                "  echo 'Available devices:'\n"
                "  echo '%s'\n"
                "  exit 0\n"
                "fi\n"
                "exit 2\n" % VULKAN_VEGA.strip(),
                encoding="utf-8",
            )
            binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
            result = probe_host_hardware(self.manifest, llama_server_bin=str(binary))
            self.assertTrue(os.access(str(binary), os.X_OK))
        self.assertIsNone(result.error)
        self.assertEqual(result.plan.tier, "gpu_vulkan")
        self.assertEqual(result.plan.device_id, "Vulkan0")
        self.assertEqual(len(result.devices), 1)
        self.assertEqual(result.devices[0].free_mib, 7600)
        self.assertEqual(result.plan.env["GGML_VK_VISIBLE_DEVICES"], "0")

    def test_a_failing_binary_falls_back_to_cpu(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "llama-server"
            binary.write_text("#!/bin/sh\necho 'boom' >&2\nexit 3\n", encoding="utf-8")
            binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
            result = probe_host_hardware(self.manifest, llama_server_bin=str(binary))
        self.assertEqual(result.plan.tier, "cpu_fallback")
        self.assertIn("exited 3", result.error)
        self.assertEqual(result.plan.env_overrides["GGML_VK_VISIBLE_DEVICES"], "")
        # Exactly at the floor still counts as eligible.
        at_floor = [DetectedDevice("Vulkan0", "vulkan", 0, "x", 8176, 5500)]
        self.assertEqual(select_hardware_profile(at_floor, self.manifest).tier, "gpu_vulkan")


class LlamaLauncherCliTests(unittest.TestCase):
    """``python -m edu_commons.llama_launcher`` on an Intel integrated GPU."""

    def _fake_server(self, tmp: str) -> tuple[Path, Path]:
        """A fake llama-server that reports an Intel HD 4000 and logs --run."""
        trace = Path(tmp) / "trace.txt"
        script = (
            "#!/bin/sh\n"
            'if [ "$1" = "--list-devices" ]; then\n'
            "  echo 'Available devices:'\n"
            "  echo '%s'\n"
            "  exit 0\n"
            "fi\n"
            'echo "ARGS:$*" >> "%s"\n'
            'echo "VK:${GGML_VK_VISIBLE_DEVICES-<unset>}" >> "%s"\n'
            'echo "CUDA:${CUDA_VISIBLE_DEVICES-<unset>}" >> "%s"\n'
            "exit 0\n" % (INTEL_HD4000.strip(), trace, trace, trace)
        )
        binary = Path(tmp) / "llama-server"
        binary.write_text(script, encoding="utf-8")
        binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
        return binary, trace

    def test_cli_prints_and_runs_the_cpu_plan_on_an_intel_igpu(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary, trace = self._fake_server(tmp)

            # 1. Human-readable plan: the 1536 MiB iGPU is below the 5500 MiB
            #    floor, so the manifest's cpu_fallback flags are printed.
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(["--binary", str(binary), "--model", "/packs/qwen.gguf"])
            self.assertEqual(code, 0, err.getvalue())
            stdout = out.getvalue()
            self.assertIn("tier=cpu_fallback", stdout)
            self.assertIn("device=-", stdout)
            self.assertIn("GGML_VK_VISIBLE_DEVICES=", stdout)
            self.assertIn("CUDA_VISIBLE_DEVICES=", stdout)
            self.assertIn("-ngl 0", stdout)
            self.assertIn("-c 4096", stdout)
            self.assertIn("--cache-type-k q8_0", stdout)
            self.assertIn("--cache-type-v q8_0", stdout)
            self.assertIn("-m /packs/qwen.gguf", stdout)
            self.assertNotIn("--flash-attn", stdout)
            self.assertNotIn("--device", stdout)
            self.assertEqual(err.getvalue(), "")

            # 2. --json keeps the same plan machine-readable.
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(
                    ["--binary", str(binary), "--model", "/packs/qwen.gguf", "--json"]
                )
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["tier"], "cpu_fallback")
            self.assertEqual(payload["port"], 8080)
            self.assertEqual(payload["recommended_model"], "1.5b-3b-q4_k_m")
            self.assertEqual(payload["env"]["GGML_VK_VISIBLE_DEVICES"], "")
            self.assertEqual(payload["env"]["CUDA_VISIBLE_DEVICES"], "")
            self.assertEqual(flag_value(tuple(payload["command"]), "-ngl"), "0")
            self.assertEqual(flag_value(tuple(payload["command"]), "-c"), "4096")
            self.assertEqual(payload["devices"][0]["device_id"], "Vulkan0")
            self.assertEqual(payload["devices"][0]["free_mib"], 1200)

            # 3. --run execs the binary with the CPU plan and the empty device
            #    visibility overrides (no GPU device is opened). The child
            #    inherits fd 1, so the fake server records its trace to a file.
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = main(
                    ["--binary", str(binary), "--model", "/packs/qwen.gguf", "--run"]
                )
            self.assertEqual(code, 0)
            ran = trace.read_text(encoding="utf-8")
            self.assertIn("ARGS:", ran)
            self.assertIn("-ngl 0", ran)
            self.assertIn("-m /packs/qwen.gguf", ran)
            self.assertIn("VK:\n", ran)
            self.assertIn("CUDA:\n", ran)

    def test_cli_run_refuses_missing_model_or_missing_binary(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(main(["--run"]), 2)
        self.assertIn("--model", err.getvalue())

        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(
                [
                    "--binary",
                    "/nonexistent/definitely-not-llama-server",
                    "--model",
                    "/packs/qwen.gguf",
                    "--run",
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("tier=cpu_fallback", out.getvalue())
        self.assertIn("not found", err.getvalue())
        self.assertIn("llama.cpp", err.getvalue())


if __name__ == "__main__":
    unittest.main()

