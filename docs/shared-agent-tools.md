# Shared-world agent tools (#87)

The shared machine server uses SharedTaskRunner, extending MachineTaskRunner without replacing control authority. The existing OpenCode worker selects the shared-world-v1 tool profile from host initialization. Legacy sessions retain the original four tools.

## Tools

| Tool | Contract |
|---|---|
| inspect_machine | Original package, registered actions and feedback |
| discover_world | Stable entity IDs, native name mappings, observed poses, contacts, reservations, world revision and planning availability |
| inspect_entity | Exact declared entity ID -> world pose, velocity, mass, collision geoms and reservation |
| reserve_entity | Session-owned advisory claim/release |
| inspect_action | Resolve registered numerical parameters using existing ActionExecution.prepare; no dispatch |
| execute_action | Existing leased runtime action dispatch and feedback receipts |
| observe | Existing native feedback |
| finish_task | Existing action-evidence completion request; independent goal verification pending #88 |

World queries and action inspection do not step physics or change native state. Entity queries carry the world hash and sequence. Reservation claims are advisory, not grasp or collision constraints. Completion of an action does not prove task completion. Typed validation rejects unknown entities/actions, unexpected fields and out-of-range parameters; tool inputs/results/rejections are journaled. Resource claims are released on terminal task paths.

The worker prompt describes generic operating principles and explicitly instructs the agent to discover entities, compose registered actions, re-observe and report unsupported capabilities. Do not add application-specific task solutions to machine operating notes. Worker tools do not provide arbitrary filesystem or simulator mutation. This is not an OS-level sandbox.

## Remaining gates

Shared-world native planning/path dispatch still requires extension of existing planning and PathExecution contracts; standalone plan reports cannot be safely replayed against a changing shared model. The discovery response explicitly advertises this limitation. inspect_action is not a trajectory or collision verifier and its result is not a reusable plan token. Dynamic world revision checks for future plan dispatch must be implemented with that extension. Goal verification is #88; real-model held-out cross-domain testing is #89. The fixture in tests/control/test_shared_agent.py checks the tool boundary with an injected agent, not model competence.
