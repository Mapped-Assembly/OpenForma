# Declarative physics worlds (v1)

Part of #82, implementation #84. The world sidecar binds reusable machine packages to one pinned, precomposed MJCF world. It is not a simulator host, a task planner or another machine definition.

## Discover and validate

Install OpenForma with the robot-sim extra. Run:

```bash
forma-core machine world-schema
forma-core machine validate-world world.json
```

Python: `forma_core.control.physics_world.PhysicsWorld`, `load_physics_world(path)` and `validate_physics_world(path)`. Schema discovery does not require MuJoCo. Native validation requires it and never steps physics.

## Contract

- World-relative POSIX paths, SHA-256 pinned through existing PackageArtifact. Nested package/config artifacts must also be pinned at the world boundary. A machine instance references its original package and joint configuration, without rewriting either.
- Each machine instance has a stable dictionary key, a native root body, an explicit world-frame pose (mm, wxyz quaternion), and an exact local-axis to native joint/actuator mapping. Local IDs are retained. Explicit bodies, geoms and sites maps cover named local native elements exactly and bind within the instance root; they are the namespace seam for observation and tool planning. Sensor-specific mapping is not yet supported. Two instances may use the same package but may not own the same native joint, actuator or overlapping body subtree.
- Entities bind stable IDs to named native bodies and collision geoms. Rigid free entities must declare positive mass and have exactly one native free joint; fixed entities must be static world-rooted bodies. Optional initial support identifies a fixed entity and requires native initial contact. This does not prove stable support under dynamics. Native geometry and inertia remain authoritative; no synthetic inventory or attachment.
- Required physical_limits uses the existing PhysicalLimits schema. Native initialization checks neutral pose, joint/actuator semantics, ranges, contact penetration and configured gravity checks. All native actuators must be owned. A v1 world rejects mocap bodies.
- The validator constructs a temporary flattened axis configuration only to reuse the native adapter's compilation and safety checks. It does not publish that configuration as a new machine package. The report returns original package/config hashes, instance mappings, world hash, and execution_verified=false.
- Initial transforms must match the compiled MJCF; v1 does not automatically assemble or rewrite models. Authors provide a precomposed world as a pinned artifact. Machine package local model geometry equivalence to world geometry is not automatically proven; physical acceptance is a separate gate. No non-world frames, general scene composition, sensor remapping, shared stepping, server or execution in this issue.

## Example structure

```json
{
  "format": "forma.physics-world",
  "version": 1,
  "world_id": "example",
  "model": "world.xml",
  "artifacts": [],
  "physical_limits": {},
  "machines": {},
  "entities": {}
}
```

This is a shape illustration, not a valid runnable manifest: fill artifact pins and at least one instance. The executable fixture in tests/control/test_physics_world.py builds two layouts from the same local package and validates asset integrity, mappings, poses and native initialization.

## Handoff to #85/#86

Reuse the pinned declaration, original packages and per-instance mappings. Do not run the temporary combined adapter as a runtime: it retains standalone stepping semantics. A single world owner must stage scoped controls and step once per substep; reads must be side-effect free. Preserve package hashes and local action IDs, and explicitly remap observation/site names for each instance before action execution. Validation is not evidence of grasp, support during movement, goal satisfaction or sensor fidelity.
