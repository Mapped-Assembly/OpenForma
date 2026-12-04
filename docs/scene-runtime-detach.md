# Owner-authorized scene detach

`POST /api/control/v2/machines/{machine_id}/scene-detach` accepts a private owner
session, exact runtime epoch, workspace/service identities, scene revision,
dependency ID and immutable instance asset/version. Configure `FORMA_SCENE_ENDPOINT`
as one exact loopback Rust origin and privately share `FORMA_RUNTIME_ADAPTER_TOKEN`
(32+ random characters) with that Rust service. No caller-selected URL, redirects
or browser credential forwarding is supported.

The host validates the exact persisted association, then calls MachineRuntime.retire
synchronously. Retirement interrupts actions, disables output, clears ownership and
leases, and rejects claims/takeovers for this runtime object. Only after retirement
does the trusted host request Rust's durable guard removal. OI exposes this through
BoundMachineSession.detach(expectedRevision).

If Rust fails, retirement remains and the guard is retained. Only the original owner
may explicitly retry that association after reviewing the revision. Lost responses
require reading the saved scene. Restart creates a new runtime epoch; it does not
authorize old-epoch detach. Ordinary release and stop-observing do not detach guards.

Virtual runtimes are supported. Physical hardware detach fails with
`detach_physical_stop_unverified`: the adapter interface lacks an independently
verified physical-stop contract. Faulted virtual runtimes also fail closed.

## Articulated assemblies

The existing request accepts optional `additional_bindings`, up to 31 additional
`{dependency_id, instance_id, asset_id, asset_version}` records. The primary pin
and these records must cover every guard in the scene for this machine/epoch.
The bridge validates unique identities, exact versions and the complete set
before retiring the runtime, then sends the same group to Rust for atomic removal.
A missing or changed sibling rejects preflight without retiring the machine.
A failed commit still fences the entire runtime; explicit original-owner retries
must preserve the complete original group. This extends the virtual-only detach
contract without weakening physical stop-confirmation requirements.
