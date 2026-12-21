"""Export deterministic observations of OpenForma's P0 workcell contracts for replay."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

from forma_core.domains.base import fingerprint
from forma_core.processes.execution import (
    ProcessExecutionPlan, ProcessRuntime, ResourceReservations, StepSubmission,
)
from forma_core.processes.execution.workcell import (
    IdealMachineHost, MaterialLedger, VirtualWorkcell, WorkcellAdapter,
)
from tests.projects.test_process_runtime import submission
from tests.projects.test_runtime_composition import case, manual

Record = dict[str, Any]
FIXTURE = Path(__file__).parent / 'fixtures' / 'workcell-v1.json'


def inventory(ledger: MaterialLedger) -> Record:
    """Serialize the ledger's exact rational grams before conversion to display floats."""
    return {
        'capacity_g': {k: str(v) for k, v in ledger.capacity.items()},
        'contents_g': {k: {s: str(m) for s, m in v.items()} for k, v in ledger.contents.items()},
        'totals_g': {s: str(m) for s, m in ledger.totals().items()},
        'applied': sorted(ledger.applied),
        'agitated': sorted(ledger.agitated),
    }


def process(state: Record) -> Record:
    """Project copied process state without wall-clock timestamps or event hashes."""
    return {key: state[key] for key in (
        'status', 'steps', 'ready_steps', 'event_count', 'physical_verification',
    )}


def receipt(response: Record) -> Record:
    """Identify simulated actions by command sequence within the run, excluding session UUIDs."""
    adapter = response['adapter']
    machine = adapter['machine_receipt']
    return {
        'status': response['status'], 'findings': response['findings'],
        'provenance': adapter['provenance'],
        'machine': {key: machine[key] for key in (
            'action_id', 'command_seq', 'package_sha256', 'status', 'reason', 'feedback_source',
        )},
        'feedback_sequence': (machine['evidence'] or {}).get('feedback_sequence'),
    }


def rejected(operation: Callable[[], object]) -> Record:
    """Map only known ValueError messages to fixture codes. Propagate unexpected failures."""
    codes = {
        'Step is not dependency-ready or another step is active.': 'step_not_ready',
        'Shared resources are reserved by another step.': 'resource_busy',
        'Transfer exceeds source inventory.': 'insufficient_stock',
        'Transfer exceeds target capacity.': 'capacity_exceeded',
        'Submission ID already belongs to different content.': 'submission_conflict',
        'Reconciliation requires attributed measured evidence and acknowledgement.': 'invalid_release',
    }
    try:
        operation()
    except ValueError as error:
        if str(error) not in codes:
            raise
        return {'status': 'rejected', 'code': codes[str(error)]}
    raise AssertionError('Unexpected success for a rejected command')


def contention() -> Record:
    """Exercise watchdog failure and cancellation against a shared reservation authority."""
    a, first, pool = case('A')
    b, second, _ = case('B', pool)
    steps: list[Record] = []

    def state() -> Record:
        """Read both runs and the host pool so partial acquisition and release are visible."""
        return {
            'runs': {r.run_id: process(r.snapshot(include_events=False)) for r in (a, b)},
            'owners': pool.snapshot(),
            'dispatches': {'A': first['loader'].dispatches, 'B': second['loader'].dispatches},
            'machines': {'A': first['loader'].runtime.state, 'B': second['loader'].runtime.state},
        }

    def record(run: str, op: str, result: Record, **args: Any) -> None:
        """Capture the result and state immediately after each attempt."""
        steps.append({'command': {'op': op, 'run_id': run, 'step_id': 'load', **args},
                      'receipt': result, 'state': state()})

    opening = {'plan_sha256': a.plan_sha256, 'keys': ['resource:fixture', 'machine:loader'], **state()}
    record('A', 'start', {'status': a.start('load')['steps']['load']})
    record('B', 'start', rejected(lambda: b.start('load')))
    keys = ['resource:spare', 'resource:fixture']
    record('B', 'acquire', rejected(lambda: pool.acquire(keys, ('B', 'load'))), keys=keys)
    dispatch = submission('dispatch')
    record('A', 'submit', receipt(a.submit('load', dispatch)), submission=dispatch.model_dump(mode='json'))
    first['loader'].time += 10
    first['loader'].runtime.tick()
    record('A', 'watchdog_tick', {'status': first['loader'].runtime.state}, elapsed_s=10)
    poll = submission('poll')
    record('A', 'submit', receipt(a.submit('load', poll)), submission=poll.model_dump(mode='json'))
    record('B', 'start', rejected(lambda: b.start('load')))
    bad = manual('unconfirmed')
    bad.acknowledged = False
    record('A', 'reconcile', rejected(lambda: a.reconcile_resources('load', bad)),
           submission=bad.model_dump(mode='json'))
    release = manual('release-A')
    record('A', 'reconcile', {'event': a.reconcile_resources('load', release)['events'][-1]['kind']},
           submission=release.model_dump(mode='json'))
    record('B', 'start', {'status': b.start('load')['steps']['load']})
    record('B', 'submit', receipt(b.submit('load', dispatch)), submission=dispatch.model_dump(mode='json'))
    record('B', 'cancel', {'status': b.cancel()['status']})
    release = manual('release-B')
    for _ in range(2):
        record('B', 'reconcile', {'event': b.reconcile_resources('load', release)['events'][-1]['kind']},
               submission=release.model_dump(mode='json'))
    return {'id': 'shared-fixture', 'opening': opening, 'steps': steps}


def split(spec: VirtualWorkcell) -> Record:
    """Probe checked ledger operations alone using an unseen mixture and repeating thirds."""
    containers = [c.model_copy(deep=True) for c in spec.containers[:2]]
    source, target = containers
    source.container_id = 'supply'
    target.container_id = 'sample'
    source.contents_g = {'mica': 2., 'ochre': 1.}
    target.contents_g = {}
    target.capacity_g = 1.5
    ledger = MaterialLedger(containers)
    opening = inventory(ledger)
    steps = []
    for phase_id, grams in [('overdraw', 4), ('split', 1), ('split', 1), ('overflow', 1)]:
        phase = next(p for p in spec.phases if p.transfer).model_copy(deep=True)
        phase.phase_id = phase_id
        assert phase.transfer is not None
        phase.transfer.stream_id = 'aliquot'
        phase.transfer.source = source.container_id
        phase.transfer.target = target.container_id
        phase.transfer.mass_g = grams
        if phase_id in {'overdraw', 'overflow'}:
            result = rejected(lambda: ledger.apply(phase))
        else:
            ledger.apply(phase)
            result = {'status': 'accepted', 'phase_id': phase_id}
        steps.append({'command': {'op': 'apply', 'phase_id': phase_id,
                                  **phase.transfer.model_dump(mode='json', exclude_none=True)},
                      'receipt': result, 'state': inventory(ledger)})
    return {'id': 'exact-aliquot', 'opening': opening, 'steps': steps}


def workcell(request: Record, *, missing_feedback: bool) -> Record:
    """Record real virtual-host dispatch/poll boundaries and a dropped completion payload."""
    request = deepcopy(request)
    request['plan']['resources'] = ['fixture']
    for binding in request['plan']['bindings']:
        binding['resources'] = ['fixture']
    plan = ProcessExecutionPlan.model_validate(request['plan'])
    spec = VirtualWorkcell.model_validate(request['workcell'])
    spec.validate_plan(plan)
    host = IdealMachineHost(spec.machine)
    adapter = WorkcellAdapter(spec, host)
    run = 'missing-feedback' if missing_feedback else 'complete'
    runtime = ProcessRuntime(plan, run, adapter=adapter, reservations=ResourceReservations())
    steps: list[Record] = []

    def record(command: Record, result: Record) -> None:
        """Keep accepted batches distinct from virtual mass and attempted observations."""
        state = runtime.snapshot(include_events=False)
        projection = {**process(state), 'owners': state['reservations'], 'batches': state['batches'],
                      'inventory': inventory(adapter.ledger)}
        if state['status'] == 'completed':
            trial = runtime.experiment_run('fixture')
            projection['trial_kind'] = trial.kind
            projection['observations'] = [o.model_dump(mode='json') for o in trial.observations]
        steps.append({'command': command, 'receipt': result, 'state': projection})

    initial = runtime.snapshot(include_events=False)
    opening = {'plan_sha256': runtime.plan_sha256, 'request_sha256': fingerprint(request),
               'verification_mode': spec.verification_mode, 'inventory': inventory(adapter.ledger),
               'phases': [p.model_dump(mode='json', exclude_none=True) for p in spec.phases],
               'resources_per_step': plan.resources, 'owners': initial['reservations'], 'batches': initial['batches'],
               **process(initial)}
    for step in plan.process.steps:
        sid = step.step_id
        started = runtime.start(sid)
        record({'op': 'start', 'step_id': sid}, {'status': started['steps'][sid]})
        sample = StepSubmission.model_validate(request['submissions'][sid])
        if sid == 'mix':
            # Track the same solid lot at the receiving operation, without consuming it twice.
            batch = StepSubmission.model_validate(request['submissions']['prepare']).batches[0]
            batch.parent_batch_ids = [batch.batch_id]
            batch.batch_id = 'received-solid'
            batch.evidence_ids = [sample.evidence[0].source_id]
            sample.batches.append(batch)
        sample.submission_id = sid + '-dispatch'
        record({'op': 'submit', 'step_id': sid, 'submission': sample.model_dump(mode='json')},
               receipt(runtime.submit(sid, sample)))
        host.advance(.2)
        sample.submission_id = sid + '-poll'
        command = {'op': 'submit', 'step_id': sid, 'advance_s': .2, 'submission': sample.model_dump(mode='json')}
        if missing_feedback and sid == 'inputs':
            original = host.action_result

            def without_evidence(run_id: str) -> Record:
                """Simulate a transport omitting evidence from an otherwise completed receipt."""
                return {**original(run_id), 'evidence': None}

            with patch.object(host, 'action_result', without_evidence):
                record({**command, 'omit_evidence': True}, receipt(runtime.submit(sid, sample)))
            break
        response = runtime.submit(sid, sample)
        record(command, receipt(response))
        if sid == 'inputs':
            retry = {'op': 'submit', 'step_id': sid, 'submission': sample.model_dump(mode='json')}
            duplicate = runtime.submit(sid, sample)
            assert duplicate == response
            record(retry, receipt(duplicate))
            sample.actor = 'changed fixture'
            record({**retry, 'submission': sample.model_dump(mode='json')},
                   rejected(lambda: runtime.submit(sid, sample)))
    return {'id': run, 'opening': opening, 'steps': steps}


def capture(request: Record) -> Record:
    """Return the v1 corpus pinned to the source baseline of the execution implementation."""
    return {
        'schema_version': 1,
        'source': {'repository': 'Mapped-Assembly/OpenForma',
                   'revision': '426b553e53ee6063b29bf1a3ee193e846a5c8429',
                   'command': 'python -m tests.projects.workcell_trace'},
        'cases': [contention(), split(VirtualWorkcell.model_validate(request['workcell'])),
                  workcell(request, missing_feedback=False), workcell(request, missing_feedback=True)],
    }


if __name__ == '__main__':
    from tests.projects.test_workcell_execution import small_case

    print(json.dumps(capture(small_case()), indent=2, allow_nan=False, sort_keys=True))
