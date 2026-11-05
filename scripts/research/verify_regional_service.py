"""Independent original-ledger oracle, separate from product scoring helpers."""
from functools import lru_cache
import json
from pathlib import Path
import sys

import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.report_regional_pm import independent_scores
from scripts.research.audit_regional_service import digest


@lru_cache(maxsize=1)
def original():
    source=ROOT/'data/regional_pm/2026-11-05'
    manifest=json.loads((source/'release-manifest.json').read_text(encoding='utf-8'))
    for name,expected in manifest['files'].items():assert digest(source/name)==expected,name+' changed'
    return pd.read_parquet(source/'paired-forecasts.parquet').replace({'model':{'hgb_pm':'boosted_pm'}})


def compare(value,threshold,operator):
    return {'gt':lambda:value>threshold,'ge':lambda:value>=threshold,'lt':lambda:value<threshold,'le':lambda:value<=threshold}[operator]()


def selected(row,focus):
    if focus['subset']=='all':return True
    threshold=row['training_p80'] if focus['subset']=='P80' else focus['threshold']
    actual=compare(row['observed'],threshold,focus['operator'])
    return actual and (focus['subset']!='onset' or not compare(row['previous'],threshold,focus['operator']))


def verify_result(result):
    d=result['document'];assert d['version']=='question_forecast_review_v4'
    frame=original();frame=frame.loc[frame.date.between(d['start'],d['end'])]
    if d['region']!='SIX_CASES':frame=frame.loc[frame.region.eq(d['region'])]
    assert len(frame)==len(d['daily']) and not frame.empty
    source={(r.region,r.date.date().isoformat(),r.horizon,r.model):r._asdict() for r in frame.itertuples()}
    maximum=0.
    def same(a,b):
        nonlocal maximum
        if a is None or b is None:assert a is b;return
        if isinstance(a,(int,float)) and isinstance(b,(int,float)):
            error=abs(a-b);maximum=max(maximum,error);assert error<1e-8,(a,b)
        else:assert a==b,(a,b)
    for row in d['daily']:
        key=(row['region'],row['date'],row['horizon'],row['model']);raw=source[key]
        for field in ('observed','previous','training_p80','predicted','lower','upper'):same(row[field],raw[field])
        same(row['latest_observation_date'],str((raw['date']-pd.Timedelta(days=row['horizon'])).date()))
        same(row['selected'],selected(raw,d['focus']))
        threshold=raw['training_p80'] if d['decision']['event']=='P80' else d['decision']['threshold']
        truth=compare(raw['observed'],threshold,d['decision']['operator'])
        same(row['event'],truth)
        same(row['onset'],truth and not compare(raw['previous'],threshold,d['decision']['operator']))
        for rule,field in [('point','predicted'),('upper','upper'),('lower','lower')]:same(row['alert_'+rule],compare(raw[field],threshold,d['decision']['operator']))
    for stat in d['clock_scores']+d['scores']:
        part=frame.loc[frame.model.eq(stat['model']) & frame.horizon.eq(stat['horizon'])]
        records=part.to_dict('records')
        if stat['subset']=='requested':take=[selected(r,d['focus']) for r in records]
        elif stat['subset']=='all':take=[True]*len(records)
        elif stat['subset']=='P80':take=[r['observed']>r['training_p80'] for r in records]
        elif stat['subset']=='35':take=[r['observed']>35 for r in records]
        elif stat['subset']=='onset35':take=[r['observed']>35 and r['previous']<=35 for r in records]
        else:raise AssertionError('Unknown subset')
        chosen=part.loc[take]
        for field,value in independent_scores(chosen).items():same(stat[field],value)
        if 'over_rate' in stat:same(stat['over_rate'],sum(r['predicted']>r['observed'] for r,t in zip(records,take) if t)/len(chosen) if len(chosen) else None)
    for alert in d['alerts']:
        rows=[r for r in d['daily'] if r['model']==alert['model'] and r['horizon']==alert['horizon']]
        tp=sum(r['event'] and r['alert_'+alert['rule']] for r in rows)
        fn=sum(r['event'] and not r['alert_'+alert['rule']] for r in rows)
        fp=sum(not r['event'] and r['alert_'+alert['rule']] for r in rows)
        tn=sum(not r['event'] and not r['alert_'+alert['rule']] for r in rows)
        for field,value in dict(n=len(rows),tp=tp,fn=fn,fp=fp,tn=tn,events=tp+fn,issued=tp+fp,
            recall=tp/(tp+fn) if tp+fn else None,precision=tp/(tp+fp) if tp+fp else None,
            onset_n=sum(r['onset'] for r in rows),onset_misses=sum(r['onset'] and not r['alert_'+alert['rule']] for r in rows)).items():same(alert[field],value)
    assert d['focus_scores']==[x for x in d['clock_scores'] if x['horizon']==d['input_clock']['horizon']]
    assert d['decision_selected']==next(x for x in d['alerts'] if x['horizon']==d['input_clock']['horizon'] and x['model']==d['focus']['reference'] and x['rule']==d['decision']['rule'])
    s=next(x for x in d['focus_scores'] if x['model']==d['focus']['reference'])
    baseline=next(x for x in d['clock_scores'] if x['horizon']==1 and x['model']==d['focus']['reference'])
    assert d['reference_comparison']['selected']==s and d['reference_comparison']['baseline']==baseline
    for field,value in d['reference_comparison']['difference'].items():same(value,s[field]-baseline[field] if s[field] is not None else None)
    if d['display_intent']=='decision':
        a=d['decision_selected'];expected=[a['onset_misses'] if d['focus']['subset']=='onset' else a['fn'],a['fp'],100*a['precision'] if a['precision'] is not None else None]
    elif d['display_intent']=='compute_cost':
        source_dir=ROOT/'data/regional_pm/2026-11-05';h=d['input_clock']['horizon'];model=d['focus']['reference']
        if model=='timestral_pm':cost=json.loads((source_dir/'inference.json').read_text(encoding='utf-8'))['times'][str(h)]['cost']
        else:cost=next(x for x in json.loads((source_dir/'cost-cheap.json').read_text(encoding='utf-8'))['records'] if x['horizon']==h and x['model']==('hgb_pm' if model=='boosted_pm' else model))
        expected=[cost['single_median_ms'],cost['batch_median_ms'],s['mae']]
    elif not s['n']:expected=[0,None,None]
    elif d['focus']['measure']=='coverage':expected=[s['n'],100*s['coverage'],s['width']]
    elif d['focus']['measure']=='range':expected=[s['n'],s['width'],s['interval_score']]
    elif d['focus']['measure'] in ('underprediction','overprediction','bias'):
        third=s['hits'] if d['focus']['subset']!='all' else 100*s['over_rate'] if d['focus']['measure']=='overprediction' else 100*s['under_rate']
        expected=[s['n'],s['bias'],third]
    else:expected=[s['n'],s['mae'],100*s['coverage']]
    for m,value in zip(result['metrics'],expected):same(m['value'],value)
    return dict(daily_rows=len(d['daily']),subset_scores=len(d['clock_scores'])+len(d['scores']),alert_scores=len(d['alerts']),maximum_difference=maximum)


def raster_size(path):
    """Read PNG/JPEG dimensions by signature; screenshot extension is not a type."""
    import struct
    raw=Path(path).read_bytes()
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):return struct.unpack('>II',raw[16:24])
    if not raw.startswith(b'\xff\xd8'):raise ValueError('Unknown screenshot encoding')
    i=2
    while i<len(raw):
        if raw[i]!=255:raise ValueError('Invalid JPEG segment')
        while raw[i]==255:i+=1
        marker=raw[i];i+=1
        if marker in (0xd8,0xd9):continue
        length=int.from_bytes(raw[i:i+2],'big')
        if marker in (0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf):
            height,width=struct.unpack('>HH',raw[i+3:i+7]);return width,height
        i+=length
    raise ValueError('JPEG size marker absent')


def verify_ui():
    directory=ROOT/'data/regional_forecast_service/2026-11-05'
    manifest=json.loads((directory/'ui-manifest.json').read_text(encoding='utf-8'))
    assert digest(directory/'release-manifest.json')==manifest['base_release_sha256']
    for name,expected in manifest['files'].items():assert digest(directory/name)==expected,name+' changed'
    review=json.loads((directory/'ui-review.json').read_text(encoding='utf-8'))
    certified=json.loads((directory/'certified.json').read_text(encoding='utf-8'))
    assert review['product_sha256']==certified['product_sha256']
    for name,dimensions in review['screenshots'].items():
        assert raster_size(directory/name)==(dimensions['width'],dimensions['height'])
    assert raster_size(directory/'decision-point.png')==(1280,720)
    assert raster_size(directory/'decision-upper.png')==(937,720)
    assert review['desktop_measurement_observed_at_point_capture']==dict(width=1280,height=720,documentHeight=720)
    assert review['later_viewport_measurement']['page']['width']==435 and review['narrow_limit']
    result=json.loads((directory/'native-download.json').read_text(encoding='utf-8'))
    from clicomap.reporting.forecast_review import validate_result
    validate_result(result);trace=verify_result(result);d=result['document']
    assert d['region']=='26440' and (d['start'],d['end'])==('2026-03-01','2026-03-31')
    assert d['decision']['threshold']==40 and d['decision']['operator']=='ge' and d['decision']['rule']=='upper'
    assert (d['decision_selected']['fn'],d['decision_selected']['fp'])==(2,5)
    return dict(native_download_bytes=(directory/'native-download.json').stat().st_size,wide_point_screenshot_verified=True,
        narrow_layout_incomplete=True,native_numeric_trace=trace)
