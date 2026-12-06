"""Use one set of inputs and formulas in the school-front report and analysis."""
from clicomap.planning.school_idling import ARMS, CODE, FLEET_BASIS, KEYS, MATCHED, SOURCES, SPECS, assess, number, wage_rate
from .worked_model import EquationValue


KIND = 'school_idling'
TITLES = {'plan':'학교 앞 등교 집중 단속과 종일 계도','fleet':'전기차 비중과 공회전 감축 범위',
          'observe':'단속 건수와 공회전 시간의 전후 대조','safety':'통학로 안전과 대기 변화','history':'대전 서구 횡단보도 신고 처리 기록'}
METHODS = {
    'plan':'필요한 팀과 하루 배치시간을 가용 인력과 대조합니다. 같은 시행일수에서 인력비와 공회전 감소 시간당 비용을 비교합니다.',
    'fleet':'같은 통행량과 차량당 감소시간을 가정하고 내연기관 차량 비중으로 공회전 감축 가능량을 비교합니다.',
    'observe':'같은 관찰 범위의 차량 100대당 단속 건수와 공회전 시간 변화를 각각 계산합니다.',
    'safety':'어린이 횡단 100회당 방해 건수와 관찰 차량 100대당 공회전 시간을 각각 계산합니다.',
    'history':'2024년 대전 서구 횡단보도 안전신문고 신고의 단속 처리 시각을 집계합니다.',
}
LIMITS = {
    'plan':'입력 비용은 예비 집행비 범위입니다. 실제 공회전 감소 시간과 단위당 배출계수는 현장 확인이 필요합니다.',
    'fleet':'전기차 비중은 해당 통행의 비중입니다. 발전, 마모와 재비산 배출, 대기 중 농도는 별도입니다.',
    'observe':'적발에는 단속 시간과 신고량도 영향을 줍니다. 대기 효과는 실제 공회전 관찰이 필요합니다.',
    'safety':'횡단 방해와 직접 배출 지표를 합산하지 않습니다. 사고 위험이나 농도·건강 효과에는 별도 자료가 필요합니다.',
    'history':'단속일시는 신고 처리 시각입니다. 학교별 위치, 현장 관찰 차량과 실제 공회전 시간에는 추가 자료가 필요합니다.',
}


def next_input(fields,work):
    mode = fields['mode']
    if not fields.get('place'):
        return ('place',),'어느 시군구의 학교 앞을 검토할까요?'
    if mode=='plan':
        if 'crew_cap' not in fields:
            return ('crew_cap',),'같은 시각에 배치할 수 있는 단속·계도 인력이 몇 팀인가요?'
        if 'staff_hours' not in fields:
            return ('staff_hours',),'한 팀이 하루 실제로 배치될 수 있는 시간은 몇 시간인가요?'
        expected = [arm+'_teams' for arm in ARMS if not work['plans'][arm]['teams']]
        expected += [key for key in ('rush_hours','all_day_hours','days') if key not in fields]
        if expected:
            return tuple(expected),'이 항목을 알려주세요. '+', '.join(SPECS[key][0] for key in expected)+'. 두 안에는 같은 시행일수를 씁니다.'
        if wage_rate(fields) is not None:
            if 'team_size' not in fields:
                return ('team_size',),'생활임금으로 기본급을 추정합니다. 한 팀에 몇 명을 배치하나요?'
            return (), ''
        if absent:=tuple(key for key in ('fixed','hourly_cost') if key not in fields):
            return absent,'비용에 필요한 항목을 알려주세요. '+', '.join(SPECS[key][0] for key in absent)+'. 별도 준비비가 없으면 0원으로 입력할 수 있습니다.'
        eligible = tuple(arm+'_idle' for arm in ARMS if work['plans'][arm]['fit'] and arm+'_idle' not in fields)
        if eligible:
            return eligible,'실행 가능한 안의 하루 내연기관 공회전 감소 시간을 분/일로 알려주세요.'
    elif mode=='fleet':
        if absent:=tuple(key for key in ('base_ev','new_ev') if key not in fields):
            return absent,'학교 앞 통행 차량 중 '+', '.join(SPECS[key][0] for key in absent)+'을 %로 알려주세요.'
        if fields.get('fleet_basis') is not True:
            return ('fleet_basis',),'통행 대수와 내연기관 차량 1대당 공회전 감소시간을 이전과 같게 놓고 비교할까요?'
        if fields.get('want_nox') and (absent:=tuple(key for key in ('arrivals','saved_per_car','nox') if key not in fields)):
            return absent,'직접 NOx를 계산하려면 '+', '.join(f'{SPECS[key][0]}({SPECS[key][1]})' for key in absent)+'가 필요합니다.'
    elif mode in ('observe','safety'):
        keys = tuple(key for key in KEYS[mode] if key!='nox' and key not in fields)
        if keys:
            domains = '단속 건수, 관찰 차량 대수, 실제 공회전 시간' if mode=='observe' else '횡단 횟수와 방해 건수, 관찰 차량 대수와 실제 공회전 시간'
            return keys,f'시행 전과 후의 {domains}을 각각 알려주세요. 같은 범위의 지표부터 계산할 수 있습니다.'
        if fields.get('matched') is not True:
            return ('matched',),'같은 학교·요일·시간대에서 같은 기준으로 관찰한 시행 전후 자료인가요?'
        if fields.get('want_nox') and 'nox' not in fields:
            return ('nox',),'같은 내연기관 차량군의 공회전 NOx 계수(g/시간)를 알려주세요.'
    return (),''


def _format(row):
    return (number(row['value'])+' '+row['unit']).strip()


def _displayed(work,mode):
    rows = [row for row in work['rows'] if not row['key'].endswith('_fit')]
    if mode=='plan':
        priority = ('rush_cost','all_day_cost','rush_unit_cost','all_day_unit_cost','rush_wage','all_day_wage')
        rows.sort(key=lambda row:priority.index(row['key']) if row['key'] in priority else len(priority))
    elif mode=='fleet':
        priority = ('relative','before_idle','after_idle','before_nox','after_nox')
        rows.sort(key=lambda row:priority.index(row['key']))
    return rows


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = fields['mode']
    work = assess(fields)
    if mode=='history' and not work['rows']:
        raise ValueError('이 공개 원장은 2024년 대전광역시 서구의 신고 처리에 적용합니다.')
    shown = _displayed(work,mode)
    rate = wage_rate(fields) if mode=='plan' else None
    main = [row for row in shown if row['key'].endswith('_wage')] if rate is not None else shown[:3]
    summary = ' · '.join(f"{row['label']} {_format(row)}" for row in main)+'.' if main else METHODS[mode]
    if mode=='plan':
        findings = [f"{ARMS[arm]} {'배치 가능' if plan['fit'] else '인력 제약 초과'}"
                    for arm,plan in work['plans'].items() if plan['fit'] is not None]
        if findings:
            summary += ' '+' · '.join(findings)+'.'
        if work.get('choice'):
            summary += ' '+work['choice']
        if rate is not None:
            summary += (f" {fields['wage_reference']}년 대전 서구 생활임금 {number(rate)}원/인·시간 기준입니다. "
                        '수당·보험료·장비비를 더하려면 별도 팀당 비용과 준비비를 입력해 주세요.')
    if mode=='fleet' and work.get('baseline_ice_share')==0:
        summary += ' 기준 내연기관 비중이 0%여서 기준 대비 상대 변화율은 정의되지 않습니다.'
    if mode=='observe' and fields.get('matched') and {'before_tickets','after_tickets'}<=fields.keys():
        summary += f" 단속 건수 원자료는 {number(fields['before_tickets'])}건 → {number(fields['after_tickets'])}건입니다."
    if mode in ('observe','safety') and any(fields.get(key)==0 for key in ('before_vehicles','after_vehicles','before_crossings','after_crossings')):
        summary += ' 관찰 대상이 0인 구간은 100대당 또는 100회당 변화량을 계산할 수 없습니다.'
    inputs = [_input('대상 지역',fields['place']['name'])] if 'place' in fields else []
    for key in KEYS[mode]:
        if key in fields:
            label,unit,_ = SPECS[key]
            inputs.append(_input(label,fields[key],unit))
    if mode=='plan' and fields.get('crew_cap')==1:
        for arm in ARMS:
            if arm+'_teams' not in fields:
                inputs.append(_input(SPECS[arm+'_teams'][0],1,'팀',basis='가용 팀 1개 조건에서 안별 단독 운영 가정'))
    if rate is not None:
        inputs.append(_input('생활임금 시급',rate,'원/인·시간',basis=f"{fields['wage_reference']}년 대전 서구 공개 참고값",
                             source=SOURCES['wage']['url']))
    if mode=='plan' and 'plan_year' in fields:
        inputs.append(_input('시행 연도',fields['plan_year'],'년'))
    flag = 'fleet_basis' if mode=='fleet' else 'matched'
    if mode in ('fleet','observe','safety') and fields.get(flag):
        inputs.append(_input('비교 기준',FLEET_BASIS if mode=='fleet' else MATCHED,basis='사용자 확인'))
    if mode=='history':
        inputs.append(_input('원장 기간','2024-01-01~2024-12-31',basis='공개 원장',source=SOURCES['registry']['url']))
        inputs.append(_input('집계 시각','07:00 이상 09:00 미만 및 전체',basis='공개 원장 처리 시각',source=SOURCES['registry']['url']))
    sources = [SOURCES['idle']]
    if fields.get('place',{}).get('code')==CODE:
        sources = [SOURCES[key] for key in ('registry','zones','check')]+sources
        if mode in ('history','observe','safety'):
            sources.append(SOURCES['children'])
        if rate is not None:
            sources.insert(0,SOURCES['wage'])
    tables = {}
    if work['rows']:
        tables['계산 과정'] = [{'결과':row['label'],'대입식':row['expression']+' = '+_format(row),'근거':row['basis']} for row in work['rows']]
    if mode=='history':
        tables['시각별 신고 처리 건수'] = [{'시작 시각':f'{hour:02d}:00','건수':count} for hour,count in enumerate(work['hours'])]
    return _envelope(KIND,TITLES[mode],summary,
                     [_metric(row['label'],row['value'],row['unit'],row['basis']) for row in shown],
                     [],inputs,dict(work=work,method=METHODS[mode],scope_pending=not shown,source_snapshot={'sources':sources}),
                     [METHODS[mode],LIMITS[mode]],adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('학교 앞 정책의 적용 조건과 결과가 일치하지 않습니다.')
    return result


def columns(result):
    doc = result['document']
    fields = result['adapter_request']['fields']
    rows = _displayed(doc['work'],fields['mode'])
    inputs = [EquationValue(item['label'],(number(item['value']) if type(item['value']) in (float,int) else str(item['value']))+
                           (' '+item['unit'] if item['unit'] else ''),item['basis']) for item in result['inputs']]
    equations = [EquationValue(row['label'],row['expression']+' = '+_format(row),row['basis']) for row in rows]
    outputs = [EquationValue(row['label'],_format(row),row['basis']) for row in rows]
    return (inputs or [EquationValue('검토 대상',result['title'])],
            equations or [EquationValue('계산 방식',doc['method'])],
            outputs or [EquationValue('다음 확인',next_input(fields,doc['work'])[1] or result['summary'])])


def summary_columns(result,record):
    inputs,items,outputs = record
    mode = result['adapter_request']['fields']['mode']
    selected = [row for row in inputs if row.label=='대상 지역']
    groups = {
        'plan':(('인력과 기간',('동시 배치','팀당 하루','시행일수')),('등교 집중안',('등교 집중안',)),
                ('종일 계도안',('종일 계도안',)),('비용 입력',('공통 준비비','팀당 시간당','팀당 인원','생활임금 시급'))),
        'fleet':(('전기차 비중',('기준 전기차','변경 전기차')),('통행과 공회전 감소',('하루 통행대수','내연기관 차량당')),
                 ('공회전 배출계수',('내연기관 공회전 NOx',)),('비교 기준',('비교 기준',))),
        'observe':(('시행 전',('시행 전 ',)),('시행 후',('시행 후 ',)),('비교 기준',('비교 기준',)),
                   ('공회전 배출계수',('내연기관 공회전 NOx',))),
        'safety':(('시행 전',('시행 전 ',)),('시행 후',('시행 후 ',)),('비교 기준',('비교 기준',)),
                  ('공회전 배출계수',('내연기관 공회전 NOx',))),
    }
    for label,terms in groups.get(mode,()):
        if parts:=[r.label.removeprefix(label+' ')+' '+r.expression+(' · '+r.analysis_value if r.label=='생활임금 시급' else '')
                   for r in inputs if r.label.startswith(terms)]:
            selected.append(EquationValue(label,' · '.join(parts)))
    left = selected if mode in groups else inputs
    limit = 5 if mode=='fleet' else 4
    return left[:5] or inputs[:4],items[:limit],outputs[:limit]
