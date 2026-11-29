"""Compare an existing native recording and an independent kinematic workcell.

This harness reads existing evidence; it does not replace task-specific controller
logic or create synthetic force measurements for the old recording.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from forma_core.mechanics.verification import CausalityPolicy, evaluate
from forma_core.mechanics.verification.mujoco import audit_recording
from forma_core.processes.execution.tools import process_runtime_tool

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = Path(__file__).resolve().parent


def load(path: Path) -> dict[str, Any]:
    """Read one explicit JSON input."""
    return json.loads(path.read_text())


def main() -> None:
    """Write repeatable verdicts and evidence hashes for both unchanged scenes."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--car-directory', type=Path, required=True)
    parser.add_argument('--baseline-workcell-result', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    car = args.car_directory
    existing_car = load(car/'verification.json')
    car_evidence = audit_recording(car/'task.xml', car/'rollout.npz')
    car_policy = CausalityPolicy.model_validate(load(EXAMPLES/'toy-car-assumptions.json'))
    car_report = evaluate(car_policy, car_evidence)
    car_no_declarations = evaluate(CausalityPolicy(), car_evidence)

    baseline = load(args.baseline_workcell_result)
    request_path = ROOT/'examples/process_runtime/rigid-block-transfer/request.json'
    request = load(request_path)
    request['workcell']['physical_policy'] = load(EXAMPLES/'block-transfer-assumptions.json')
    branch = process_runtime_tool(request)
    # Compare sampled behavior and effects, excluding receipt hashes intentionally
    # changed by adding an explicit policy to the workcell declaration.
    motion_equal = len(baseline['frames']) == len(branch['frames']) and all(
        a['positions'] == b['positions'] and a['materials'] == b['materials'] and a['interactions'] == b['interactions']
        for a, b in zip(baseline['frames'], branch['frames']))
    if not motion_equal:
        raise RuntimeError('Audit policy changed the workcell choreography or inventory.')
    comparison = {
        'base_commit': 'e18adfcafbe63bcb4385027e45849a147e8a9c55',
        'scope': 'Existing verdicts versus new audit policy; unchanged scenes and car recording. The car baseline is its standalone verifier, not an OpenForma main feature.',
        'toy_car': {
            'baseline': {'source': 'existing standalone toy-car verification.json', 'passed': existing_car['passed'],
                         'scope': existing_car['scope'], 'report_sha256': hashlib.sha256((car/'verification.json').read_bytes()).hexdigest()},
            'new_policy': car_report.model_dump(mode='json'),
            'without_assumption_declarations': {'classification': car_no_declarations.classification, 'counts': car_no_declarations.counts},
            'native_source_counts': dict(Counter(s.kind for s in car_evidence.sources)),
            'assumed_source_counts': dict(Counter(s.kind for s in car_evidence.sources if s.source_id in car_policy.assumptions)),
            'evidence': car_evidence.model_dump(mode='json')},
        'rigid_block_transfer': {
            'baseline': {'source': 'OpenForma main process_runtime_tool', 'task_status': baseline['runtime']['status'],
                         'physical_verification': baseline['physical_verification'], 'interaction_verification': baseline['interaction_verification'],
                         'result_sha256': hashlib.sha256(args.baseline_workcell_result.read_bytes()).hexdigest()},
            'branch_task_status': branch['runtime']['status'],
            'choreography_and_inventory_identical': motion_equal,
            'new_policy': branch['physical_verification_report'],
            'evidence': branch['physical_verification_evidence'],
            'request_sha256': hashlib.sha256(request_path.read_bytes()).hexdigest()},
        'limits': ['No toy-car resimulation or controller change.',
                   'Neither scene has a complete physical mechanism or energy proof.',
                   'V1 detects source omissions, explicit idealizations, monitored state mutations and native-effort contradictions.',
                   'Momentum/energy balance and physical mechanism/capacity verification remain unresolved; no universal physics certification is claimed.']}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(comparison, indent=2)+'\n')
    print(json.dumps({'car': car_report.counts, 'car_sources': comparison['toy_car']['native_source_counts'],
                      'block': branch['physical_verification_report']['counts'], 'block_motion_unchanged': motion_equal}, indent=2))


if __name__ == '__main__':
    main()
