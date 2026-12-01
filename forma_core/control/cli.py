"""Machine package schema and validation for host coding agents."""
import json
from argparse import Namespace
from pathlib import Path

from .package import MachinePackage, import_opencad_identity, load_machine_package


def _write(value, output):
    text = json.dumps(value, indent=2, allow_nan=False)+"\n"
    if output:
        Path(output).write_text(text, encoding="utf-8")
    else:
        print(text, end="")


def register_parser(subparsers):
    parser = subparsers.add_parser("machine", help="Inspect and validate executable machine packages (no execution).")
    commands = parser.add_subparsers(dest="machine_command", required=True)
    world_schema = commands.add_parser("world-schema", help="Print the declarative physics world schema.")
    world_schema.add_argument("--output")
    world_schema.set_defaults(func=world_schema_command)
    world_validate = commands.add_parser("validate-world", help="Validate pinned world and native instance bindings without stepping.")
    world_validate.add_argument("world", type=Path)
    world_validate.add_argument("--output")
    world_validate.set_defaults(func=validate_world_command)
    capabilities = commands.add_parser("capabilities", help="Discover declared actions and axis-action candidates without motion.")
    capabilities.add_argument("input", type=Path)
    capabilities.add_argument("--output")
    capabilities.add_argument("--human", action="store_true")
    capabilities.add_argument("--require-action", action="append", default=[])
    capabilities.add_argument("--require-handler", action="append", default=[])
    capabilities.add_argument("--require-observation", action="append", default=[])
    capabilities.set_defaults(func=capabilities_command)


    tool = commands.add_parser('plan-tool',help='Solve a declared native site pose and plan its joint path.')
    tool.add_argument('configuration',type=Path)
    tool.add_argument('request',type=Path)
    tool.add_argument('--output')
    tool.set_defaults(func=plan_tool_command)
    tool_schema = commands.add_parser('plan-tool-schema',help='Print the native tool pose request schema.')
    tool_schema.add_argument('--output')
    tool_schema.set_defaults(func=plan_tool_schema_command)
    plan = commands.add_parser('plan-joints', help='Search a sampled native joint path without execution.')
    plan.add_argument('configuration', type=Path)
    plan.add_argument('request', type=Path)
    plan.add_argument('--output')
    plan.set_defaults(func=plan_joints_command)
    plan_schema = commands.add_parser('plan-joints-schema', help='Print the joint planning request schema.')
    plan_schema.add_argument('--output')
    plan_schema.set_defaults(func=plan_joints_schema_command)
    readiness = commands.add_parser("readiness", help="Aggregate scoped execution blockers without motion.")
    readiness.add_argument("input", type=Path)
    readiness.add_argument("--output")
    readiness.add_argument("--human", action="store_true")
    readiness.add_argument("--mechatronics", type=Path, help="Require the local, pinned mechatronic drive contract.")
    readiness.add_argument("--static-only", action="store_true")
    readiness.add_argument("--require-free-body", action="append", default=[])
    readiness.add_argument("--require-observation", action="append", default=[])
    readiness.add_argument("--require-action", action="append", default=[])
    readiness.add_argument("--require-evidence", choices=["task-completion", "hardware-verification"])
    readiness.set_defaults(func=readiness_command)
    mechatronic_schema = commands.add_parser("mechatronics-schema", help="Print the existing-domain drive-chain sidecar schema.")
    mechatronic_schema.add_argument("--output")
    mechatronic_schema.set_defaults(func=mechatronics_schema_command)
    schema = commands.add_parser("schema", help="Print the machine package JSON Schema.")
    schema.add_argument("--output")
    schema.set_defaults(func=lambda args: _write(MachinePackage.model_json_schema(), args.output) or 0)
    validate = commands.add_parser("validate", help="Validate identities, actions, bindings and artifact hashes.")
    validate.add_argument("package")
    validate.add_argument("--output")
    validate.set_defaults(func=validate_package)
    mujoco_schema = commands.add_parser("mujoco-schema", help="Print declarative MuJoCo joint configuration schema.")
    mujoco_schema.add_argument("--output")
    mujoco_schema.set_defaults(func=mujoco_schema_command)
    mujoco_validate = commands.add_parser("validate-mujoco", help="Verify pinned assets and native joint/actuator bindings; no motion.")
    mujoco_validate.add_argument("configuration")
    mujoco_validate.add_argument("--output")
    mujoco_validate.set_defaults(func=validate_mujoco_command)
    build = commands.add_parser("build-cad-mujoco", help="Compile a CAD assembly and position drives into a pinned MuJoCo bundle.")
    build.add_argument("request", type=Path)
    build.add_argument("--output", type=Path, required=True, help="New bundle directory.")
    build.set_defaults(func=build_cad_command)
    identity = commands.add_parser("import-opencad", help="Preserve OpenCAD assembly/joint identities in a sidecar.")
    identity.add_argument("--assembly", required=True)
    identity.add_argument("--joints", required=True)
    identity.add_argument("--axis-joints", required=True, help="JSON file mapping control axis IDs to native joint IDs.")
    identity.add_argument("--output", required=True)
    identity.set_defaults(func=import_identity)


def validate_package(args):
    package = load_machine_package(args.package)
    _write(dict(valid=True, scope="structural-and-artifact-integrity", execution_verified=False,
        machine_id=package.definition.machine_id, package_sha256=package.sha256,
        adapter_id=package.adapter.adapter_id, actions=[a.action_id for a in package.actions],
        component_count=len(package.mechanical.assembly_snapshot["assembly"]["components"]) if package.mechanical else None,
        joint_count=len(package.mechanical.kinematic_joints) if package.mechanical else None), args.output)
    return 0


def import_identity(args):
    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))
    identity = import_opencad_identity(read(args.assembly), read(args.joints), read(args.axis_joints))
    _write(identity.model_dump(mode="json"), args.output)
    return 0


def mujoco_schema_command(args) -> int:
    """Discover the simulation contract without importing the optional engine."""
    from .mujoco_joints import MujocoJointConfiguration
    _write(MujocoJointConfiguration.model_json_schema(), args.output)
    return 0


def validate_mujoco_command(args) -> int:
    """Compile pinned MJCF and verify scalar bindings without stepping physics."""
    from .mujoco_joints import MujocoJointAdapter, load_mujoco_configuration
    path = Path(args.configuration)
    adapter = MujocoJointAdapter(load_mujoco_configuration(path), path.parent)
    _write(dict(valid=True, scope="native-joint-binding-and-artifact-integrity",
                execution_verified=False, configuration_sha256=adapter.config.sha256,
                axes=len(adapter.config.bindings), actuators=adapter.model.nu,
                adapter=adapter.describe().model_dump(mode="json")), args.output)
    return 0


def build_cad_command(args: "Namespace") -> int:
    """Build a local assembly relative to its JSON declaration."""
    from .cad_mujoco import CadMachineBuild, build_cad_mujoco
    spec = CadMachineBuild.model_validate_json(args.request.read_bytes())
    print(build_cad_mujoco(spec, args.request.parent, args.output))
    return 0


def readiness_command(args: Namespace) -> int:
    """Write a structured or human readiness report; blocked reports return 2."""
    from .readiness import execution_readiness, render_readiness
    report = execution_readiness(args.input, static_only=args.static_only, mechatronics=args.mechatronics,
        require_free_bodies=tuple(args.require_free_body), require_observations=tuple(args.require_observation),
        require_actions=tuple(args.require_action), require_evidence=args.require_evidence)
    if args.human:
        value = render_readiness(report)
        if args.output:
            Path(args.output).write_text(value, encoding="utf-8")
        else:
            print(value, end="")
    else:
        _write(report.model_dump(mode="json"), args.output)
    return 2 if report.status.value == "blocked" else 0


def mechatronics_schema_command(args: Namespace) -> int:
    """Discover explicit drive links and embedded ElectricalIR contracts."""
    from .mechatronics import MechatronicContract
    _write(MechatronicContract.model_json_schema(), args.output)
    return 0


def capabilities_command(args: Namespace) -> int:
    """Discover a pinned package; exit 2 for invalid inputs or unmet requests."""
    from .capabilities import discover_package, render_capabilities
    report = discover_package(args.input, required_actions=tuple(args.require_action),
        required_handlers=tuple(args.require_handler), required_observations=tuple(args.require_observation))
    if args.human:
        value = render_capabilities(report)
        if args.output:
            Path(args.output).write_text(value, encoding='utf-8')
        else:
            print(value, end='')
    else:
        _write(report.model_dump(mode='json'), args.output)
    return 2 if report.status == 'blocked' else 0


def plan_joints_schema_command(args: Namespace) -> int:
    """Expose request authoring without loading optional planning backends."""
    from .planning import JointPlanRequest
    _write(JointPlanRequest.model_json_schema(), args.output)
    return 0


def plan_joints_command(args: Namespace) -> int:
    """Return a scoped geometric path or structured blockers, never dispatch it."""
    from .planning import JointPlanRequest, JointPlanReport, plan_joint_path, _block, _finish
    try:
        request = JointPlanRequest.model_validate_json(args.request.read_bytes())
        report = plan_joint_path(args.configuration, request)
    except (ValueError, OSError) as error:
        report = _finish(JointPlanReport(findings=[_block('planning_request_invalid', str(error))]))
    _write(report.model_dump(mode='json'), args.output)
    return 0 if report.status == 'planned' else 2


def plan_tool_schema_command(args: Namespace) -> int:
    """Discover tool pose inputs without importing numerical backends."""
    from .tool_planning import ToolPlanRequest
    _write(ToolPlanRequest.model_json_schema(),args.output)
    return 0


def plan_tool_command(args: Namespace) -> int:
    """Return IK plus checked joint-path data, never dispatch or arm a machine."""
    from .tool_planning import ToolPlanRequest, ToolPlanReport, plan_tool_pose, _finish_tool
    from .planning import _block
    try:
        report = plan_tool_pose(args.configuration,ToolPlanRequest.model_validate_json(args.request.read_bytes()))
    except (ValueError,OSError) as error:
        report = _finish_tool(ToolPlanReport(findings=[_block('tool_request_invalid',str(error))]))
    _write(report.model_dump(mode='json'),args.output)
    return 0 if report.status=='planned' else 2


def world_schema_command(args: Namespace) -> int:
    """Discover the shared world contract without importing MuJoCo."""
    from .physics_world import PhysicsWorld
    _write(PhysicsWorld.model_json_schema(), args.output)
    return 0


def validate_world_command(args: Namespace) -> int:
    """Validate a pinned world in scratch native state, without execution."""
    from .physics_world import validate_physics_world
    _write(validate_physics_world(args.world), args.output)
    return 0
