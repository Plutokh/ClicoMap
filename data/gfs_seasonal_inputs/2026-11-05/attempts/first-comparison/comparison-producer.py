"""Compare calendar-registered GFS inputs to reused, qualified station reports."""
import argparse
import csv
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/gfs_seasonal_inputs/2026-11-05'
from clicomap.research_validation import gfs_seasonal_inputs as evidence,gfs_station_pairs as pairing


def save_new(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


def build():
    from clicomap.data_access.ghcnh_reference import verified_archive,MANIFEST,VALIDATION
    audit=evidence.audit(DIRECTORY);protocol=evidence.read(DIRECTORY/'protocol.json');manifest,_=verified_archive(ROOT)
    sources=[s for s in manifest['source_files'] if s['path'].endswith('KSI0000RKSL-2025.psv')]
    if len(sources)!=1:raise ValueError('Frozen Seoul2025 hourly reference required')
    source=sources[0];observed=pairing.observations(ROOT/source['path'],protocol['dates']);pairs=[]
    for day in protocol['dates']:
        records=evidence.read(DIRECTORY/'cases'/day/'decoded.json')['records'];pairs.extend(pairing.pair_records(records,observed,day))
    daily=pairing.daily_pairs(pairs);metrics=pairing.summarize(pairs,daily)
    result=dict(version='gfs_seasonal_station_comparison_v1',audit=audit,source=source,
        reference_manifest_sha256=evidence.digest(ROOT/MANIFEST),reference_validation_sha256=evidence.digest(ROOT/VALIDATION),
        protocol_sha256=evidence.digest(DIRECTORY/'protocol.json'),producer_sha256=evidence.digest(Path(__file__)),
        pairing_sha256=evidence.digest(ROOT/'clicomap/research_validation/gfs_station_pairs.py'),
        qualification_sha256=evidence.digest(ROOT/'clicomap/planning/ghcnh_reference.py'),
        pairs=pairs,daily=daily,metrics=metrics,
        unpaired_forecast_fields=['dewpoint_c','pressure_hpa','pblh_m','u10_ms / v10_ms individually'],
        limitations=protocol['limits']+['Same valid clock, but forecast grid versus a station report: not pure instrument error or PM skill',
            'Nine3hour endpoints approximate a day; they do not prove24hour observational completeness',
            'Wind is native10m grid vector speed versus reported station wind; sensor height/averaging equivalence unverified',
            'Monthly15th dates are not random dates or representative high-PM events; no annual accuracy/causal conclusion']),
    return result


def compare(check=False):
    result=build();path=DIRECTORY/'station_comparison.json'
    if check:
        if result!=evidence.read(path):raise ValueError('Station source/qualification/clock/pairing/score replay differs')
        print('Qualified station and exact-clock numerical comparison replay PASS',len(result['pairs']),flush=True);return
    save_new(path,result)
    original=DIRECTORY/'definitions/comparison-producer-v1.py'
    with original.open('xb') as f:f.write(Path(__file__).read_bytes())
    for name,rows in [('station_pairs.csv',[{k:v for k,v in r.items() if k!='reference'} for r in result['pairs']]),('station_daily.csv',result['daily']),('station_metrics.csv',result['metrics'])]:
        with (DIRECTORY/name).open('x',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');writer.writeheader();writer.writerows(rows)
    esc=lambda v:escape(str(v),quote=True)
    def table(rows):
        keys=list(rows[0]);return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(r[k])+'</td>' for k in keys)+'</tr>' for r in rows)+'</table>'
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>여러 계절의 기상예보 입력 검토</title><style>body{font:14px/1.7 system-ui;max-width:1200px;margin:36px auto}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:6px}details{margin:16px 0}</style><h1>여러 계절의 기상예보 입력 검토</h1>'
    html+='<p>2025년 매월15일을 수집 전에 고정했습니다. 예보 기준시각은 전날06UTC, 입력 마감은 대상일00KST입니다. 원래 예보의 파일 시각·유효시각·변수·단위·격자를 확인했습니다. PM2.5 예측 모델을 새로 학습하거나 채택한 결과가 아닙니다.</p>'
    html+='<p>서울 참조점에서 가장 가까운1도 격자는 약48km,0.25도 격자는 약8km 떨어져 있습니다. 지점 보고와의 차이에 이 공간 대용값 및 바람 높이·시간 평균 차이가 포함됩니다. 같은 시각끼리 비교하고, 미래 지상 관측은 검증 정답으로만 사용합니다.</p><h2>기상예보와 지점 보고의 차이</h2><p>기온은°C, 풍속은m/s입니다. 과거 단일 급상승일의 실패를 보고 날짜를 고른 표가 아닙니다. 표본은12일로 제한돼 연간 성능 인증이나 신뢰구간 보장을 하지 않습니다.</p>'+table(result['metrics'])
    html+='<h2>날짜별9표본 하루 근사</h2><p>관측9개가 모두 적격일 때만 같은 사다리꼴 적분을 적용합니다. 일부 자료가 없으면 보간하거나0으로 채우지 않습니다.</p>'+table(result['daily'])
    html+='<h2>미확보·해석 한계</h2><ul>'+''.join('<li>'+esc(x)+'</li>' for x in result['limitations'])+'</ul><p>이 비교에 관측 혼합높이·강수는 연결하지 않았습니다. PM·가스의 당시 공개 시각도 별도 검증 대상입니다.</p><details><summary>원래 표본과 품질 판단</summary>'+table([{k:v for k,v in r.items() if k!='reference'} for r in result['pairs']])+'</details>'
    with (DIRECTORY/'review.html').open('x',encoding='utf-8',newline='\n') as f:f.write(html)
    print(json.dumps(result['metrics'],ensure_ascii=False,indent=2),flush=True)


def seal(replay_log):
    log=Path(replay_log).read_text(encoding='utf-8-sig')
    if len(re.findall(r'Full raw GRIB clock/unit/grid/value and daily integration replay PASS 60',log))!=12 or 'Traceback' in log:
        raise ValueError('Require successful full decoder replay for all12 cases')
    compare(check=True);audit=evidence.audit(DIRECTORY)
    receipt=dict(version='gfs_seasonal_inputs_v1',audit=audit,files={p.relative_to(DIRECTORY).as_posix():evidence.digest(p) for p in DIRECTORY.rglob('*') if p.is_file()},
        raw_payloads_versioned=False,raw_payload_restore='Registered exact byte ranges + originalETag and payloadSHA256; preserve original successful receipts',
        decoder_replay=dict(command=['tmp/planning/gfs72/env/Scripts/python.exe','scripts/research/collect_gfs_seasonal_inputs.py','decode-check'],log_sha256=evidence.digest(replay_log),successful_cases=12,physical_value_samples=720),
        auditor_sha256=evidence.digest(ROOT/'clicomap/research_validation/gfs_seasonal_inputs.py'),pairing_sha256=evidence.digest(ROOT/'clicomap/research_validation/gfs_station_pairs.py'),
        producer_sha256=evidence.digest(Path(__file__)),no_model_fit=True,no_model_promotion=True,pm_prediction_skill_evaluated=False)
    save_new(DIRECTORY/'collection.json',receipt)
    print('Sealed720 archived forecast fields and240 qualified-reference pairing attempts; noPMmodel promotion',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['compare','check','seal','verify']);parser.add_argument('--replay-log');args=parser.parse_args()
    if args.stage=='compare':compare()
    elif args.stage=='check':compare(check=True)
    elif args.stage=='seal':seal(args.replay_log)
    else:print(json.dumps(evidence.load(DIRECTORY),ensure_ascii=False,indent=2))
