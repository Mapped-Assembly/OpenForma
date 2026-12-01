# Cross-domain embodied agent benchmark (#89)

Author the generic machine and freeze two cases before any model calls:

```bash
python examples/embodied_benchmark/author_machine.py /tmp/forma-machine
python examples/embodied_benchmark/author_suite.py /tmp/forma-machine/world.json /tmp/forma-suite
python -m forma_core.control.benchmark /tmp/forma-suite/suite.json --output /tmp/forma-results --worker examples/control_studio/task_worker.mjs --model PROVIDER/MODEL
```

Requires installed control/robot-sim extras, an installed OpenCode worker (npm ci in examples/control_studio) and configured provider credentials. Run from outside the checkout with the installed wheel for release evidence. The suite is frozen before model invocation; the runner checks declared world hashes, worker digest and identical machine package hashes, saves each task journal, physical state trace, final snapshot, and positive-case counts. Provider seed is unavailable and explicitly recorded as such. No fixture agent fallback.

The two authored cases change object identity, position, mass, direction of transfer and an environment fixture. They are small rigid-block transfer layout variants, not representative garden harvesting or warehouse autonomy; domain labels alone are not proof of meaningful topology generalization. The operator goal contract is authored independently from the agent and includes displacement, destination, contact, release and settled velocity. The recorded traces must additionally be inspected for actual lift and contact history; terminal predicates do not prove the entire trajectory.

Deterministic regressions remain separate: tests/control/test_contact_transfer.py, test_shared_world.py, test_shared_agent.py, test_goal_verification.py. Run with simulation/control extras. They cover contact transfer/empty grasp, resource conflicts, stop isolation, unknown entities/actions and false completion. Interruption followed by genuine model replanning, an independent topology and installed-wheel verification remain outstanding. The benchmark does not mark the full release gate passed from two positive cases alone.

## Evidence status

No provider-backed run or native deterministic test run has been performed in this change. Actual attempted/verified counts are unavailable, not zero-percent competence. Do not claim cross-domain generalization or release readiness until results are collected. Freeze a separate held-out suite before execution and do not tune code or prompts to it.