"""Freeze prior-year intake without replacing the two-month archive or acquisition dates."""
from pathlib import Path
import argparse,json,sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.data_access.pm_clock_history import FOLDER,DATASETS,HTTP_SOURCES,DEPENDENCIES,GUIDELINE_SHA,IDENTITY_POLICY,ADDITIONAL_HOUR_EVIDENCE,ACQUISITION_NOTE,PUBLICATION_NOTE
from clicomap.data_access.replay_predictions import digest
from collect_pm_clock_sources import save,json_bytes


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--intake',type=Path,required=True);args=parser.parse_args()
    target=ROOT/FOLDER/'source_manifest.json'
    if target.exists():
        old=json.loads(target.read_text('utf-8'))
        for s in old['sources']+old['dependencies']:
            p=ROOT/s['path']
            if digest(p)!=s['sha256'] or p.stat().st_size!=s['bytes']:raise ValueError('동결 추가 PM 묶음이 불완전합니다.')
        print('기존 추가 PM 묶음을 검증했습니다. 수집 시각·원문을 덮어쓰지 않았습니다.');return
    sources=[]
    for key,known in DATASETS.items():
        p=ROOT/known['path']
        if digest(p)!=known['sha256'] or p.stat().st_size!=known['bytes']:raise ValueError('기존 PM 바이트 버전이 다릅니다.')
        sources.append(dict(id=key,**known,acquisition='preexisting_local_archive',request=None,retrieved_at=None))
    for key,(relative,url) in HTTP_SOURCES.items():
        p=args.intake/relative.name;receipt=json.loads(p.with_name(p.name+'.source.json').read_text('utf-8-sig'))
        if receipt['url']!=url or receipt['method']!='GET' or receipt['status']!=200 or digest(p)!=receipt['sha256'] or p.stat().st_size!=receipt['bytes']:
            raise ValueError('실제 수집한 주소·시각 원문과 수집 기록이 다릅니다.')
        if key=='guideline_2022' and receipt['sha256']!=GUIDELINE_SHA:raise ValueError('검토한 지침 PDF 버전이 다릅니다.')
        save(ROOT/relative,p.read_bytes())
        s={k:receipt.get(k) for k in ('url','method','status','final_url','retrieved_at','content_type','bytes','sha256')}
        s.update(id=key,path=relative.as_posix(),acquisition='actual_http_download');sources.append(s)
        save((ROOT/relative).with_name(relative.name+'.source.json'),json_bytes(s))
    dependencies=[dict(id=k,path=p.as_posix(),bytes=(ROOT/p).stat().st_size,sha256=digest(ROOT/p)) for k,p in DEPENDENCIES.items()]
    manifest=dict(version=1,hourly_data_new_download=False,sources=sources,dependencies=dependencies,
        identity_policy=IDENTITY_POLICY,additional_hour_evidence=ADDITIONAL_HOUR_EVIDENCE,acquisition_note=ACQUISITION_NOTE,publication_note=PUBLICATION_NOTE)
    save(target,json_bytes(manifest));print(json.dumps(dict(sources=len(sources),dependencies=len(dependencies)),ensure_ascii=False))


if __name__=='__main__':main()
