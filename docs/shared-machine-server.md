# Shared machine server (phase #85)

Consumes a validated forma.physics-world manifest from #84. Install control and robot-sim extras, then:

```bash
python -m forma_core.control.machine_server world.json --output ./run --port 8767
```

Use --worker PATH to an existing installed OpenCode task_worker.mjs to enable agent tasks. No worker is needed for direct ControlClient use. Worker packaging/bootstrap is #90.

Each machine instance is independently addressable at /api/control/v2/machines/{instance_id}; package IDs and hashes remain unchanged. The existing ControlClient uses the instance ID. Supported endpoints: capabilities, state, claim, lease, release, command, actions/{run_id}, paths/{run_id}, tasks, tasks/latest, tasks/stop, tasks/{task_id}. /api/world reports actual world entity poses, world tick/time/hash and machine state. Task stop is a trusted local operator operation. Do not expose this local simulation service to untrusted clients; there is no remote authentication. Takeover and per-machine reset are disabled.

One event loop owns all world writes and physics time. Each runtime stages local targets; the world scheduler integrates the single model/data pair once per native timestep (bounded catch-up), even if machines are disabled. Reads do not step. Disabling an instance zeros only its actuator gains, biases and controls; gains/biases are restored when armed. This deliberately does not promise a frozen pose: a disabled robot can move under gravity/contact. Native faults latch and stop the whole world. This is soft real time, not a hard real-time scheduler.

Advisory entity reservations are machine/session scoped via POST resources/{entity_id}/reserve or /release with session_id. Conflicting claims are rejected, and ownership loss invalidates them. These are coordination metadata, not physics constraints; they do not prevent contact or enforce arbitrary trajectories. No autonomous routing is implied.

## Handoff and limitations

- #86 must validate manipulation and refine physical evidence (pairwise contacts, support, grasp/release, disabled-actuator semantics). The existing contact adapter is reused for compiled configuration and native checks, not its standalone stepping loop.
- #87 must expose shared-world entity queries, reservation and planning tools to the agent. Existing standalone native path validation deliberately rejects scoped adapters (no unsafe planning fallback); path receipt endpoint exists for future compatibility, not a claim of working shared-world path dispatch.
- #88 must independently verify goals; current task runner uses action receipts and agent completion, not host goal predicates. Multiple observations in one physical tick are not independent physics samples.
- No new task recipes or fabricated custody. Native contact verification, dynamic collision-aware planning, real-model benchmark, packaged worker and production security are not delivered by this phase.
- Tests: tests/control/test_shared_world.py covers instance identity, protocol isolation, single stepping, idle physics, stop isolation and advisory reservations.
