"""A site-scoped evidence review with a separately authorized public benchmark."""

from copy import deepcopy
from math import isfinite

from clicomap.data_access.industrial_installation import load_reference
from clicomap.planning.documents import fingerprint
from clicomap.planning.industrial_installation_reference import benchmark

from .worked_model import EquationValue, _matched, _n


KIND = 'industry_provenance'
EVIDENCE = '입력과 근거'
RESULTS = '가동시간 비교'
LINKED = '원자료 링크가 있는 값'
METHOD = '같은 설치비·사용기간·시간당 감축 조건에서 가동시간만 바꿉니다. 절대 감축량은 선택한 공개 표본으로 환산합니다.'
LOCAL = (
    dict(title='광산구 대기배출업소 등록 현황',url='https://www.data.go.kr/data/15032227/fileData.do',
         use='2026-04-27 기준 등록 업소의 주소·종별·등록일 확인용. 이 자료 설명에서 설비 교체 전후의 감축 확인 불가.'),
    dict(title='광주광역시 2023년 하남산단 포함 방지시설 모집 공고',
         url='https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000090572',
         use='설치·IoT 지원 모집 범위 확인용. 선정 사업장의 지출과 성능 실적은 별도 근거가 필요.'),
)
LIMITS = [
    '사업장을 특정할 전후 배출구 농도·유량과 실제 가동기록은 미연결입니다. 공고와 등록현황은 사업장 감축을 측정한 원장이 아닙니다.',
    '연간 시간이 달라져도 설비·공정·총설치비·시간당 감축이 같다고 가정합니다. 필터 마모, 부하 변동, 유지관리비는 포함하지 않습니다.',
    '총먼지는 PM10·PM2.5와 구분합니다. 지역 농도·건강 변화를 계산하려면 입경별 자료와 별도 대기모의가 필요합니다.',
]


def build(fields,question):
    from . import industrial_load

    if fields.get('mode')==industrial_load.MODE:
        return industrial_load.build(fields,question)
    case=load_reference()
    place=fields.get('region',{})
    facility=next((row for row in case['facilities'] if row['name']==fields.get('facility')),None)
    species=fields.get('species','TSP')
    start,end=(fields.get(key) for key in ('old_hours','new_hours'))
    total,years=(fields.get(key) for key in ('cost','years'))
    annual=fields.get('annual') is True
    use_mean=fields.get('average') is True
    use_reference=fields.get('reference') is True
    public=case['source']
    inputs=[]; metrics=[]; results=[]; evidence=[]; projected=None

    def item(label,value,unit,basis,source='',*,use=''):
        row=dict(label=label,value=value,unit=unit,basis=basis,source=source)
        inputs.append(row)
        evidence.append({'항목':label,'값':f'{_n(value) if type(value) in (float,int) else value} {unit}'.strip(),
                         '구분':basis,'출처·용도':use or source,'원자료':source if source.startswith('https://') else ''})

    def metric(label,value,unit,basis):
        metrics.append(dict(label=label,value=value,unit=unit,basis=basis))

    if place:
        item('대상 지역',place['name'],'','사용자 지정',use='개별 사업장 확인 범위')
    if facility:
        item('비교 시설',facility['name'],'','사용자 선택',use='공개 표본 기술 유형')
    item('요청 물질',species,'','사용자 지정' if 'species' in fields else '총먼지 검토 범위',
         use='입경별 환산에는 분율 실측 필요')
    for value,name in ((start,'기준'),(end,'변경')):
        if value is not None:
            if type(value) not in (int,float) or not isfinite(value) or not 0<value<=8760:
                raise ValueError('가동시간은 0 초과 8,760시간 이하로 확인해 주세요.')
            item(name+' 가동시간',value,'시간/년' if annual else '시간','사용자 입력',
                 use='가동 원장 미검증' if annual else '연간 기준은 추가 확인')
    if use_mean and facility:
        total=facility['mean_installation_krw']
    if total is not None:
        item('총설치비',total,'원','공개 표본 평균 · 대용' if use_mean else '사용자 입력',public if use_mean else '',
             use='표 4-11 설치비 매칭 건의 평균' if use_mean else '지원금·자부담을 합친 입력')
    if years is not None:
        item('평가기간',years,'년','사용자 입력',use='설치 이후 경과연수')
    local=LOCAL if place.get('code')=='29200' else ()
    for source in local:
        item(source['title'],'공개 자료 연결','','공개 · 현장 식별/사업 범위',source['url'],use=source['use'])
    item('공개 방지시설 연구','2021~2023년 설치·배출 연결 표본','','공개 연구',public,use='현장과 조건이 다른 경우 참고 비교')
    item('사업장 전후 물질별 농도·유량·가동기록','미확보','','현장 근거 필요',use='같은 설비와 측정 기준의 원장 연결')
    item('사업장 비용·점검기록','미확보','','현장 근거 필요',use='실제 지급·필터 교체·운영비 확인')
    source_hours=case['assumed_days_per_year']*case['assumed_hours_per_day']
    factor=facility['tonnes_per_billion'].get(species) if facility else None
    if factor is not None:
        item('공개 수명 감축 참고값',factor,'t / 총설치비 10억 원','보고서 추정 · 대용',public,
             use='표 4-14 · 물질별 한계 적용')
        item('보고서 기준 가동시간',source_hours,'시간/년','보고서 가정',public,use='표 4-13 산식 기준 · 247일 × 8시간')
        item('공개 평균 사용연수',facility['lifetime_years'],'년','교체 표본 추정 · 대용',public,use='표 4-13 · 평가 상한')
    if start is not None and end is not None:
        time_pct=(end-start)/start*100
        metric('가동시간 변화율',time_pct,'%','사용자 입력에서 산출')
        results.append({'항목':'가동시간','기준':_n(start),'변경':_n(end),'차이':_n(end-start),'단위':'시간/년' if annual else '시간'})
        delta=f'{time_pct:+,.2f}%'
        summary=f'가동시간 {start:,.0f} → {end:,.0f}시간은 {delta} 변화입니다.'
        if use_reference and annual and facility and total is not None and years is not None and factor is not None:
            a,b=(benchmark(case,facility,total,hours,years) for hours in (start,end))
            left,right=a['tonnes'][species],b['tonnes'][species]
            results.append({'항목':species+' 누적 참고 감축','기준':_n(left,4),'변경':_n(right,4),
                            '차이':_n(right-left,4),'단위':'t'})
            metric('기준 누적 참고 감축',left,'t','공개 비교시설로 환산')
            metric('변경 누적 참고 감축',right,'t','공개 비교시설로 환산')
            metric('가동시간 변경의 차이',right-left,'t','설치비·사용연수와 시간당 감축 고정')
            projected=dict(left=left,right=right,years=a['years_used'],cost=total,factor=factor,
                           reference_hours=source_hours,lifetime=facility['lifetime_years'])
            summary=(f'{species} 누적 참고 감축은 연 {start:,.0f} → {end:,.0f}시간에서 '
                     f'{left:,.2f} → {right:,.2f}t입니다({right-left:+,.2f}t). '
                     '공개 비교시설의 시간당 감축 조건을 적용했습니다.')
        else:
            summary+=' 시간당 감축이 일정하면 같은 비율로 변합니다. 현장 절대 감축량에는 배출 자료가 필요합니다.'
    else:
        summary=('현장 가동시간, 보고서의 공개 참고값, 지역 사업·등록 자료를 구분했습니다. '
                 '사업장을 확인할 전후 농도·유량과 가동기록은 아직 연결되지 않았습니다.')
    if facility and factor is None:
        summary+=f' 공개 표본에서 이 설비의 {species} 감축 계수는 확인되지 않았습니다.'
    sources=[dict(title='한국환경연구원 소규모 사업장 연구 · 표 4-11~4-14',url=public),*local]
    links=[row for row in evidence if row['원자료']]
    primary=LINKED if fields.get('linked') else RESULTS if results else EVIDENCE
    tables={RESULTS:results,EVIDENCE:evidence,LINKED:links}
    tables={name:tables[name] for name in (primary,*[name for name in tables if name!=primary])}
    response=dict(kind=KIND,title='집진기 가동조건과 자료 근거',summary=summary,inputs=inputs,metrics=metrics,rows=[],
                  tables=tables,limitations=LIMITS.copy(),
                  document=dict(method=METHOD,primary=primary,projection=projected,reference_requested=use_reference,
                                source_snapshot={'sources':sources},data_versions={'KEI 원문 지문':case['source_sha256']}),
                  adapter_request=dict(fields=deepcopy(fields),question=question))
    response['seal']=fingerprint(response)
    return response


def validate_result(result):
    request=result['adapter_request']
    if result!=build(request['fields'],request['question']):
        raise ValueError('집진기 근거 또는 계산 기록이 보관한 조건과 다릅니다.')


def columns(result):
    from . import industrial_load

    if result['document'].get('mode')==industrial_load.MODE:
        return industrial_load.columns(result)
    fields=result['adapter_request']['fields']
    start,end=(fields.get(key) for key in ('old_hours','new_hours'))
    projection=result['document']['projection']
    selected=[EquationValue('대상 지역',fields.get('region',{}).get('name','지역 확인 필요'))]
    if start is not None and end is not None:
        selected.append(EquationValue('사용자 가동시간',f'{_n(start)} → {_n(end)}시간'))
        pct=result['metrics'][0]['value']
        equations=[_matched('가동시간 변화율',f'({_n(end)} − {_n(start)}) ÷ {_n(start)} × 100',(end-start)/start*100,pct,'%')]
        outputs=[EquationValue('가동시간 변화율',f'{pct:+,.2f}%')]
    else:
        selected.append(EquationValue('현장 측정 근거','전후 농도 · 유량 · 가동 확인 필요'))
        return selected,[EquationValue('수치 계산 보류','측정 원장이나 사용자가 비교할 가동시간 필요')],[EquationValue('공개 근거','자료 범위만 확인')]
    if projection:
        p=projection
        selected.extend([EquationValue('공개 수명 감축',_n(p['factor'])+'t / 총설치비 10억 원'),
                         EquationValue('총설치비 · 같은 사용기간',f"{_n(p['cost'],0)}원 · {_n(p['years'])}년")])
        for hours,value,label in ((start,p['left'],'기준'),(end,p['right'],'변경')):
            amount=p['factor']*(p['cost']/1e9)*(hours/p['reference_hours'])*(p['years']/p['lifetime'])
            phrase=f"{_n(p['factor'])} × ({_n(p['cost'],0)} ÷ 10억) × ({_n(hours)} ÷ {_n(p['reference_hours'])}) × ({_n(p['years'])} ÷ {_n(p['lifetime'])})"
            equations.append(_matched(label+' 누적 감축',phrase,amount,value,'t',4))
            outputs.append(EquationValue(label+' 누적 참고 감축',_n(value,4)+'t'))
        outputs.append(EquationValue('변경의 차이',f"{p['right']-p['left']:+.4f}t"))
    else:
        outputs.append(EquationValue('절대 감축량','현장 배출 자료 또는 공개 참고 계산 조건 확인 필요'))
    return selected,equations,outputs
