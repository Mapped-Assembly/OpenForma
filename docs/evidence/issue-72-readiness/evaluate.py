"""Measure unified preflight against immutable baseline and correction inputs."""
from __future__ import annotations
import json,time
from pathlib import Path
from forma_core.control.readiness import execution_readiness,render_readiness

ROOT=Path(__file__).resolve().parent

def main()->None:
    """Record scoped results and timings; never run actions or edit source cases."""
    cases=[]
    for group in ['stress71/run-1','stress71/additional','stress71/confirmation','correction']:
        for result in sorted(Path(group).glob('*/result.json')):
            path=result.parent/'request.json'
            if not path.exists():
                cases.append({'case':str(result.parent),'scope':'not-applicable','reason':'Original case failed before a CAD build declaration was produced.'})
                continue
            start=time.perf_counter();report=execution_readiness(path)
            cases.append({'case':str(result.parent),'wall_s':time.perf_counter()-start,'report':report.model_dump(mode='json')})
    for name in ['gantry','arm','conveyor','press','packager']:
        path=Path('stress71/run-1')/name/'request.json'
        kwargs={'require_free_bodies':('payload',)} if name=='conveyor' else {}
        report=execution_readiness(path,**kwargs)
        (ROOT/f'{name}.json').write_text(report.model_dump_json(indent=2))
        (ROOT/f'{name}.txt').write_text(render_readiness(report))
    (ROOT/'results.json').write_text(json.dumps(cases,indent=2))
    counts={}
    for c in cases:
        key=c.get('report',{}).get('status',c.get('scope'));counts[key]=counts.get(key,0)+1
    print(json.dumps({'cases':len(cases),'counts':counts,'preflight_wall_s':sum(c.get('wall_s',0) for c in cases)},indent=2))
if __name__=='__main__':main()
