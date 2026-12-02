# Installed control-v2 HTTP host

The optional host exposes OpenForma MachineRuntime to OI and other clients. It
uses the same routes as Control Studio; it does not implement a second runtime.
The `forma_core.control.host` module and `openforma-control` console command ship
in the Python wheel. FastAPI/Uvicorn/WebSockets remain the optional `control` extra.
Importing the core runtime does not require the web dependencies.

## Install and start

After a release containing this change:

```bash
python -m pip install 'openforma[control]'
openforma-control --machine-package /absolute/path/machine.json --host 127.0.0.1 --port 8766
```

The existing 0.4.2 registry artifact predates this host. Until the next release,
install a built wheel containing this change with its `[control]` extra. No npm
package, example directory, source checkout, frontend build, cloud account or
credentials are needed at runtime. The JSON and any hashed artifacts it references
are application input files; paths remain relative to that package document.

`python -m forma_core.control.serve` is equivalent to `openforma-control`.
Repeat `--machine-package` for multiple machines. `--port 0` selects an available
port; the first stdout line reports JSON with `endpoint` and `protocol_version`.
Clients should wait for the capabilities request to succeed before using it.
A wildcard bind address is not an advertised public URL. No fixed port is required.

Package loading reuses the existing validated artifact and adapter paths: ideal
virtual, SO-101 MuJoCo, and declarative MuJoCo joints. Optional native adapters
still require their extra dependencies and declared assets. Other adapters must
be explicitly registered by an application, not dynamically loaded from JSON.
An ideal-kinematics package does not establish collision or physical validity.

```python
from forma_core.control import MachineRegistry
from forma_core.control.host import create_app

registry = MachineRegistry()
# Register your validated package and installed adapter explicitly here.
app = create_app(registry, task_directory='/absolute/path/control-tasks')
```

An empty registry serves discovery without manufacturing example machines.
Task history uses a temporary directory unless `task_directory` (or CLI
`--task-directory`) is specified. Shutdown cleans up temporary journals. Supply a
separate persistent directory for each independent host; histories are not a
multi-host database. The packaged host has no implicit LLM/task worker. Task
availability reports `available: false`, and task submission returns 503 until an
application injects a TaskAgent. Manual control-v2 actions do not need an agent.

The example `examples/control_studio/server.py` remains a compatibility wrapper.
It supplies its example machines, OpenCode worker and static UI to this shared
host. The wheel does not need or bundle that example UI. An optional `web_root`
can mount an application's trusted static files; package viewer artifacts remain
available through the existing model endpoint.

## Authority and lifecycle

The routes retain protocol v2, lease/sequence checks, explicit claim and arm,
ownership/takeover rules, watchdogs, snapshots, action/path receipts and rejection
reasons. Host shutdown closes task work, releases ownership and closes adapters.
No implicit rearm, motion retry or canned task policy is added.

A successful `/command` response acknowledges acceptance; it does not establish
physical completion. Read `/actions/{run_id}` for the runtime's completion receipt
and evidence. Whole-machine `hold` interrupts the active action/coordinated motion;
it is not a run-scoped cancel or an emergency-stop guarantee. Local HTTP timeout
or client abort cannot prove that a command was not received. Preserve and surface
that ambiguity, then inspect state before explicitly deciding recovery.

OI's `open-industries/openforma` adapter can use the printed endpoint. Continue
heartbeats at the discovered interval; the runtime's watchdog remains authoritative.
Disconnected clients do not gain an implicit reconnect/rearm policy.

## Spatial contract

`/capabilities` adds `spatial`, format `forma.control-spatial`, version 1:

| Field | Meaning |
| --- | --- |
| `linear_unit` | `mm` for declared linear axes and joint origins |
| `angular_unit` | `degree` for declared angular axes |
| `joint_frames` | `declared_joint_binding`; preserve joint axes, origins, signs and parent IDs |
| `world_frame`, `world_up_axis`, `world_handedness` | `null`: the generic protocol does not establish them |
| `body_poses` | `unsupported`: no universal observed world-body pose snapshot |
| `feedback_sources` | `simulated` for virtual machines, `measured` for physical machines; individual readings may still be null |
| `commanded_is_observed` | `false` |

This describes protocol capabilities, not readiness or physical evidence. Telemetry
retains `commanded`, `target`, `simulated` and `measured` separately. Consumers must
supply and validate their scene bindings and source frame convention, convert mm
to metres/degrees to radians explicitly, and preserve missing feedback. No world
poses, grasp, support, or material transfer are inferred from joint motion.

## Access policy

The default bind address is loopback. There is **no built-in user authentication**;
control sessions arbitrate machine ownership, not network authorization. Trusted
local clients can claim control. Changing `--host` makes the service reachable on
that interface, so remote deployments must supply their own authenticated TLS
proxy/network access policy. Do not expose an unauthenticated control endpoint to
an untrusted network.

HTTP and WebSocket browser origins must exactly match the host origin. The host
does not enable wildcard CORS or cross-origin credentials. Serve a browser client
behind the same-origin proxy (forwarding HTTP and WebSocket routes), or mount
trusted static files with `web_root`. Proxy headers and allowed clients must be
configured at the deployment boundary. The origin guard is not authentication.
The public observer stream omits session credentials; only the owner receives leases.

## Validation

`tests/control/test_host.py` tests explicit package loading, empty-registry startup,
unknown spatial fields, optional task-agent failure, origin rejection, invalid
protocols/packages, journal lifetime and shutdown release. Existing control,
package, task and service suites exercise the extracted routes through the example
wrapper, preserving compatibility.

The `Installed control host and OI adapter` workflow builds a wheel, installs its
`[control]` extra normally into a separate virtual environment, and checks the
import resolves inside that environment. It builds and installs the pinned OI npm
artifact in an independent temporary consumer. That consumer starts the installed
CLI with two declarative virtual machines and verifies negotiation, explicit
claim/arm, declared action completion, simulated feedback, joint mapping,
unsupported bindings/protocol rejection, hold interruption, watchdog link loss
and release. Both fixtures use ideal kinematics, not hardware or collision physics.

## Ordered observations

The additive `state_sync` capability advertises `forma.control-state` version 1,
`full_snapshot: true`, and an opaque host `epoch`. HTTP `/state` and WebSocket
`/stream` now include `sync` with the same format/version/epoch and a strictly
increasing safe-integer `revision` per machine, shared by both transports.
Revisions order **observations**, not physics mutations or commands. Gaps are
normal when several observers read the same machine. Every message is a full
snapshot; clients do not apply missing deltas. A newly constructed host receives
a new epoch even when machine IDs and configuration are unchanged.

Recent `events` are still bounded to 20 entries and keep their existing IDs.
Clients must report gaps instead of claiming complete event history. Snapshot
ordering does not supply durable event replay, wall-clock synchronization,
automatic ownership recovery or permission to resume execution.
