"""Report outdoor concentration, classroom mass balance, and inhaled PM2.5 separately."""

from clicomap.planning.documents import fingerprint
from clicomap.planning.school_exposure import (
    ARMS, BREATH_SOURCE, INTERVALS, KIND, OBS_SOURCE, SCALARS, SCHOOL_STUDY, SERIES, assess,
)
from clicomap.planning.policy_workspace import _room
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


METHOD = '같은 시간대의 외기 농도에서 교실 물질수지를 계산한 뒤 재실 시간과 호흡률을 곱합니다.'
ALIGN = '같은 날짜·시간대와 평균 구간을 맞춥니다. 교실 기기가 느리면 기록 시각에 차이만큼 더하고, 공통 구간만 대조합니다.'
SOURCES = [
    dict(title='서울 초등학교 두 곳의 교실·외기 동시 관측',url=OBS_SOURCE),
    dict(title='서울 교실 PM의 실측·운전 조건별 물질수지 연구',url=SCHOOL_STUDY),
    dict(title='Yoon 외 · 국내 아동 활동별 호흡률 · 표 3',url=BREATH_SOURCE),
]


def _row(name,value,unit,formula,basis):
    return dict(label=name,value=value,unit=unit,expression=f'{formula} = {n(value)} {unit}',basis=basis)


def _comparison(paths):
    baseline=paths['baseline']
    if not baseline['hours']:
        return [_row('입력 구간의 재실 시간',0,'시간','선택된 재실 구간 없음','방학·비재실 제외')]
    dose=baseline['dose'] is not None
    key,unit,label=('dose','µg/인','흡입량') if dose else ('mean','µg/m³','교실 평균')
    base=baseline[key]
    reference='같은 재실 구간의 기준 − 각 대안 · 양수는 감소, 음수는 증가'
    rows=[_row(f'{ARMS[arm]} {label} 순감소',base-paths[arm][key],unit,f"{n(base)} − {n(paths[arm][key])}",reference)
          for arm in ('traffic','ventilation','combined')]
    residue=rows[2]['value']-rows[0]['value']-rows[1]['value']
    rows.append(_row('공동 시행 상호작용',residue,unit,
                     ' − '.join(n(r['value']) if r['value']>=0 else f"({n(r['value'])})" for r in rows),
                     '공동 감소 − 차량 단독 감소 − 환기 단독 감소'))
    return rows


def _flow(work,fields):
    data=work['paths']['combined']
    first=next((x for x in data['rows'] if x['occupied']),data['rows'][0])
    forcing=first['forcing']
    step=fields['step']
    retained=_room(1,0,first['loss'],step)['mean']
    added=_room(0,1,first['loss'],step)['mean']
    rows=[_row('외기 입자 유입률',forcing['outdoor'],'µg/m³/h',
               f"{n(first['penetration'])} × {n(first['air'])} × {n(first['outside'])}",
               f"공동 시행의 구간 {first['interval']} · 통과율 × 외기교환율 × 외기 농도"),
          _row('구간 평균 교실 PM2.5',first['mean'],'µg/m³',
               f"{n(first['start'])} × {retained:.9g} + {n(sum(forcing.values()))} × {added:.9g}",
               '시작 농도 × 평균 잔류계수 + 시간당 유입률 × 평균 축적계수')]
    if work['breath'] is not None and first['occupied']:
        breath=work['breath']
        rows.append(_row('한 학생의 구간 흡입량',first['mean']*step*breath,'µg/인',
                         f"{n(first['mean'])} × {n(step)} × {n(breath)}",
                         '평균 교실 PM2.5 × 재실 시간 × 학생 호흡률'))
    return rows


def _observation(work,fields):
    aligned=work['aligned']
    count=len(aligned)
    if not count:
        return []
    return [
        _row('관측 짝 수',count,'구간',f"길이 {len(fields['obs_out'])}·{len(fields['obs_in'])}, 교실 시각 {fields['clock_shift']:+g}분",
             '보정 뒤 동일 시간대가 남은 구간'),
        *(_row(label,sum(r[key] for r in aligned)/count,'µg/m³',
               f"{n(sum(r[key] for r in aligned))} ÷ {count}",'일치한 구간의 관측 평균')
          for key,label in (('outside','외기 관측 평균'),('inside','교실 관측 평균'))),
    ]


def _display_sequence(values):
    head=', '.join(n(value) for value in values[:5])
    return head+(f' … ({len(values)}개 구간)' if len(values)>5 else '')


def build(fields,question,pending):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work=assess(fields)
    paths=work['paths']
    mode=fields.get('mode','compare')
    tables={}
    rows=[]
    summary=ALIGN if mode=='timing' else METHOD
    if mode=='timing':
        rows=_observation(work,fields)
        if work['aligned']:
            tables['시각을 맞춘 교실·외기 관측']=[
                {'경과 시간(h)':r['hour'],'외기 PM2.5(µg/m³)':r['outside'],'교실 PM2.5(µg/m³)':r['inside']}
                for r in work['aligned']]
    if paths and mode!='timing':
        comparison=_comparison(paths)
        path_rows=_flow(work,fields)
        rows=path_rows+comparison if mode=='trace' else comparison[:3]+comparison[3:]+path_rows
        tables['대안별 학생 노출']=[
            {'대안':ARMS[key],'재실 시간(h)':p['hours'],'재실 평균 PM2.5(µg/m³)':p['mean'],
             '재실 노출 적분(µg·h/m³)':p['integral'],'학생 흡입량(µg/인)':p['dose']}
            for key,p in paths.items()]
        tables['구간별 외기·환기·교실']=[
            {'대안':ARMS[key],'구간':r['interval'],'외기 PM2.5(µg/m³)':r['outside'],'창문':'개방' if r['open'] else '기존',
             '외기교환(회/h)':r['air'],'입자 통과율(%)':100*r['penetration'],'제거율(1/h)':r['loss'],
             '교실 시작 농도':r['start'],'교실 평균 농도':r['mean'],'교실 마지막 농도':r['end'],'재실':r['occupied']}
            for key,p in paths.items() for r in p['rows']]
    if rows:
        tables['숫자를 대입한 식']=[{'항목':r['label'],'대입식':r['expression'],'기준':r['basis']} for r in rows]
    if mode=='timing' or fields.get('public_case'):
        tables['서울 두 학교의 공개 관측 · 2019년 3월']=[
            {'학교(논문 표기)':name,'외기 수업시간 PM2.5':outside,'교실 수업시간 PM2.5':inside,'청정기 CADR(m³/min)':cadr}
            for name,outside,inside,cadr in (('S','두 학교 46.6~46.8µg/m³',15.4,15.9),('W','두 학교 46.6~46.8µg/m³',6.8,17.9))]
    if rows:
        if rows[0]['label'].endswith('순감소'):
            summary=' · '.join(f"{r['label'].removesuffix(' 순감소')} {n(abs(r['value']))}{r['unit']} "
                               f"{'감소' if r['value']>0 else '증가' if r['value']<0 else '변화 없음'}" for r in rows[:3])
        else:
            summary=' · '.join(f"{r['label']} {n(r['value'])}{r['unit']}" for r in rows[:3])
    if mode!='timing' and fields.get('exclude_vacation'):
        summary+=' 방학 구간은 학생 노출에서 제외하고 관측과 교실 농도 계산은 유지합니다.'
    if fields.get('rule') and mode!='timing':
        suffix='개선안은 같은 판정용 외기 농도가 기준을 만족할 때만 개방합니다.'
        if paths: suffix+=f" 개방 {work['open_count']}/{len(fields['base_out'])}구간."
        summary+=' '+suffix
    parameters=[]
    if 'place' in fields:
        parameters.append(_input('대상 지역',fields['place'],'','사용자 지정'))
    specs={**{key:(label,unit) for key,(label,unit,*_) in SCALARS.items()},
           **{key:(label,'µg/m³') for key,label in SERIES.items()},
           **{key:(label,'') for key,label in INTERVALS.items()}}
    for key,(label,unit) in specs.items():
        relevant=(key in ('step','clock_shift','obs_out','obs_in') if mode=='timing'
                  else key not in ('clock_shift','obs_out','obs_in') and (key not in ('trigger','threshold') or fields.get('rule')))
        if key in fields and relevant:
            value=fields[key]
            parameters.append(_input(label,_display_sequence(value) if isinstance(value,list) else value,unit,
                                     '사용자가 지정한 관측 또는 시나리오 입력'))
    if mode!='timing' and (ref:=work['reference']):
        parameters.append(_input('학생 호흡률',work['breath'],'m³/h',
                                 f"국내 표 3 · 만 {ref['age']}세 {ref['activity']}, 남녀 평균의 동등 가중",BREATH_SOURCE))
    if mode!='timing' and paths and 'occupied' not in fields and 'vacation' not in fields:
        parameters.append(_input('재실 범위','입력 시간 구간 전체','','기본 가정 · 재실 구간을 입력하면 변경'))
    if mode!='timing' and paths and not fields.get('rule'):
        parameters.append(_input('창문 운영','개선안의 전 구간 개방','','기본 가정 · 개방 규칙 입력 시 변경'))
    if mode!='timing' and fields.get('rule') and 'threshold' in fields:
        boundary='기준 이하' if fields.get('inclusive') else '기준 미만'
        parameters.append(_input('창문 운영',boundary,'','사용자 개방 규칙 · 범위를 생략하면 미만'))
    notes=[
        '직접 배출 질량(kg)을 교실 농도로 자동 환산하지 않습니다. 같은 위치·시간대의 정책 전후 외기 농도 또는 지역 모의가 필요합니다.',
        '같은 기간 기준·차량만·환기만·공동 시행을 각각 푸는 비교입니다. 같은 초기 농도와 공통 청정장치, 동일 재실·호흡 조건을 적용합니다.',
        '방학·비재실에도 직전 구간 농도가 다음 구간으로 이어집니다. 교실 흡입 질량은 재실 구간만 합합니다. 통학 중 노출, 인체 침착량과 질병 효과는 별도입니다.',
        '개방 규칙에는 창문 조작 전에 알 수 있는 관측 또는 예보를 넣습니다. 관측 시각 오프셋은 기기 메타데이터의 값을 사용합니다.',
        '공개 연구는 다른 서울 학교의 당시 교실 관측입니다. 노원구 새 사업의 외기 변화나 환기 효과에 대입할 기본값이 아닙니다.',
    ]
    metrics=[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in rows[:3]]
    document=dict(work=work,pending=pending,method=summary,scope_pending=not metrics,source_snapshot=dict(sources=SOURCES))
    return _envelope(KIND,'학교 앞 차량·교실 환기와 학생 흡입량',summary,metrics,rows,parameters,document,notes,
                     adapter_request=dict(fields=fields,question=question,pending=pending),tables=tables)


def validate_result(result):
    if result['seal']!=fingerprint({k:v for k,v in result.items() if k!='seal'}) or result['seal']!=build(**result['adapter_request'])['seal']:
        raise ValueError('학교 노출의 조건과 결과가 일치하지 않습니다.')
    return result


def columns(result):
    inputs={x['label']:x for x in result['inputs']}
    def group(title,names):
        values=[]
        for name in names:
            if name not in inputs:
                continue
            item=inputs[name]
            value=n(item['value']) if type(item['value']) in (float,int) else item['value']
            marker=' (공개 참고)' if item['source']==BREATH_SOURCE else ''
            values.append(f"{name} {value}{item['unit']}{marker}")
        return EquationValue(title,' · '.join(values))
    grouped=[
        group('공간·시각·재실',('대상 지역','교실 체적','초기 교실 PM2.5','구간 길이','교실 센서 시각 보정','재실 구간','방학 구간','재실 범위')),
        group('외기·판정',(*SERIES.values(),'창문 개방 기준 PM2.5','창문 운영')),
        group('환기·흡입량',('기존 외기교환율','개방 외기교환율','기존 입자 통과율','개방 입자 통과율',
                           '교실 내부 PM2.5 발생률','교실 입자 침착률','공통 유효 CADR','학생 호흡률')),
    ]
    displayed=len(result['metrics'])
    applied=[x for x in grouped if x.expression] or [EquationValue('검토 범위',result['title'])]
    if not displayed:
        return applied,[EquationValue('입력 확인 중',result['document']['method'])],[
            EquationValue('다음 확인',result['document']['pending'] or '같은 시간대의 외기·교실 자료')]
    return applied,[EquationValue(r['label'],r['expression']) for r in result['rows'][:displayed]], [
        EquationValue(m['label'],f"{n(m['value'])} {m['unit']}") for m in result['metrics']]
