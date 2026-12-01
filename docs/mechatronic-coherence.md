# Declared mechatronic coherence

Step 2 of #72 adds an opt-in check of the complete **declared native effort/rate
rectangle** for geared brushed-DC rotary axes and declared screw/belt linear conversions. Native initialization previously
said nothing about whether a gearbox, motor, driver and supply could deliver that
envelope. It still does not, unless this additional contract is requested.

```bash
forma-core machine mechatronics-schema --output mechatronics.schema.json
forma-core machine readiness machine.json --mechatronics mechatronics.json --output readiness.json
```

Use a CAD build request, MuJoCo configuration or MachinePackage as `machine.json`.
The sidecar must be inside the input directory. It contains the existing
ElectricalIR, the canonical MachineDefinition fingerprint and one DriveChain per
axis. Use `forma_core.domains.base.fingerprint(machine_definition)` for that
identity; it is not a file-byte hash. Generated CAD definitions are available in
the built bundle. The report also pins the native input, assets and sidecar bytes.
Do not author missing ratings as convenient values just to obtain a ready result.

The `--mechatronics` flag **requires** these checks. Missing/invalid sidecars,
unsupported models, unavailable native initialization and unknown ratings block.
`--static-only --mechatronics ...` blocks because it cannot establish native effort
bounds. Without the flag, readiness remains initialization-only and reports
`mechatronics_not_established` as a nonblocking unknown. All reports continue to
set `execution_verified: false`. `mechatronic_envelope_checked` means the specific
declaration checks succeeded, never hardware qualification.

## Ownership and equations

- ElectricalIR owns motor constants, controller ratings, net topology, source/load
  budgets and existing runtime bindings. This change adds optional
  `continuous_current_limit_a` and `maximum_speed_rad_s` to MotorConstants. Legacy
  documents remain valid; missing values block this new requested check.
- DriveChain owns references linking those parts to one axis and a named, sourced
  transmission declaration: input/output speed ratio, efficiency and rated gearbox-output
  torque. Linear axes additionally declare screw lead or belt pitch radius,
  conversion efficiency, force rating, shaft-speed limit and travel bounds. It does not create new geometry or a second machine/runtime.
- The existing native adapter owns joint identity, joint limits and unit-gear
  actuator semantics. The checker reads its finite `actuator_forcerange`, using
  the larger absolute bound conservatively for both directions, and the machine's
  `max_rate`. The physical gearbox ratio is **not** written into MuJoCo actuator
  gear: the native actuator already acts at the joint output.
- The shared `estimate_motor_demand` calculation consumes a declared, one-second
  envelope point through `MotorOperatingDemand`, without simulation or measurement
  provenance fields. The existing `estimate_motor_history` API remains a wrapper
  with its original required simulation hash and joint identity. No observation
  or measured history is produced.

For output effort T, rate w, reduction G and efficiency eta:

`motor torque = T / (G * eta)`; `motor speed = w * G`;
`I = motor torque / Kt + I0`; `V = Ke * motor speed + I * R`;
`bus power = V * I / controller efficiency`.

Rotary degrees/second are converted to radians/second exactly once. For linear
axes the separate conversion below occurs first; native force is never treated
as torque. Full effort and rate
are evaluated together; this conservative rectangle can reject an application
that would pass with a separately verified correlated trajectory. Motor current,
maximum speed, gearbox torque, driver current, driver bus voltage and available
voltage headroom are checked without clipping demand. Zero mechanical speed would
still incur copper loss; no duty-cycle averaging is used to excuse peak overload.

The selected driver must be a load on the chosen power domain. Its declared
on-power must cover the computed demand. Existing power-budget validation then
sums simultaneous loads, including converter losses, against source capacity.
Motor and driver need distinct output and return nets and the motor's existing
revision-pinned runtime binding. One motor, driver and transmission per axis is
required; shared resources and parallel motor paths require another model.

## Findings and limits

Findings reuse Step 1's owning-contract/component/classification/remediation
fields, with numerical required/available values. Unknown data is `unverified`,
missing links are `missing`, bad revisions/shorted nets are `invalid`, exceeded
ratings are `infeasible`, and unmodeled drive types are `unsupported`. Electrical
validation warnings remain blocking for this requested compatibility scope.

This implementation covers steady motoring of rotary brushed-DC drives and
specified screw/belt conversions. BLDC phase currents, stepper pull-out curves,
regeneration, braking, shared drivers, thermal transients and duty-dependent
continuous derating remain unsupported or outside scope. It does not prove load
adequacy, tracking, acceleration, stiffness/backlash, gearbox life, fastening,
physical harness routing/ampacity, protective-device coordination, controller
firmware behavior or hardware safety. Declared source URIs and digests are not
fetched or experimentally verified. A generous or invented rating remains an
unverified physical assertion even when arithmetic is internally consistent.

The existing electrical runtime binding equates its object's ref_des with the
axis component_ref. CAD designs using a different mechanical output identity must
resolve that existing identity contract explicitly; this checker does not silently
assume a motor is the moved payload. Additional motor-to-output identity modeling
is future work.

## Evidence

[Benchmark declarations and results](evidence/issue-72-mechatronics/README.md)
compare native-only initialization with requested coherence on identical models.
Tests also cover two independent axes on one shared supply, missing connections,
logical shorts, nonfinite ratings, input races, CLI schema discovery and the
no-physics-step invariant. Sources/ratings in the fixtures are synthetic.

## Linear conversions

For a linear axis (`unit: mm`), add `linear_transmission` to its DriveChain.
The discriminator `kind` must be `screw` or `belt`. Rotary axes reject this field;
linear axes without it remain blocked. Existing rotary sidecars stay valid.

| Field | Meaning |
|---|---|
| `lead_m_per_rev` (screw) | Translation per full screw revolution; use **lead**, not multi-start thread pitch |
| `pitch_radius_m` (belt) | Effective pulley pitch radius, not outside radius |
| `efficiency` | Conversion efficiency, separate from upstream gearbox efficiency |
| `output_force_limit_n` | Rated axial force for the stated operating conditions |
| `maximum_input_speed_rad_s` | Rated screw/pulley shaft speed, after the gearbox |
| `minimum_mm`, `maximum_mm` | Allowed travel in the same coordinates as the native axis |

All listed values are required for a passing check. Unknowns remain `unverified`;
nonpositive geometry, nonfinite values, mixed screw/belt fields and inverted
stroke bounds fail schema validation. The existing `transmission_source` must
support the declared transmission facts; it is not automatically fetched.

Given native force F in N and rate v = `max_rate * 0.001` in m/s, define distance
per radian k = `lead_m_per_rev / (2*pi)` for a screw, or `pitch_radius_m` for a belt.
Then:

- Gearbox-output shaft torque is `T = F*k/linear_efficiency`.
- Gearbox-output shaft speed is `w = v/k`.
- Motor torque is `T/(gear_ratio*gear_efficiency)` and speed is `w*gear_ratio`.

`output_torque_limit_nm` still rates the gearbox-output rotary shaft, before the
linear conversion. Force and screw/pulley speed have their own ratings. Full axis
travel must fit inside the declared stroke. Mechanical input power consequently
includes both losses: `F*v/(linear_efficiency*gear_efficiency)`. No physical gear
or screw is inserted into the unit-gear native actuator model a second time.

This is an equivalent steady-load calculation, not screw/pulley CAD validation or
transmission dynamics. Buckling, screw critical-speed derivation, bearing loads,
belt pretension/tooth engagement, compliance, backdriving and holding/brake
capacity are not calculated. Supply appropriate rated limits; a passing envelope
does not prove that a vertical load stays held when power is removed. Acceleration
and regenerative motion still require additional models.

[Linear before/after evidence](evidence/issue-72-linear-mechatronics/README.md)
uses the same pinned native models and supplied sidecars on merged #75 and this
extension, including failing controls. Tests also cover a CAD-generated vertical
axis and mixed rotary/linear axes sharing one supply.
