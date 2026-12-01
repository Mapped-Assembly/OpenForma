# Machine capability discovery

`machine capabilities PACKAGE.json` exposes existing actions and derives position
action templates from explicit axis → actuator → joint/component relationships.
It is the first bounded capability-discovery slice of roadmap #72.

```bash
python -m forma_core machine capabilities path/to/package.json --human
python -m forma_core machine capabilities path/to/package.json \
  --require-action position --require-handler move --require-observation support
```

JSON is the default; `--output` writes a report. Exit 0 means the requested contract
catalog is complete; exit 2 means invalid inputs or unmet requirements. Neither
means the machine is ready, a path is feasible, or a task has completed.

## Canonical workflow

1. Inspect declared actions, handler support, observation specifications and exact
   component/joint identities. Unsupported requested operations are blockers.
2. If needed, review a derived `MachineAction` template, supply suitable rates and
   completion criteria, and explicitly add it to a new validated MachinePackage.
   Generated rates use declared maximum rates and completion uses existing defaults;
   these are authoring starting points, not verified trajectory settings.
3. Run execution readiness and applicable mechatronic checks for that revision.
4. Execute registered actions through the existing authorized MachineRuntime and
   verify fresh completion feedback and task-specific outcomes.

Derived entries have `origin=derived`, `registered=false` and an `author_action`
prerequisite. Discovery never registers them. A candidate ID does not satisfy
`--require-action`, and attempting to dispatch it fails until explicitly adopted.
Adoption changes the package hash, requiring downstream process bindings to update.

## Interfaces and evidence

Python APIs in `forma_core.control.capabilities`:

- `discover_capabilities(definition, contract, ...)` supports machines before any
  actions exist. Optional `actions` and `mechanical` preserve authored contracts.
- `discover_declared_package(package, ...)` inspects an in-memory package.
- `discover_package(path, ...)` uses the existing artifact-pinned package loader.
- Each accepts `required_actions`, `required_handlers`, `required_observations`.
  The first two accept an optional host-supplied `installed_adapter`.

The existing Control Studio `/api/control/v2/machines/{machine_id}/capabilities`
response adds `discovery`; existing `machine_package`, definition and command
schema fields remain compatible. Adapters without a `describe` method return
`discovery=null`. The existing ControlClient exposes the response without a new
protocol or endpoint.

`adapter_verified` checks the installed adapter's exact contract and required IK
method, using the same validator as action dispatch. It does not test hardware.
Without an installed adapter, this prerequisite remains unverified. File inspection
validates declared artifact hashes and rechecks inputs before returning. Empty
artifact lists provide no coverage of undeclared files. In-memory inspection does
not verify package artifacts. Fingerprints bind inputs, requirements, findings,
verification scope and validator sources. They are provenance, not certification.

Discovery never reads feedback, applies commands, invokes IK, ticks the runtime,
acquires authority, arms equipment, steps physics or changes the action registry.
`execution_verified` is always false. Authority, physical readiness, parameters and
fresh completion feedback remain explicit prerequisites.

## Existing implementation audit and ownership

| Existing owner | Reused boundary |
| --- | --- |
| `control/package.py` | MachineAction, AdapterContract, native identities, bounds and action validation; shared base binding validation extracted unchanged |
| `control/actions.py` | Exact installed-adapter/IK validation; dispatch and observed completion remain here |
| `control/runtime.py` | Leases, arming, faults, heartbeat and motion authority |
| Control Studio capability endpoint | Additive catalog; preserve machine package consumed by ProcessRuntime |
| `processes/execution/adapters.py` | Revision-pinned machine-action bindings; no automatic adoption |
| `control/rover_scene` | Existing scene-specific discovery remains local; no generic station/task inference from it |
| Domain/MCP capability discovery | Provider and schema discovery remains separate from machine action catalogs |

Related roadmap issues #21 (identity), #23 (orchestration), #55 (decomposition),
#56 (electronics), #57 (assembly verification),
#59 (evidence), #62 (humans) and #63 (execution adapters) retain their ownership.
This implementation adds a report over existing contracts, not a domain IR,
process planner, interaction model or resource scheduler.

## Scope and remaining gaps

The supported derivation is a parameterized single-axis position move when the
adapter declares `move`. It preserves units, bounds, rates, actuator channels,
native joint/component IDs and optional kinematic parent relationships. Authored
multi-axis and tool actions retain their parameters and observation conditions.

Axis names cannot imply grasping, release, supported transfer, pressing force or
sealing. A `tool_move` handler alone cannot supply an IK workspace; discovery emits
an explicit warning and derives no Cartesian template. State-dependent availability,
resource reservations, collision-free planning, force/deformation and material
outcomes remain outside this slice. The packaging axis cycle still does not prove
carton transfer or sealing. No physical motion improvement is claimed.

See [reproducible results](evidence/issue-72-capabilities/README.md) and
[execution readiness](execution-readiness.md).
