"""Compare identical linear declarations against pinned parent and current source."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from forma_core.control.readiness import execution_readiness
from tests.control.test_linear_mechatronics import native_linear_fixture


def main() -> None:
    """Generate synthetic inputs and call public preflight APIs without motion."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline-source', required=True, type=Path)
    args = parser.parse_args()
    baseline_source = args.baseline_source.resolve()
    baseline_sha = subprocess.check_output(['git', '-C', str(baseline_source), 'rev-parse', 'HEAD'], text=True).strip()
    names = ['valid', 'missing-geometry', 'force-overload', 'input-overspeed', 'stroke-overrun',
             'gearbox-overload', 'motor-overcurrent', 'motor-overspeed', 'voltage-shortfall',
             'low-efficiency', 'unsourced-transmission']
    rows = []
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        for kind in ('screw', 'belt'):
            for name in names:
                case = kind + '-' + name
                folder = root / case; folder.mkdir()
                path, sidecar = native_linear_fixture(folder, kind)
                raw = json.loads(sidecar.read_text())
                drive = raw['drives'][0]; linear = drive['linear_transmission']
                motor = raw['electrical']['parts'][2]['engineering']['motor']
                dimension = 'lead_m_per_rev' if kind == 'screw' else 'pitch_radius_m'
                if name == 'missing-geometry': linear[dimension] = None
                elif name == 'force-overload': linear['output_force_limit_n'] = 5.
                elif name == 'input-overspeed': linear['maximum_input_speed_rad_s'] = .1
                elif name == 'stroke-overrun': linear['maximum_mm'] = 10.
                elif name == 'gearbox-overload': drive['output_torque_limit_nm'] = .001
                elif name == 'motor-overcurrent': motor['continuous_current_limit_a'] = .1
                elif name == 'motor-overspeed': motor['maximum_speed_rad_s'] = .01
                elif name == 'voltage-shortfall': linear[dimension] = .00001
                elif name == 'low-efficiency': linear['efficiency'] = .01
                elif name == 'unsourced-transmission': drive['transmission_source'] = None
                sidecar.write_text(json.dumps(raw))
                start = perf_counter()
                current = execution_readiness(path, mechatronics=sidecar)
                rows.append(dict(case=case, current_wall_s=perf_counter()-start,
                    declarations={'native': json.loads(path.read_text()), 'mjcf': (folder/'model.xml').read_text(), 'mechatronics': raw},
                    current=current.model_dump(mode='json')))
        # Separate process and cwd prevent the current checkout's modules leaking into baseline.
        code = '''import json,sys,time
from pathlib import Path
from forma_core.control.readiness import execution_readiness
root=Path(sys.argv[1]);results={}
for folder in sorted(root.iterdir()):
 if not folder.is_dir(): continue
 start=time.perf_counter()
 native=execution_readiness(folder/'native.json')
 qualified=execution_readiness(folder/'native.json',mechatronics=folder/'mechatronics.json')
 results[folder.name]={'native_status':native.status.value,'report':qualified.model_dump(mode='json'),'wall_s':time.perf_counter()-start}
(root/'baseline.json').write_text(json.dumps(results))
'''
        subprocess.run([sys.executable, '-c', code, str(root)], cwd=baseline_source,
                       env={**os.environ, 'PYTHONPATH': str(baseline_source)}, check=True)
        baseline = json.loads((root/'baseline.json').read_text())
        for row in rows: row['baseline'] = baseline[row['case']]
    result = dict(baseline_sha=baseline_sha, cases=rows)
    Path(__file__).with_name('results.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({'baseline_sha': baseline_sha, 'cases': len(rows),
        'baseline_native_ready': sum(r['baseline']['native_status']=='ready' for r in rows),
        'baseline_qualified_ready': sum(r['baseline']['report']['status']=='ready' for r in rows),
        'current_ready': sum(r['current']['status']=='ready' for r in rows),
        'current_blocked': sum(r['current']['status']=='blocked' for r in rows)}, indent=2))


if __name__ == '__main__':
    main()
