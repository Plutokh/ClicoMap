"""Show planned and delayed emission arithmetic with the same scheduled units."""

from .shore_cost_boundary import format_value as n


METHOD = '같은 교체 수량과 평가기간을 사용합니다. 예정·변경 효과 시작일부터 남은 날짜에 월별 가동률을 곱하고, 교체 전후의 기당 정격 배출률 차이로 직접 배출량을 비교합니다.'
LIMITS = ('각 공장의 입력 수량은 효과 시작일부터 한꺼번에 반영됩니다. 같은 월 내에서는 입력한 가동률이 일정하다고 가정합니다.',
          '지연 전후는 같은 평가기간의 조건부 차이입니다. 기간 이후의 감축량과 지역 농도·건강영향은 별도입니다.')


def _proof(schedule):
    rows = []
    if schedule is None:
        return rows
    date_note = '\n'.join(f"{row['site']}번 {row['units']}기 · {row['planned']} → {row['delayed']}"
                          for row in schedule['sites'][:3]) or '교체 수량 0기'
    if len(schedule['sites'])>3:
        date_note += ' 외'
    for species,effect in schedule['effects'].items():
        for key,label,hours in (('planned','예정','planned_hours'),('delayed','지연','delayed_hours')):
            terms = effect['sites']
            numeric = ' + '.join(f"{row['units']} × {n(row[hours])} × ({n(row['rate'])})" for row in terms[:3]) or '0'
            if len(terms)>3:
                numeric += ' + 나머지 공장 합계'
            times = ' · '.join(f"{row['site']}번 {n(row[hours])}h" for row in terms[:3])
            rows.append(dict(label=label+' '+species+' 직접 순감축',basis=(times or '가동 반영 없음')+'\n'+date_note,
                             equation=f"{numeric} ≈ {n(effect[key])} kg",value=effect[key],unit='kg'))
        label = species+' 감축량 차이 · 예정 − 지연'
        basis = f"{schedule['start']} ~ {schedule['end']}\n예정 {n(effect['planned'])}kg · 지연 {n(effect['delayed'])}kg"
        rows.append(dict(label=label,basis=basis,equation=f"{n(effect['planned'])} − {n(effect['delayed'])} ≈ {n(effect['difference'])} kg",
                         value=effect['difference'],unit='kg'))
    return rows


def build(fields,question,work,inputs,tables):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    schedule = work['schedule']
    for key,label,unit in (('schedule_start','평가 시작일',''),('schedule_end','평가 종료일',''),
                           ('schedule_delay_months','공통 지연','개월'),('common_planned','공통 예정 효과 시작일','')):
        if key in fields:
            inputs.append(_input(label,fields[key],unit))
    if 'schedule_delay_rule' in fields:
        modes = {'pending':'공장별 변경일 확인 중','uniform':'같은 개월 수','individual':'공장별 변경일 입력'}
        inputs.append(_input('지연 범위',modes[fields['schedule_delay_rule']]))
    for row in work['sites']:
        prefix = f"site_{row['site']}_"
        for key,label,unit in (('scheduled','양쪽 교체 수량','기'),('planned','예정 효과 시작일',''),('delayed','변경 효과 시작일','')):
            if prefix+key in fields:
                inputs.append(_input(f"{row['site']}번 공장 {label}",fields[prefix+key],unit))
    if schedule is not None:
        tables['공장별 효과 시작일'] = [dict(공장=f"{row['site']}번",교체=row['units'],수량_근거=row['quantity_basis'],
                                           예정=row['planned'],변경=row['delayed'],변경일_근거=row['delay_basis'],
                                           예정_가동_h=row['planned_hours'],변경_가동_h=row['delayed_hours']) for row in schedule['sites']]
        tables['월별 가동시간 산식'] = [{'공장':f"{row['site']}번",'월':month['month'],'가동률(%)':month['load'],
                                     '예정 반영일':month['planned_days'],'지연 반영일':month['delayed_days'],
                                     '예정 환산 가동시간(h)':month['planned_hours'],'지연 환산 가동시간(h)':month['delayed_hours']}
                                    for row in schedule['sites'] for month in row['months']]
        if schedule['effects']:
            tables['물질별 직접 순감축 차이'] = [{'물질':name,'예정(kg)':row['planned'],'지연(kg)':row['delayed'],'예정 − 지연(kg)':row['difference']}
                                           for name,row in schedule['effects'].items()]
    rows = _proof(schedule)
    summary = '예정과 지연의 교체 수량을 같게 두고, 효과가 시작되는 날짜만 바꿔 비교합니다.'
    if rows:
        species,effect = next(iter(schedule['effects'].items()))
        summary = (f"{schedule['start']}~{schedule['end']}의 {species} 직접 순감축은 예정 {n(effect['planned'])}kg, "
                   f"지연 {n(effect['delayed'])}kg입니다. 예정과 지연의 차이는 {n(effect['difference'])}kg입니다.")
    return _envelope('burner_priority','버너 교체 · 효과 시작 지연 비교',summary,
                     [_metric(row['label'],row['value'],row['unit'],'입력한 기간·가동률·배출률의 조건부 계산') for row in rows[:3]],
                     rows,inputs,dict(method=METHOD,work=work,scope_pending=not rows,source_snapshot={'sources':[]}),
                     list(LIMITS),adapter_request=dict(fields=fields,question=question),tables=tables)
