"""Compare the saved scope, package, and stated conditions of forecast analyses."""

import re

from .worked_model import EquationValue


SUPPORTED = ('forecast','forecast_review')
NOTE = ('보관 파일 지문은 저장된 자료의 일치를 확인합니다. 실제 예보 발표 시각과 당시 실행에 사용한 입력 버전은 별도 원장이 필요합니다.')
OPERATORS = {'gt':'초과','ge':'이상','lt':'미만','le':'이하'}


def _criterion(value):
    threshold=value.get('threshold')
    return [threshold,OPERATORS[value['operator']]] if threshold is not None and value.get('operator') in OPERATORS else None


def _profile(result):
    doc=result['document']
    point=result['kind']=='forecast'
    start,end=[doc['target_date']]*2 if point else (doc['start'],doc['end'])
    lineage=doc.get('lineage',{})
    files=doc.get('source_files') if point else lineage.get('source_hashes')
    files=files if files and all(isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value) for value in files.values()) else {}
    focus=doc.get('focus',{})
    decision=doc.get('decision',{})
    purpose=doc.get('display_intent','point' if point else 'accuracy')
    active=decision if purpose in ('decision','policy_replay') else focus
    replay=doc.get('policy_replay',{}).get('request',{})
    clock=doc.get('input_clock',{}).get('horizon')
    method=focus.get('reference') or ('하루 앞 중심·구간' if point else '보관 방식 전체')
    observed={(doc['region'],start):doc['forecast']['observed']} if point else {
        (row['region'],row['date']):row['observed'] for row in doc['daily']
    }
    settings={
        '분석 방식':purpose,
        '비교 모형':method,
        '관측 입력 마감':[1,2] if purpose=='clock_accuracy' else (1 if point else clock),
        '채점 표본 조건':focus.get('subset'),
        '측정 지표':focus.get('measure'),
        '경보 방식':[decision.get('rule'),decision.get('event')] if purpose in ('decision','policy_replay') else None,
        '농도 기준':_criterion(active),
        '별도 채점 기준':_criterion(focus) if purpose in ('decision','policy_replay') and _criterion(focus)!=_criterion(decision) else None,
        '대응 일정 입력':replay or None,
        '비교 모형 두 가지':doc.get('paired_uncertainty',{}).get('pair'),
    }
    return dict(kind=result['kind'],region=doc['region'],region_name=doc['region_name'],start=start,end=end,
                version=lineage.get('version',doc['version']),contract=doc['version'],files=files,observed=observed,
                settings=settings)


def _scope_matches(profile,request):
    region=request.get('region',{}).get('code')
    year=request.get('year')
    return bool((not region or profile['region']==region) and
                (not year or profile['start'][:4]==profile['end'][:4]==str(year)))


def compare(base,alternative,request=None):
    request=request or {}
    first,second=(_profile(record) for record in (base,alternative))
    common=set(first['observed']) & set(second['observed'])
    shared=sum(first['observed'][key] is not None and first['observed'][key]==second['observed'][key] for key in common)
    filenames=sorted(set(first['files']) | set(second['files']))
    identical=[name for name in filenames if first['files'].get(name) and first['files'].get(name)==second['files'].get(name)]
    same_package=bool(filenames and len(identical)==len(filenames) and first['version']==second['version'])
    same_scope=all(first[key]==second[key] for key in ('kind','region','start','end'))
    matches_request=all(_scope_matches(record,request) for record in (first,second))
    changes=[key for key,value in first['settings'].items() if value!=second['settings'][key]]
    comparable=bool(same_scope and same_package and matches_request and first['contract']==second['contract']
                    and shared>0 and shared==len(first['observed'])==len(second['observed']))
    thresholds=[record['settings']['농도 기준'] for record in (first,second)]
    threshold_match=(thresholds==request['thresholds']) if 'thresholds' in request else None
    threshold_only=bool(comparable and changes==['농도 기준'] and all(thresholds))
    # Current public archives carry no verified operational timestamp or actual-time input version.
    return dict(records=[{key:value for key,value in record.items() if key!='observed'} for record in (first,second)],
                common=len(common), common_dates=len({day for _,day in common}), shared=shared,
                files=len(filenames), matched_files=len(identical), same_package=same_package,
                comparable=comparable, same_scope=same_scope, matches_request=matches_request, changes=changes, strict=bool(request.get('strict')),
                strict_matches=0,threshold_only=threshold_only,threshold_match=threshold_match,has_thresholds='thresholds' in request)


def _text(value):
    if value is None:
        return '조건 없음'
    if isinstance(value,list) and len(value)==2 and isinstance(value[0],(int,float)) and value[1] in OPERATORS.values():
        return f'{value[0]:g} µg/m³ {value[1]}'
    if isinstance(value,dict):
        return '세부 운영 조건 '+('있음' if value else '없음')
    if isinstance(value,list):
        return ' / '.join(map(str,value))
    return str(value)


def summary(report):
    if not report['matches_request']:
        return '선택한 기록에 요청 지역 또는 평가 연도와 다른 분석이 있습니다.'
    if report['strict']:
        identity=(f"공통 대상일 {report['common_dates']}개" if report['common_dates']==report['common']
                  else f"공통 대상일 {report['common_dates']}일({report['common']}개 지역·일)")
        return (f"{identity} 중 발표 시각과 실제 입력 버전을 모두 확인한 사례는 없습니다. "
                '이 조건의 점수 비교를 보류합니다.')
    if report['has_thresholds'] and report['threshold_only'] and report['threshold_match']:
        return '요청한 농도 기준만 달라졌습니다. 지역·기간·공통 관측과 보관 자료가 일치하고, 바뀐 기준으로 산출한 지표는 각각 표시합니다.'
    if report['has_thresholds'] and not (report['threshold_only'] and report['threshold_match']):
        return '선택한 두 기록에서 요청한 농도 기준만 달라졌다고 확인할 수 없습니다. 표에서 실제 조건을 대조해 주세요.'
    if report['comparable'] and report['changes']:
        return '공통 대상과 보관 자료가 일치합니다. 계산 조건이 다른 지표는 각각 표시합니다.'
    if report['comparable']:
        return '공통 대상·보관 자료·계산 조건이 일치합니다. 같은 정의로 저장된 지표를 대조할 수 있습니다.'
    return '같은 모집단·자료로 계산했는지 확인할 수 없는 항목이 있어 각 기록의 범위와 근거를 표시합니다.'


def evidence_rows(report):
    first,second=report['records']
    def row(name,a,b,status):
        return {'항목':name,'기준':a,'대안':b,'판정':status}
    same=lambda a,b:'일치' if a==b else '다름'
    window=lambda r:f"{r['start']}~{r['end']}" if r['start']!=r['end'] else r['start']
    return [
        row('지역 · 평가일',first['region_name']+' · '+window(first),second['region_name']+' · '+window(second),
            '일치' if report['same_scope'] else '범위 또는 분석 종류 다름'),
        row('보관 자료 버전',first['version'],second['version'],same(first['version'],second['version'])),
        row('보관 파일 지문',f"{len(first['files'])}개",f"{len(second['files'])}개",
            f"{report['matched_files']}/{report['files']}개 일치" if report['files'] else '미확인'),
        row('실제 예보 발표 시각','원장 없음','원장 없음','미확인'),
        row('당시 사용한 입력 버전','실행 원장 없음','실행 원장 없음','미확인'),
    ]


def setting_rows(report):
    first,second=(record['settings'] for record in report['records'])
    return [{'조건':key,'기준':_text(value),'대안':_text(second[key]),'판정':'변경' if key in report['changes'] else '일치'}
            for key,value in first.items() if value is not None or second[key] is not None]


def columns(report):
    first,second=report['records']
    inputs=[EquationValue('기준·대안 지역',first['region_name']+' / '+second['region_name']),
            EquationValue('기준 평가 기간',first['start']+'~'+first['end']),
            EquationValue('대안 평가 기간',second['start']+'~'+second['end']),
            EquationValue('당시 발표·입력 원장','두 기록 모두 미연결')]
    cutoff_first,cutoff_second=(record['settings']['농도 기준'] for record in (first,second))
    if cutoff_first or cutoff_second:
        inputs.insert(3,EquationValue('기준 → 대안의 농도 조건',_text(cutoff_first)+' → '+_text(cutoff_second)))
    math=[EquationValue('지문이 같은 보관 파일',f"{report['matched_files']} ÷ {report['files']}개" if report['files'] else '파일 지문 미확보'),
          EquationValue('공통 평가 관측',f"동일한 관측 {report['shared']} / 공통 지역·일 {report['common']}개"),
          EquationValue('실제 발표·입력 버전 동시 확인',f"{report['strict_matches']} / 공통 지역·일 {report['common']}개")]
    outputs=[EquationValue('보관 자료 일치','확인' if report['same_package'] else '일치 조건 미충족'),
             EquationValue('자료 시점 일치로 비교 가능',f"{report['strict_matches']}개 · 실제 원장 미확보"),
             EquationValue('달라진 계산 조건',' · '.join(report['changes']) or '없음')]
    return inputs,math,outputs
