"""Two machine runtimes and an attributed manual handoff share a declared fixture.

All records are software fixtures, including measured-form manual acknowledgements.
No physical work or human activity is claimed by this benchmark.
"""
from __future__ import annotations

import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from forma_core.control import MachineRuntime
from forma_core.processes.execution import (
    CompositeProcessAdapter, MachineProcessAdapter, ProcessExecutionPlan,
    ProcessRuntime, ResourceReservations, StepSubmission,
)
from tests.projects.test_process_runtime import LocalMachineClient, submission


class NamedClient(LocalMachineClient):
    """Use independent real MachineRuntime instances with ideal simulated feedback."""

    def __init__(self, machine_id: str) -> None:
        """Pin a separately named machine package and explicitly acquire a host session."""
        from forma_core.control.package import MachinePackage
        path = Path(__file__).parents[2] / f'examples/process_runtime/composition/{machine_id}.json'
        self.package = MachinePackage.model_validate_json(path.read_text())
        self.time = 0.
        self.seq = 0
        self.dispatches = 0
        self.runtime = MachineRuntime(self.package.definition, package=self.package, clock=lambda: self.time)
        self.session = self.runtime.claim('composition benchmark')['session_id']
        self.command('arm')


def case(run_id: str = 'cell', pool: ResourceReservations | None = None
         ) -> tuple[ProcessRuntime, dict[str, NamedClient], ResourceReservations]:
    """Load a JSON-only topology and inject explicit clients into the generic runtime."""
    clients = {name: NamedClient(name) for name in ('loader', 'finisher')}
    path = Path(__file__).parents[2] / 'examples/process_runtime/composition/plan.json'
    plan = ProcessExecutionPlan.model_validate_json(path.read_text())
    for binding in plan.bindings:
        if binding.machine:
            assert binding.machine.package_sha256 == clients[binding.machine.machine_id].package.sha256
    pool = pool or ResourceReservations()
    adapter = CompositeProcessAdapter({name: MachineProcessAdapter(client, name) for name, client in clients.items()})
    return ProcessRuntime(plan, run_id, adapter=adapter, reservations=pool), clients, pool


def manual(sid: str) -> StepSubmission:
    """Construct an explicitly test-only attributed acknowledgement in measured record form."""
    record = submission(sid, measured=True)
    record.readings = {}
    record.reading_evidence = {}
    return record


def test_two_machines_manual_handoff() -> None:
    """Only authoritative feedback and attributed manual records unlock the next step."""
    rt, clients, pool = case()
    assert rt.ready_steps() == ['load']
    rt.start('load')
    assert set(pool.snapshot()) == {'resource:fixture', 'machine:loader'}
    assert rt.submit('load', submission('start'))['status'] == 'unknown'
    with pytest.raises(ValueError):
        rt.start('inspect')
    assert clients['finisher'].dispatches == 0
    clients['loader'].advance()
    assert rt.submit('load', submission('loaded'))['status'] == 'completed'
    assert pool.snapshot() == {}
    rt.start('inspect')
    with pytest.raises(ValueError, match='measured'):
        rt.submit('inspect', submission('invented-human'))
    assert rt.submit('inspect', manual('operator'))['status'] == 'completed'
    rt.start('finish')
    assert rt.submit('finish', submission('finish-start'))['status'] == 'unknown'
    clients['finisher'].advance()
    assert rt.submit('finish', submission('finished'))['status'] == 'completed'
    assert rt.snapshot()['status'] == 'completed'
    assert rt.snapshot()['physical_verification'] == 'not_evaluated'
    assert pool.snapshot() == {}
    assert [c.dispatches for c in clients.values()] == [1, 1]


def test_cross_run_contention_and_no_partial_acquisition() -> None:
    """A second run cannot take a shared fixture or issue a machine command while blocked."""
    first, _, pool = case('one')
    second, clients, _ = case('two', pool)
    first.start('load')
    before = pool.snapshot()
    assert second.ready_steps() == []
    with pytest.raises(ValueError):
        second.start('load')
    assert pool.snapshot() == before
    assert clients['loader'].dispatches == 0
    pool.register('other')
    with pytest.raises(ValueError, match='reserved'):
        pool.acquire(['resource:new', 'resource:fixture'], ('other', 'step'))
    assert 'resource:new' not in pool.snapshot()


@pytest.mark.parametrize('failure', ['hold', 'watchdog', 'cancel', 'lost-reply'])
def test_interruption_quarantines_resources(failure: str) -> None:
    """Failed/cancelled/ambiguous work cannot hand off a resource or silently retry motion."""
    rt, clients, pool = case('one')
    waiting, _, _ = case('two', pool)
    client = clients['loader']
    rt.start('load')
    original = client.command
    if failure == 'lost-reply':
        def lost(op: str, **parameters: object) -> dict:
            """Lose the response after MachineRuntime accepted the command."""
            original(op, **parameters)
            raise ConnectionError('accepted but response lost')
        client.command = lost
    assert rt.submit('load', submission('dispatch'))['status'] == 'unknown'
    client.command = original
    if failure == 'hold':
        client.command('hold')
    elif failure == 'watchdog':
        client.time += 10
        client.runtime.tick()
    elif failure == 'cancel':
        rt.cancel()
        assert client.runtime.state == 'HOLD'
    if failure != 'cancel':
        result = rt.submit('load', submission('poll'))
        assert result['status'] == ('unknown' if failure == 'lost-reply' else 'failed')
    assert rt.ready_steps() == waiting.ready_steps() == []
    assert pool.snapshot()['resource:fixture']['run_id'] == 'one'
    assert client.dispatches == 1
    assert clients['finisher'].dispatches == 0
    if failure == 'lost-reply':
        with pytest.raises(ValueError, match='terminal'):
            rt.reconcile_resources('load', manual('unsafe-release'))
        rt.cancel()
    bad = manual('bad-release'); bad.acknowledged = False
    with pytest.raises(ValueError):
        rt.reconcile_resources('load', bad)
    rt.reconcile_resources('load', manual('host-verified-stopped'))
    assert waiting.ready_steps() == ['load']
    assert rt.ready_steps() == []
    assert rt.snapshot()['events'][-1]['kind'] == 'resources_released'


def test_cancel_transport_failure_retains_state_and_reservations() -> None:
    """A lost Hold response cannot claim cancellation or free the physical fixture."""
    rt, clients, pool = case()
    rt.start('load'); rt.submit('load', submission())
    def unavailable(op: str, **parameters: object) -> dict:
        """Model transport loss before Hold can be confirmed."""
        raise ConnectionError('offline')
    clients['loader'].command = unavailable
    with pytest.raises(ConnectionError):
        rt.cancel()
    assert rt.snapshot()['active_step'] == 'load'
    assert pool.snapshot()


def test_atomic_acquire_race() -> None:
    """Competing host threads cannot both acquire the same set of resources."""
    pool = ResourceReservations()
    pool.register('a'); pool.register('b')
    barrier = Barrier(2)
    def attempt(run: str) -> bool:
        """Race all-or-nothing acquisition after a shared barrier."""
        barrier.wait()
        try:
            pool.acquire(['resource:fixture', 'machine:loader'], (run, 'step'))
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(attempt, ['a', 'b'])) == [False, True]
    assert len({entry['run_id'] for entry in pool.snapshot().values()}) == 1


def test_unresolved_resources_and_missing_host_routes_fail_closed() -> None:
    """Composition declarations must resolve before execution, with no implicit manual fallback."""
    rt, clients, _ = case()
    data = rt._plan.model_dump(mode='json')
    data['resources'] = []
    with pytest.raises(ValueError, match='Unresolved'):
        ProcessExecutionPlan.model_validate(data)
    with pytest.raises(ValueError, match='authority'):
        ProcessRuntime(rt._plan, 'no-pool')
    with pytest.raises(ValueError, match='Missing'):
        ProcessRuntime(rt._plan, 'no-route', adapter=CompositeProcessAdapter({}), reservations=ResourceReservations())
    with pytest.raises(ValueError, match='shared'):
        ProcessRuntime(rt._plan, 'reuse', adapter=rt.adapter, reservations=ResourceReservations())
    with pytest.raises(ValueError, match='registered'):
        adapter = CompositeProcessAdapter({name: MachineProcessAdapter(client, name) for name, client in clients.items()})
        ProcessRuntime(rt._plan, 'cell', adapter=adapter, reservations=rt.reservations)
    assert adapter.owner_run is None
    assert all(a.owner_run is None for a in adapter.machines.values())
    assert all(c.dispatches == 0 for c in clients.values())


def test_failed_run_stops_independent_branches() -> None:
    """Failure propagates to the run even when another branch has no dependency edge."""
    rt, clients, _ = case()
    data = rt._plan.model_dump(mode='json')
    data['process']['steps'][2]['depends_on'] = []
    adapter = CompositeProcessAdapter({name: MachineProcessAdapter(c, name) for name, c in clients.items()})
    rt = ProcessRuntime(ProcessExecutionPlan.model_validate(data), 'branched', adapter=adapter,
                        reservations=ResourceReservations())
    assert set(rt.ready_steps()) == {'load', 'finish'}
    rt.start('load'); rt.submit('load', submission('start'))
    clients['loader'].command('hold')
    assert rt.submit('load', submission('interrupted'))['status'] == 'failed'
    assert rt.snapshot()['status'] == 'failed'
    assert rt.ready_steps() == []


def test_completion_obligations_hold_fixture_after_machine_finishes() -> None:
    """An action receipt alone cannot bypass declared process observation gates."""
    rt, clients, _ = case()
    data = rt._plan.model_dump(mode='json')
    data['bindings'][0]['readings'] = [{'name': 'temperature', 'dimension': 'temperature',
        'unit': 'degC', 'minimum': 19, 'maximum': 21}]
    adapter = CompositeProcessAdapter({name: MachineProcessAdapter(c, name) for name, c in clients.items()})
    rt = ProcessRuntime(ProcessExecutionPlan.model_validate(data), 'gated', adapter=adapter,
                        reservations=ResourceReservations())
    rt.start('load'); rt.submit('load', submission('start'))
    clients['loader'].advance()
    missing = submission('missing'); missing.readings = {}; missing.reading_evidence = {}
    assert rt.submit('load', missing)['status'] == 'unknown'
    assert rt.snapshot()['reservations']
    assert rt.ready_steps() == []
    assert rt.submit('load', submission('observed'))['status'] == 'completed'
    assert clients['loader'].dispatches == 1


def test_manual_cancel_does_not_command_previous_machine_and_release_is_idempotent() -> None:
    """Manual cancellation remains manual; repeated reconciliation never adds duplicate events."""
    rt, clients, pool = case()
    rt.start('load'); rt.submit('load', submission('start')); clients['loader'].advance()
    rt.submit('load', submission('end')); rt.start('inspect')
    seq = clients['loader'].seq
    rt.cancel()
    assert clients['loader'].seq == seq
    assert pool.snapshot() == {'resource:fixture': {'run_id': 'cell', 'step_id': 'inspect'}}
    record = manual('reconcile')
    rt.reconcile_resources('inspect', record)
    count = rt.snapshot()['event_count']
    rt.reconcile_resources('inspect', record)
    assert rt.snapshot()['event_count'] == count
    record.actor = 'changed'
    with pytest.raises(ValueError, match='different'):
        rt.reconcile_resources('inspect', record)


def test_machine_reservation_does_not_depend_on_named_fixture() -> None:
    """A shared device stays exclusive even when two steps name different fixtures."""
    rt, _, pool = case('first')
    other, _, _ = case('second', pool)
    # Rebuild the second immutable plan with an unrelated fixture.
    data = other._plan.model_dump(mode='json')
    data['resources'] = ['unrelated']
    for binding in data['bindings']:
        binding['resources'] = ['unrelated']
    clients = {name: NamedClient(name) for name in ('loader', 'finisher')}
    adapter = CompositeProcessAdapter({name: MachineProcessAdapter(c, name) for name, c in clients.items()})
    other = ProcessRuntime(ProcessExecutionPlan.model_validate(data), 'third', adapter=adapter, reservations=pool)
    rt.start('load')
    assert other.ready_steps() == []
    assert 'resource:unrelated' not in pool.snapshot()
