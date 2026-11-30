# Declarative physical-runtime regressions

These synthetic STEP/assembly/drive fixtures exercise public CAD compilation and
MachineRuntime action completion. They are simulation tests, not hardware designs.

- `gantry`: the original three-station XYZ sequence at 1 ms integration, retaining
  its original gains, limits and targets. The former 2 ms case overshot a limit.
- `packager`: original pusher/head/gate motion sequence at 1 ms. This tests actuator
  motion only; no sealed-package or carton-transfer claim.
- `conveyor`: three driven rollers, a free 120 mm payload, 0.25 ms integration,
  2 ms contact time constant and 40 degree/s maximum rate. Completion requires
  payload X >= 30 mm, height 49–51 mm and native normal support force >= 0.1 N,
  together with joint convergence and a 0.2 second dwell.

No fixture relaxes the generated 0.2 mm penetration/linear excursion or 0.2 degree
angular excursion guards. STEP solids use millimetres. Bearings and guides remain
ideal scalar supports; densities and drive ratings are explicitly synthetic.
Finer-resolution trials confirm task completion but show millimetre-scale final
position sensitivity. Do not infer precise trajectory accuracy or calibrated
physical contact coefficients from these fixtures.
