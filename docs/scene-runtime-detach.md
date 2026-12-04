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
