# Independent goal verification (#88)

Shared-world tasks may carry an operator-authored forma.world-goal v1 alongside the natural-language goal. The contract is validated against the world and assigned machine before dispatch, then pinned by its SHA-256 in the task journal. The worker can inspect but cannot change it. A task without a contract cannot report verified completion; legacy non-shared runners retain their behavior.

Example task body (replace the world hash with the actual validated manifest hash and choose declared entity IDs):

```json
{
  "goal": "Move the payload to the destination and release it",
  "goal_contract": {
    "format": "forma.world-goal",
    "version": 1,
    "world_sha256": "<actual world SHA-256>",
    "dwell_s": 0.1,
    "predicates": [
      {"kind":"position","entity_id":"payload","target_mm":[100,0,25],"tolerance_mm":5},
      {"kind":"displacement","entity_id":"payload","minimum_mm":80},
      {"kind":"settled","entity_id":"payload","maximum_linear_mm_s":2,"maximum_angular_rad_s":0.1},
      {"kind":"contact","entity_id":"payload","other_entity_id":"floor","minimum_force_n":0.1},
      {"kind":"released","entity_id":"payload","machine_id":"gripper"}
    ]
  }
}
```

Supported predicates are position (world-frame origin), displacement from the initial host snapshot, settled (bounded linear/angular velocity), contact (positive native force between declared entity geometry), released (no active contact with the assigned machine's mapped geometry), and axis (local simulated axis position in declared units). All must be true. No predicate implies a complete grasp history, stable support indefinitely, or causation by the assigned agent.

On finish_task(completed), the host first validates completed action receipt IDs, disarms the machine, then independently evaluates predicates against advancing native physics samples for the declared simulation-time dwell. No new samples, faults, missing observations, wrong world hashes or unsatisfied predicates prevent completion. Rejected post-disarm verification ends the task as failed rather than automatically rearming. Receipt includes world sequence/time, provenance, contract hash, individual observed values and dwell. Dwell is sampled at host observation intervals, not a proof of every native substep or indefinite future stability.

Natural-language-to-predicate translation and operator confirmation are not implemented here; an operator or trusted client must supply a contract that faithfully reflects the objective. Goal verification is not a second control runtime and does not bypass existing ProcessRuntime or machine action completion rules. Process-level integration remains unchanged. No hardware evidence is claimed.

Regression tests: tests/control/test_goal_verification.py. Native CI required. The positive/negative task-runner fixtures isolate the goal gate using a fixture action receipt; they do not prove physical transfer. Full end-to-end held-out physical and real-model acceptance is #89.
