"""Replay native-only versus explicitly requested mechatronic declaration checks."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from forma_core.control.readiness import execution_readiness
from tests.control.test_mechatronics import native_fixture


def main() -> None:
    """Mutate only synthetic declarations and preserve the two scoped outcomes."""
    rows = []
    names = ['valid', 'missing-chain', 'unknown-gear', 'gear-overload', 'motor-overcurrent',
             'motor-overspeed', 'driver-overcurrent', 'supply-overload', 'understated-load',
             'stale-machine', 'unsupported-bldc', 'unsourced-motor']
    for name in names:
        with TemporaryDirectory() as tmp:
            path, sidecar = native_fixture(Path(tmp))
            raw = json.loads(sidecar.read_text())
            drive = raw['drives'][0]
            motor = raw['electrical']['parts'][2]['engineering']['motor']
            controller = raw['electrical']['parts'][1]['engineering']['controller']
            domain = raw['electrical']['power_domains'][0]
            if name == 'missing-chain': raw['drives'] = []
            elif name == 'unknown-gear': drive['gear_efficiency'] = None
            elif name == 'gear-overload': drive['output_torque_limit_nm'] = .01
            elif name == 'motor-overcurrent': motor['continuous_current_limit_a'] = .5
            elif name == 'motor-overspeed': motor['maximum_speed_rad_s'] = .1
            elif name == 'driver-overcurrent': controller['motor_current_limit_a'] = .5
            elif name == 'supply-overload': domain['current_limit_a'] = .1
            elif name == 'understated-load': domain['loads'][0]['on_power_w'] = .1
            elif name == 'stale-machine': raw['machine_sha256'] = '0' * 64
            elif name == 'unsupported-bldc': drive['motor_model'] = 'bldc'
            elif name == 'unsourced-motor': motor['source'] = None
            sidecar.write_text(json.dumps(raw))
            start = perf_counter()
            baseline = execution_readiness(path)
            result = execution_readiness(path, mechatronics=sidecar)
            rows.append(dict(case=name, wall_s=perf_counter()-start,
                declarations={'native': json.loads(path.read_text()), 'mjcf': (path.parent/'model.xml').read_text(), 'mechatronics': raw},
                native_only=baseline.model_dump(mode='json'), required_mechatronics=result.model_dump(mode='json')))
    target = Path(__file__).with_name('results.json')
    target.write_text(json.dumps(rows, indent=2) + '\n')
    print(json.dumps({r['case']: {'native_only': r['native_only']['status'],
        'required_mechatronics': r['required_mechatronics']['status'],
        'blockers': [f['code'] for f in r['required_mechatronics']['findings'] if f['blocking']]} for r in rows}, indent=2))


if __name__ == '__main__':
    main()
