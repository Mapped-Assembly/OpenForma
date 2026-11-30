# Issue #72 — Phase 0 baseline and post-#73 handoff

Phase 0 is complete **as an investigation**, not as a claim that all five machines accomplish their complete real-world tasks. This evidence snapshot changes documentation/artifacts only.

## Revisions and reproduction

- Pre-#71 comparison: `6b56d4e63a99691fbc7f9102e8299daa9f26c50d`.
- Initial baseline (#71 merged): `34ff5b5b67ddee82e32f4eeceae96f315c4af37e`.
- Tested final implementation: local `c32898a94c3f8ab9664adfa4162243650fc79e85`; published as `7cdd2e33b9b74235ae0646fe5ac47dd9a51b7f0f` with identical file tree `384e9e173fa041fce9f5133da5d730ff13655088`.
- #73 merged baseline for subsequent work: `aaceac89632e53a8b5ac944c97b5be1fcec9264c`, with the same tested tree. The merge commit was not separately re-executed; its file tree was verified identical.
- Initial clean Python 3.12 environment used published dependencies and a wheel from pinned source. Published OpenForma 0.4.2 lacked the CAD builder. Initial install hit temporary-disk exhaustion; one retry with workspace TMPDIR succeeded. No dependency downgrade.
- [Original baseline archive](openforma-71-stress-test.zip): five fixture declarations, STEP/MJCF assets, 37 cases, 3 unsupported-contract probes, 7 parent-runtime replays, commands, versions, hashes, traces and report.
- [Correction/delivery archive](openforma-supported-delivery.zip): 27 diagnostic/confirmation cases, revised designs, failures, successful receipts, native GIF, public-interface host and report.
- Reports are immutable historical snapshots. Their notes about an unpublished PR describe the time of capture; **#73 is now merged**.

For the maintained regression path, check out the pinned #73 merge, install `.[robot-sim,control]` and pytest, and run:

```bash
python -m pytest tests/control -q
```

See [pinned regression fixtures](https://github.com/Mapped-Assembly/OpenForma/tree/aaceac89632e53a8b5ac944c97b5be1fcec9264c/tests/fixtures/cad_runtime) and [integration tests](https://github.com/Mapped-Assembly/OpenForma/blob/aaceac89632e53a8b5ac944c97b5be1fcec9264c/tests/control/test_physical_handoff.py). For the original stress suite use the archive's pinned #71 source, its scripts and empty output folders, as documented in REPORT.md. Follow the archive version lock; do not overwrite preserved evidence with a new trial.

## Scope by machine

| Machine | Initial baseline | Post-#73 finding | Remaining task boundary |
|---|---|---|---|
| XYZ gantry | Three joint-position stations passed | Strict checks exposed a return-limit excursion; original sequence passes at 1 ms and 0.25 ms | No grasp or material-delivery claim; guides idealized |
| Articulated arm | Three joint poses passed, including renamed/remounted variants | Valid poses continue to pass | Task-space IK and grasping unsupported/untested |
| Conveyor | Rollers passed; loose payload fixed, 0 mm travel | Native free payload delivers within the declared region in two revised support layouts | Millimetre-scale timestep sensitivity; contact not empirically calibrated |
| Linear press | Clear approach/retract passed; obstructed strong stroke falsely completed | Overlap/underpowered declarations reject; penetrating stroke faults | Loaded pressing force/material deformation and real actuator qualification unverified |
| Packaging mechanism | Three axis stages passed; no packaging outcome | Original sequence passes at finer steps after return-limit fault exposed | Carton transfer, sealing and full process completion not demonstrated |

Final conveyor conditions include X 30–45 mm, Y ±2 mm, Z 49–51 mm, native contact-normal force >=0.1 N, joint convergence and 0.2 s dwell. At 0.0625 ms the three-roller case reached X 36.767 mm with Z 49.893 mm and 0.648 N observed support; the longer-payload two-roller alternative reached X 37.023 mm. Neither uses direct pose overrides. All physical guard bounds remain unchanged.

## Ranked friction points and owners

| Rank | First failed contract / evidence | Classification | Owner / next work |
|---|---|---|---|
| P0 | Adjacent links overlap 5 mm without native contact; independent overlap and blocked press can still complete | Execution acceptance failure | Compiler contact coverage and adapter validity guards improved by #73; unify diagnostics and expose scope |
| P0 | Root payload fixed to world; explicit free CAD joint rejected | Unsupported infrastructure/declaration | CAD identity/compiler; #73 adds explicit free-root mobility, not a new driven payload axis |
| P0 | Underpowered press accepted at build and falls; input lacks complete rated drive/load chain | Infeasible under stated mass/effort assumptions; broader ratings unverified | Compiler neutral gravity check added; MechanicalIR/ElectricalIR and operating-envelope coherence remain |
| P1 | Valid hole collides as solid convex hull | Unsupported collision fidelity, not proof of design infeasibility | CAD collision backend; #73 rejects detected concavity, does not implement decomposition |
| P1 | Same task outcome changes with integration/contact assumptions; original two-roller payload loses rear support after ~15 mm | Numerical sensitivity and design insufficiency | Declare numerical settings, compare refinements, check support geometry; no automatic correction yet |
| P1 | IK, force/transport outcome contracts absent in original adapter | Unsupported task evidence/planning | #73 exposes position/contact observations; generic capability discovery, planning and process composition remain |
| P2 | Manual bindings, repeated trials and diagnosis needed | Agent workflow friction | Unified readiness, then constrained correction; instrument efficiency rather than infer savings |

No global feasibility claim follows from one failed trajectory. No simulated receipt is hardware certification. Exact guards are discrete per substep, not a continuous swept-volume proof. Small-feature concavity, physical rating completeness and calibrated contact remain limitations.

## Measurement coverage

- Initial suite: **67 passed, 6 skipped, 11 subtests passed**, 8.38 s.
- Final suite: **76 passed, 6 skipped, 11 subtests passed**, 37.52 s. More tests were added; these are not a matched performance-speed comparison.
- Original 37 case wall times sum to approximately **134.34 s**, including build/CLI/runtime/artifact work, excluding install, authoring and investigation. Per-case timings are retained.
- Initial gantry/arm/conveyor/press/packager build wall times: **3.16 / 2.75 / 2.81 / 2.83 / 2.67 s**; execution wall times: **0.84 / 0.98 / 2.53 / 0.54 / 1.04 s**.
- Manually authored axis-to-joint mappings and drive declarations per machine: **3 / 3 / 2 / 1 / 3**. Occurrence-to-STEP mappings and action targets are also manual; no automatic binding claim.
- One install retry. Design/numerical variants and rejected trials are preserved rather than erased. No project-specific runtime controller was introduced; Python hosts author data, dispatch existing APIs and record evidence.
- Token consumption, total human/agent authoring time and comprehensive time-to-first-valid-execution were **not instrumented**. They are unknown, not zero. Those acceptance metrics remain open.
- The parent CLI lacks the compiler. Replaying seven identical generated bundles through the parent runtime reproduced the positive motion and overlap results. This isolates inherited runtime weaknesses; there is no fabricated pre-#71 compiler speed ratio.
- Full calibration and submillimetre trajectory convergence are not established. Fine timestep halving still changes delivery X by approximately 1.6–1.75 mm.
- Positive and negative controls exist; **zero silent acceptance of unsupported behavior across the entire system is not yet established**.

## Handoff

Next work is an audit of the existing implementations and related issues #21, #23, #55, #56, #57, #59, #62, #63 and #65, followed by a unified execution-readiness report. Preserve existing IR/runtime ownership. Return component IDs, failed contracts, input revision, evidence, classification and actionable diagnostics; do not replace unsupported cases with custom controllers. The broader #72 acceptance checklist remains open.

## Archive integrity

| File | Bytes | SHA-256 |
|---|---:|---|
| openforma-71-stress-test.zip | 985870 | `b7575b476e5bef9cd11b95827f9e768e83f72daf9fdb1029fd3c8df24f32e89f` |
| openforma-supported-delivery.zip | 1640749 | `dbe941d7d5d50a9c05acc3347024bb512f0190336363c796f87d9197dedd4dfc` |

Archives also contain per-file manifests and version-bound action/configuration receipts.
