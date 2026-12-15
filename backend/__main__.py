"""Command line entry point for the URP cyber-harness.

Examples
--------
``python -m backend``
    Print a human-readable telemetry trace for the default parameters.
``python -m backend --json``
    Emit the complete JSON payload.
``python -m backend --serve``
    Start the dashboard + API server on http://127.0.0.1:8765.
"""

from __future__ import annotations

import argparse
import json

from .legacy.harness import harness_backend
from .legacy.pipeline import URPPipeline
from .server import run as run_server


def _bar(value: float, width: int = 24) -> str:
    filled = int(round(max(0.0, min(1.0, value)) * width))
    return "█" * filled + "·" * (width - filled)


def _print_human(payload: dict) -> None:
    projection = payload["projection"]
    barrier = payload["barrier"]["point"]
    phase = payload["phase"]
    ethology = payload["ethology"]
    hso = payload["hso"]

    print("=" * 72)
    print("URP CYBER-HARNESS // AL-MĪZĀN / DÀO OCTAVE")
    print("=" * 72)
    print(
        f"harness backend : {payload['backend']}   d_model: {payload['d_model']}"
        f"   session: {payload['session']}"
    )
    print(
        f"inputs          : u1={payload['inputs']['u1']:.3f}"
        f"  u2={payload['inputs']['u2']:.3f}"
        f"  u3={payload['inputs']['u3']:.3f}"
    )
    print(f"dominant basin  : {projection['dominant_basin']}")
    print(f"coherence       : {projection['coherence']:.4f}")
    print(f"resonance       : {projection['resonance_hz']:.1f} Hz")
    print("\nBASIN FIELD")
    for name, value in zip(projection["basin_names"], projection["basin_probabilities"]):
        print(f"  {name:<7} {value:6.3f}  {_bar(value)}")
    print("\nPHASE SPACE")
    print(
        f"  A priority {phase['person_a_priority']:.3f}"
        f"   B priority {phase['person_b_priority']:.3f}"
        f"   coupling {phase['coupling']:.3f}"
    )
    print(
        f"  h(x) = {barrier['h_value']:+.4f}   margin {barrier['margin']:+.4f}"
        f"   SMT {barrier['smt_status']}   safe={barrier['safe']}"
    )
    print("\nCONSENSUS GEOMETRY")
    consensus = payload["consensus"]
    print(
        f"  A {consensus['proposals']['A']} h={consensus['proposals']['h_A']:+.3f}"
        f"   B {consensus['proposals']['B']} h={consensus['proposals']['h_B']:+.3f}"
    )
    print(
        f"  linear min h {consensus['linear']['min_h']:+.3f}"
        f"   nonlinear min h {consensus['nonlinear']['min_h']:+.3f}"
        f"   converged={consensus['converged']}"
        f" ({consensus['iterations']} steps)"
    )
    print(
        f"  consensus {consensus['consensus']} h={consensus['consensus_h']:+.3f}"
        f"   target safe={consensus['target_safe']}"
    )
    print(
        f"  render: {payload['render']['level']} ·"
        f" {payload['render']['audio']['interval']} ·"
        f" spikiness {payload['render']['geometry']['spikiness']:.2f}"
    )

    print("\nETHOLOGY (Kindchenschema / Solfeggio)")
    print(
        f"  kappa {ethology['kappa']:.3f} ({ethology['neoteny_class']})"
        f"   carrier {ethology['nearest_carrier_hz']} Hz"
        f"   caretaking {ethology['caretaking_index']:.3f}"
    )
    print(
        f"  rapport {ethology['rapport_index']:.3f}"
        f"   valence {ethology['valence']:+.3f}"
        f"   arousal {ethology['arousal']:.3f}"
    )
    print("\nPERSONAL HOLOGRAPHIC FILTER")
    for level, result in payload["filter"].items():
        print(
            f"  {level:<10} fidelity {result['fidelity']:.3f}"
            f"   retention {result['detail_retention']:.3f}"
            f"   dim {result['tensor_shape'][-1]}"
            f"   kappa {result['kappa']:.2f}"
        )
    print("\nFRACTAL DEPENDENCY GRAPH")
    graph = payload["graph"]
    print(
        f"  nodes {graph['nodes']}  edges {graph['edges']}"
        f"  depth {graph['depth']}  fractal_dim {graph['fractal_dimension']:.3f}"
        f"  acyclic {graph['is_acyclic']}"
    )
    print("\nHOLOGRAPHIC STATE OBJECT")
    print(f"  id       {hso['hso_id']}")
    print(f"  checksum {hso['checksum']}")
    print(f"  valid    {hso['valid']}   roots {hso['roots']}")
    print("=" * 72)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m backend",
        description="Universal Resonance Protocol cyber-harness",
    )
    parser.add_argument("--u1", type=float, default=0.62, help="Person A priority")
    parser.add_argument("--u2", type=float, default=0.55, help="Person B priority")
    parser.add_argument("--u3", type=float, default=0.48, help="coupling / trust")
    parser.add_argument("--d-model", type=int, default=128, help="residual dimension")
    parser.add_argument("--session", default="urp-local", help="session identifier")
    parser.add_argument(
        "--lens",
        choices=("toddler", "archetype", "expert"),
        default="archetype",
        help="holographic filter / render level",
    )
    parser.add_argument("--json", action="store_true", help="emit the full JSON payload")
    parser.add_argument(
        "--token", action="store_true", help="include the base64url HSO token"
    )
    parser.add_argument(
        "--serve", action="store_true", help="start the dashboard/API server"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.serve:
        run_server(host=args.host, port=args.port, d_model=args.d_model)
        return 0
    pipeline = URPPipeline(d_model=args.d_model, session=args.session)
    payload = pipeline.evaluate(
        args.u1, args.u2, args.u3, include_token=args.token, level=args.lens
    )
    payload["harness_backend"] = harness_backend()
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        _print_human(payload)
        if args.token:
            print(f"\nHSO TOKEN\n{payload['hso_token']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
