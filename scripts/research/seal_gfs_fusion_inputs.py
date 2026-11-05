"""Seal admitted snapshots after a separate complete physical value replay."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.gfs_fusion_evidence import audit,read,digest

DIRECTORY=ROOT/'data/gfs_fusion_inputs/2026-11-05'


def main(log_path):
    summary,_=audit(DIRECTORY);expected='Full snapshot value replay PASS '+str(summary['samples']);log_path=Path(log_path);log=log_path.read_text(encoding='utf-8-sig')
    if expected not in log or 'Traceback' in log:raise ValueError('Complete isolated raw-value replay required')
    path=DIRECTORY/'station/GHCNh_KSI0000RKSL_2026.psv';receipt=read(path.with_suffix('.psv.receipt.json'))
    if receipt['status']!=200 or digest(path)!=receipt['sha256'] or path.stat().st_size!=receipt['bytes']:raise ValueError('Station source receipt differs')
    result=dict(version='gfs_fusion_snapshots_v1',audit=summary,files={p.relative_to(DIRECTORY).as_posix():digest(p) for p in DIRECTORY.rglob('*') if p.is_file()},
        value_replay=dict(samples=summary['samples'],log_sha256=digest(log_path),command=['tmp/planning/gfs72/env/Scripts/python.exe','scripts/research/collect_gfs_fusion_inputs.py','decode-check']),
        auditor_sha256=digest(ROOT/'clicomap/research_validation/gfs_fusion_evidence.py'),producer_sha256=digest(Path(__file__)),raw_payloads_versioned=False,
        operational_delivery_certified=False,pm_skill_evaluated=False,pm_and_station_publication_clocks_verified=False)
    with (DIRECTORY/'collection.json').open('x',encoding='utf-8',newline='\n') as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
    print('Sealed',summary['dates'],'dates,',summary['samples'],'forecast fields; no PM skill claim',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--replay-log',required=True);args=parser.parse_args();main(args.replay_log)
