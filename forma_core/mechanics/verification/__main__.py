"""Audit an existing native recording using one reusable JSON policy."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from .models import CausalityPolicy
from .mujoco import audit_recording
from .policy import evaluate


def main() -> None:
    """Write an evidence-bound report or expose the declarative policy schema."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", action="store_true")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--recording", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.schema:
        print(json.dumps(CausalityPolicy.model_json_schema(), indent=2))
        return
    if not args.model or not args.recording or not args.output:
        parser.error("--model, --recording and --output are required")
    policy = CausalityPolicy.model_validate_json(args.policy.read_text()) if args.policy else CausalityPolicy()
    evidence = audit_recording(args.model, args.recording)
    report = evaluate(policy, evidence)
    args.output.write_text(json.dumps({"evidence": evidence.model_dump(mode="json"), "report": report.model_dump(mode="json")}, indent=2)+"\n")
    print(json.dumps({"classification": report.classification, "physically_verified": report.physically_verified, "counts": report.counts}))


if __name__ == "__main__":
    main()
