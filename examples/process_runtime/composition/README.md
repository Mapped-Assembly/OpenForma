# Runtime composition benchmark

`plan.json` declares a loader step, a manual inspection and a finisher step. Both
machines and inspection reserve the same fixture. Dependencies gate each handoff.
`loader.json` and `finisher.json` are pinned ideal virtual machine packages, each
with a generic parameterized positioning action. These are software fixtures;
there is no physical fixture occupancy or material-transfer claim.

Run the generic runtime integration tests from the repository root:

```bash
python -m pip install -e '.[control]' pytest httpx
python -m pytest tests/projects/test_runtime_composition.py -q
```

The test host loads these JSON declarations, explicitly claims/arms each
MachineRuntime and supplies existing machine adapters to CompositeProcessAdapter.
It advances virtual feedback and maintains heartbeats. Manual records are marked
as test-only fixtures, even though they exercise the measured provenance contract.
Actual use requires real attributed operator evidence. Nothing synthesizes a
human completion from a machine action or animation.

Coverage includes feedback-gated handoffs, missing observations, concurrent
reservation acquisition, cross-run contention, automatic machine exclusivity,
watchdog interruption, Hold, cancellation, ambiguous command replies, failed Hold,
explicit reconciliation, route validation and identity reuse rejection.

Run IDs and resource IDs are scoped to a shared host authority. This benchmark
does not provide a scheduler service, distributed coordination, durable crash
recovery, or simultaneous steps within one process. See
[process-runtime documentation](../../../docs/process-runtime.md) for contracts.
