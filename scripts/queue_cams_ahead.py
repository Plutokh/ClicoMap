"""Queue at most two planned distant archive requests while the collector downloads.

Never alter an existing request. The collector's uncertainty guard stops safely
if it catches up during submission; the saved ID then permits an explicit resume.
"""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clicomap.pipeline import cams_forecast as cf
from clicomap.pipeline.gfas_collect import make_client, atomic_json


def run():
    plan = json.loads((cf.OUT / 'annual_plan.json').read_text(encoding='utf-8'))['jobs']
    progress = json.loads((cf.OUT / 'progress.json').read_text(encoding='utf-8'))
    if progress['state'] != 'running':
        raise ValueError('Only queue while an existing collector is running')
    current = next(i for i, job in enumerate(plan) if job['tag'] == progress['current'])
    client = make_client()
    submitted = 0
    for job in plan[current + 2:]:
        path = cf.RAW / (job['tag'] + '.collection.json')
        state = {'request': job['request'], 'state': 'submission_uncertain'}
        try:
            with path.open('x', encoding='utf-8') as stream:
                json.dump(state, stream)
        except FileExistsError:
            continue
        remote = client.retrieve(cf.DATASET, job['request'])
        state.update(request_id=remote.request_id, state=remote.status)
        atomic_json(path, state)
        print(json.dumps({'tag':job['tag'], 'state':state['state'], 'queued_existing_plan':True}), flush=True)
        submitted += 1
        if submitted >= 2:
            break


if __name__ == '__main__':
    try:
        run()
    except Exception as exc:
        print(json.dumps({'state':'stopped', 'error_type':type(exc).__name__,
            'http_status':getattr(getattr(exc,'response',None),'status_code',None)}), flush=True)
        raise SystemExit(1) from None
