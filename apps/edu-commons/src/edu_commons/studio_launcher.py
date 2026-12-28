"""Whitelisted interactive studio launchers (pure stdlib).

A studio is launched by *name*, never by command line: ``pelican_hd2d`` maps to
one known ``.blend`` plus one known attach script, and the launcher injects
``EDU_SERVER_URL`` / ``PYTHONPATH`` so UPBGE's bundled Python can import
``edu_sdk``. Nothing here uses ``shell=True``, and a missing ``UPBGE_BIN``
fails with a sentence rather than a traceback.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from core.harness.charter import CharterViolation, require

UPBGE_ENV = "UPBGE_BIN"
DEFAULT_UPBGE = Path.home() / "opt" / "upbge" / "blender"
DEFAULT_SERVER_URL = "http://127.0.0.1:8000"

#: The only launch targets this module will ever start.
TARGETS: dict[str, dict[str, str]] = {
    "pelican_hd2d": {
        "blend": "pelican_hd2d.blend",
        "attach": "attach_pelican_component.py",
        "hint": "UPBGE 0.50 HD-2D pelican demo",
    }
}


def app_root() -> Path:
    """``apps/edu-commons`` (this file lives in ``src/edu_commons``)."""
    return Path(__file__).resolve().parents[2]


def repo_root() -> Path:
    return app_root().parents[1]


def upbge_binary(environ: Mapping[str, str] | None = None) -> Path:
    """Resolve ``UPBGE_BIN`` (or ``~/opt/upbge/blender``), or explain why not."""
    environ = os.environ if environ is None else environ
    configured = environ.get(UPBGE_ENV)
    candidate = Path(configured).expanduser() if configured else DEFAULT_UPBGE
    require(
        candidate.is_file() and os.access(str(candidate), os.X_OK),
        "%s is not an executable file: %s — install UPBGE 0.50+ and set %s"
        % (UPBGE_ENV, candidate, UPBGE_ENV),
    )
    return candidate


@dataclass(frozen=True)
class LaunchPlan:
    """Exactly what would be executed, and with which environment."""

    target: str
    argv: tuple[str, ...]
    env: tuple[tuple[str, str], ...]

    def environment(self) -> dict[str, str]:
        return dict(self.env)

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "argv": list(self.argv),
            "env": {key: value for key, value in self.env},
            "target": self.target,
        }


def plan_launch(
    target: str,
    *,
    environ: Mapping[str, str] | None = None,
    server_url: str | None = None,
    blend_path: Path | str | None = None,
) -> LaunchPlan:
    """Build the argv + env for a whitelisted target (no process is started)."""
    environ = os.environ if environ is None else environ
    require(
        target in TARGETS,
        "unknown studio target %r (known: %s)" % (target, sorted(TARGETS)),
    )
    binary = upbge_binary(environ)
    studio_dir = app_root() / "upbge_studio"
    spec = TARGETS[target]
    blend = Path(blend_path) if blend_path is not None else studio_dir / "assets" / spec["blend"]
    require(
        blend.is_file(),
        "scene not built yet: %s — run upbge_studio/run_pelican_demo.sh --build-only" % blend,
    )
    attach = studio_dir / spec["attach"]
    argv = [str(binary), str(blend)]
    if attach.is_file():
        argv += ["--python", str(attach)]
    parts = [str(app_root() / "src"), str(repo_root())]
    if environ.get("PYTHONPATH"):
        parts.append(str(environ["PYTHONPATH"]))
    env = {
        "EDU_COMMONS_SRC": str(app_root() / "src"),
        "EDU_SERVER_URL": str(
            server_url or environ.get("EDU_SERVER_URL") or DEFAULT_SERVER_URL
        ),
        "PYTHONPATH": os.pathsep.join(parts),
    }
    return LaunchPlan(target=target, argv=tuple(argv), env=tuple(sorted(env.items())))


def launch(
    target: str,
    *,
    environ: Mapping[str, str] | None = None,
    server_url: str | None = None,
    blend_path: Path | str | None = None,
    dry_run: bool = False,
) -> LaunchPlan:
    """Start UPBGE on the whitelisted target (``shell=False``, always)."""
    plan = plan_launch(
        target, environ=environ, server_url=server_url, blend_path=blend_path
    )
    if dry_run:
        return plan
    merged = dict(os.environ)
    merged.update(plan.environment())
    completed = subprocess.run(list(plan.argv), env=merged, check=False, shell=False)
    require(
        completed.returncode == 0,
        "UPBGE exited with code %d" % completed.returncode,
    )
    return plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Launch a whitelisted edu studio.")
    parser.add_argument("target", choices=sorted(TARGETS))
    parser.add_argument("--server-url", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        plan = launch(args.target, server_url=args.server_url, dry_run=args.dry_run)
    except CharterViolation as exc:
        print("studio_launcher: %s" % exc, file=sys.stderr)
        return 2
    if args.dry_run:
        print("target: %s" % plan.target)
        print("argv: %s" % " ".join(plan.argv))
        for key, value in sorted(plan.environment().items()):
            print("%s=%s" % (key, value))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "DEFAULT_SERVER_URL",
    "DEFAULT_UPBGE",
    "LaunchPlan",
    "TARGETS",
    "UPBGE_ENV",
    "app_root",
    "launch",
    "main",
    "plan_launch",
    "repo_root",
    "upbge_binary",
]