# Forma workspace: scene editing is not machine motion

Before making an articulated machine move, call `openindustries.rust_motion_discover`
(or `forma motion-guide --workspace PATH`). Read the reported configuration and
component availability. A passive workspace with no attached machine runtime does
not mean Forma lacks coordinated motion.

- FormaRust owns authored placement, asset pins, dependencies and scene revisions.
- OpenForma MachineRuntime owns coordinated axes, leases, watchdogs, execution and
  feedback. Declare joints, parent axes, CAD-body identities, origins, limits and
  timing in a machine-package JSON. Do not invent a second forward-kinematics engine.
- OI renders poses derived from one observed runtime frame. Authored transforms
  remain unchanged during motion. `set_instance_transform` is for layout editing;
  never use repeated per-link scene commands as an animation loop.
- Runtime absence, missing installed components and unsupported adapter capabilities
  are different conditions. Stop and report the exact gap instead of substituting
  a custom Python/browser controller or removing persistent runtime guards.

## Installed native motion example

On a Linux x86_64 bundle that reports `example.status = available`:

```sh
forma motion-example --workspace ./my-project --once --no-browser
```

Omit `--once --no-browser` for an interactive dashboard. This explicitly starts an
**isolated virtual example**, not a controller attached to the current workspace's
scene. It writes a fresh run under `my-project/.forma/motion-examples/`, retains
execution receipts and feedback frames, and never overwrites the user's scene.
It generates two CAD links through native authoring, declares and binds their
joints, executes coordinated motion, demonstrates explicit restart and the
supported owner detach/edit/rebind flow. No Node, Cargo or repository checkout
is required. The bundle includes `samples/articulated-agent/machine.json` and
`workflow.json`; discovery returns their exact paths and the executable command.
Native Windows workspaces remain supported for scenes/assets, but this installed
motion example is currently Linux x86_64 only. Use a supported Linux/WSL2 bundle;
do not claim a Windows runtime example was verified.

## Custom articulated machines: existing native interfaces

The generic workspace launcher does not currently attach an arbitrary machine
package. Do not interpret this as a platform-wide prohibition. To inspect and
validate a package in an installed control environment, use:

```sh
python -m forma_core.control.serve --help
python -m forma_core.control.serve --host 127.0.0.1 --port 0 --machine-package MACHINE.json
```

The host prints its endpoint. Its control API lives at
`/api/control/v2/machines/MACHINE_ID/`. Use the existing OpenIndustries SDK
`bindSceneAssembly`, `BoundMachineSession`, `runtimeObserver` and the packaged
example agent as the reference integration. Declare exact `instanceId`,
`dependencyId` and joint `axis_id`, `body_id`, `source_up_axis` entries with
`jointFrame: parent_zero`. Preserve parent-relative frames and asset versions.
Read capabilities and validate bindings before claiming/arming. Maintain the
owner's heartbeat, dispatch a registered action with coordinated parameters,
and inspect `stateFrame()` plus `actionStatus(run_id)`. Completion requires a
native receipt; an acknowledgement or changed saved transform is insufficient.
The passive observer never claims a lease or issues motion commands.

Starting a custom host alone does not connect it to the generic dashboard or
install an owner detach adapter. Shared owner identity, adapter configuration,
explicit bindings and the observer bridge must all be present. Use the packaged
example for a supported complete path; report custom attachment as unconfigured
until those checks pass. Never clear a runtime guard merely to publish new CAD.

## Evidence and limits

For virtual ideal-kinematic motion, retain the native action receipt, changing
simulated axis feedback, binding/epoch identities, and telemetry-driven CAD-body
positions. Verify authored transforms/revision remain unchanged during execution.
Never label simulated feedback as measured. Virtual kinematics does not establish
contact, collision safety, gravity, rigid-body dynamics, grasp or payload transfer.
Those claims require an explicitly configured physical adapter and its readiness
and observation checks; this example provides no such evidence.
