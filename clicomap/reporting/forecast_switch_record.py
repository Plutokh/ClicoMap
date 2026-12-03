"""Explain the requested ranking boundary, keeping preference and cash separate."""
from fractions import Fraction

from clicomap.assistant.forecast_response_weight_question import caption, label, plan_label
from clicomap.planning.forecast_response_weight import MAX_WEIGHT
from .forecast_action_rule_replay import short_model
from .forecast_comparison_detail import goal
from .forecast_switch_proof import boundaries, check, leaders, scores, vectors
from .worked_model import EquationValue


def profiles(report, notice, group=0):
    if notice:
        return [dict(key=row['index'], label=f'후보 {row["index"]}', dates=row['dates'], rows=row['forecasts'])
                for row in report['eligible']]
    return [dict(key=(row['model'],row['rule']), label=label(row), rows=[row]) for row in report['groups'][group]['rows']]


def _names(keys, items):
    names = {row['key']: row['label'] for row in items}
    return ' · '.join(names[key] for key in keys[:2])+(f' 외 {len(keys)-2}개' if len(keys)>2 else '')


def _expression(profile, weight):
    parts = [f'{m} × ({caption(weight)}) + {n}' for m,n in vectors(profile)]
    expression = parts[0] if len(parts)==1 else 'max('+', '.join(parts)+')'
    return expression+' = '+caption(scores([profile],weight)[profile['key']])+'점'


def _base(doc, scope, report, group, profile=None, witness=None):
    from .forecast_weight_record import _notice, _normal
    if scope.get('notice_weight'):
        chosen = dict(case=profile['key'],model=witness['model']) if profile else {}
        return _notice(doc, scope, report, chosen)
    chosen = dict(group=group,model=profile['key']) if profile else dict(group=group)
    return _normal(doc, scope, report, chosen)


def build(doc, scope, report, selection):
    notice = bool(scope.get('notice_weight'))
    group = selection.get('group',0)
    if not notice and (type(group) is not int or not 0 <= group < len(report['groups'])):
        raise ValueError('전환 배수를 비교할 동일 시행 조건을 선택해 주세요.')
    items = profiles(report,notice,group)
    source = report if notice else report['groups'][group]
    points = source['crossings']
    controls = {} if notice else dict(group={i:plan_label(row) for i,row in enumerate(report['groups'])})
    chosen = {} if notice else dict(group=group)
    inputs = [EquationValue('지역·동일 관측 기간',f'{doc["region_name"]} · {doc["start"]}~{doc["end"]}'),
        EquationValue('고정 예산 · 변경하지 않은 운영 모의',f'{report["budget"]:,}원 · '+('공지일 후보의 예보별 최악 점수' if notice else plan_label(source))),
        EquationValue('선호 가정과 전환점 검토 범위',f'현재 {caption(report["weight"])}배 · 0 < w < {MAX_WEIGHT:,}배')]
    if notice:
        inputs.append(EquationValue('유지한 대응 목표',goal(report)))
    if not points:
        run = _base(doc,scope,report,group)
        equations,outputs,metrics,diagnostics = [],[],[],[]
        if not items:
            outputs.append(EquationValue('전환점 검토 상태','기존 목표를 충족한 후보가 없어 순위를 정할 수 없음'))
            metrics.append(dict(label='기존 목표 충족 공지일 후보',value=0,unit='개'))
            constraints = report['settings']
            limits = [('high','고농도 대응',constraints.min_high,min,lambda row:report['high']-row['missed'],'≥'),
                      ('ordinary','평상시 대응',constraints.max_ordinary,max,lambda row:row['ordinary'],'≤')]
            for field,name,target,within,value,sign in limits:
                if target is None:
                    continue
                values = [within(value(row) for row in case['forecasts']) for case in report['cases']]
                best = max(values) if field=='high' else min(values)
                met = best>=target if field=='high' else best<=target
                operator = 'max' if field=='high' else 'min'
                equations.append(EquationValue('각 후보의 예보 공통 '+name+' 중 가장 유리한 값',
                    operator+'('+', '.join(map(str,values))+f') = {best}일 · 목표 {sign} {target}일'))
                outputs.append(EquationValue(name+' 제약의 최선 판정','충족 가능' if met else '모든 후보 미충족'))
                diagnostics.append(dict(항목='후보 중 가장 유리한 예보 공통 '+name,값=best,단위='일'))
        else:
            bounds = boundaries(items)
            intervals = [leaders(scores(items,(a+b)/2)) for a,b in zip(bounds,bounds[1:])]
            if any(set(row)!=set(intervals[0]) for row in intervals[1:]):
                raise ValueError('전환점 없음과 구간별 실제 최저 순위가 일치하지 않습니다.')
            fixed = intervals[0]
            profile = next(row for row in items if row['key']==fixed[0])
            witness = max(profile['rows'],key=lambda row:row['missed']*report['weight']+row['ordinary'])
            run = _base(doc,scope,report,group,profile,witness)
            inputs.append(EquationValue('검토한 후보·예보 조합',f'{len(items)}개 · '+_names(fixed,items)))
            equations.append(EquationValue('현재 배수의 최저 조합 · 실제 계수',_expression(profile,report['weight'])))
            equations.append(EquationValue('전환점 없음 검산',f'모든 직선 교차점으로 나눈 {len(intervals)}개 열린 구간의 최저 조합이 동일'))
            outputs.extend([EquationValue('검토 범위 내 최저 순위 전환','없음'),EquationValue('각 구간의 최저 조합',_names(fixed,items))])
            metrics.append(dict(label='검토 범위 내 최저 순위 전환',value='없음',unit=''))
            diagnostics.append(dict(항목='같은 최저 순위를 확인한 구간',값=len(intervals),단위='개'))
        chart = dict(kind='switches',profiles=items,weight=None,points=bounds,selected=fixed,
                     current_weight=report['weight']) if items else None
        # These counts explain the conclusion; they cannot answer "at which
        # weight?" on their own. Keep them inspectable outside reply choices.
        run['detail_tables']['전환점 결론의 추가 검산 지표'] = diagnostics
    else:
        index = selection.get('point',0)
        if type(index) is not int or not 0 <= index < len(points):
            raise ValueError('분석에서 계산된 순위 전환 배수를 선택해 주세요.')
        point = points[index]
        if notice:
            expected = dict(expected_below=point['below'],expected_above=point['above'])
        else:
            tied = point['leaders']
            key = lambda row:(row['model'],row['rule'])
            lo,hi = min(row['missed'] for row in tied),max(row['missed'] for row in tied)
            expected = dict(expected_below=[key(row) for row in tied if row['missed']==hi],
                            expected_above=[key(row) for row in tied if row['missed']==lo],expected_tied=[key(row) for row in tied])
        proof = check(items,point['weight'],**expected)
        a,b = proof['pair']
        first,second = proof['witnesses']
        weight = proof['weight']
        run = _base(doc,scope,report,group,a,first)
        other = _base(doc,scope,report,group,b,second)
        chosen['point'] = index
        controls['point'] = {i:f'{caption(row["weight"])}배 · 전환점 {i+1}' for i,row in enumerate(points)}
        for profile in (a,b):
            terms = ' / '.join(f'미대응 {m}일·평상시 {n}일' for m,n in vectors(profile))
            inputs.append(EquationValue(profile['label']+' · 실제 집계',terms))
        equations = [EquationValue(a['label']+' · 경계에서의 점수',_expression(a,weight)),
            EquationValue(b['label']+' · 경계에서의 점수',_expression(b,weight)),
            EquationValue('동률인 두 활성식',f'{first["missed"]}w + {first["ordinary"]} = {second["missed"]}w + {second["ordinary"]}'),
            EquationValue('순위 전환 배수 · 정확한 분수 계산',
                f'w = ({second["ordinary"]} − {first["ordinary"]}) / ({first["missed"]} − {second["missed"]}) = {caption(weight)}배')]
        for probe,values,side in zip(proof['probes'],proof['probe_scores'],('낮은 쪽','높은 쪽'),strict=True):
            equations.append(EquationValue(side+' 인접 구간 검산',f'w={caption(probe)} · {_names(leaders(values),items)} 최저 {caption(min(values.values()))}점'))
        outputs = [EquationValue('분석 화면의 동률 배수',caption(weight)+'배'),
            EquationValue('바로 낮은 구간의 최저',_names(proof['below'],items)),
            EquationValue('해당 배수의 공동 최저',_names(proof['tied'],items)+' · '+caption(proof['score'])+'점'),
            EquationValue('바로 높은 구간의 최저',_names(proof['above'],items))]
        for profile,witness,record in ((a,first,run),(b,second,other)):
            name = profile['label']+(' · '+short_model(witness['model']) if notice else '')
            outputs.append(EquationValue('경계식 원장의 순집행액 · '+name,f'{record["stats"]["spent_krw"]:,}원'))
        metrics = [dict(label='최저 순위 전환 배수',value=caption(weight),unit='배'),
            dict(label='전환 배수에서의 공동 최저 점수',value=caption(proof['score']),unit='점'),
            dict(label='바로 낮은 구간의 최저 조합',value=_names(proof['below'],items),unit=''),
            dict(label='바로 높은 구간의 최저 조합',value=_names(proof['above'],items),unit='')]
        chart = dict(kind='switches',profiles=items,weight=weight,points=proof['boundaries'],selected=[a['key'],b['key']],
                     current_weight=report['weight'])
    run.update(label='같은 예산의 순위 전환 · '+(f'공지일 후보 {len(items)}개' if notice else plan_label(source)),
        method_id='forecast_switch',columns=(inputs,equations,outputs),metrics=metrics,
        scenario_selection=chosen,scenario_controls=controls,
        scenario_labels=dict(group='계산 기록의 동일 시행 조건',point='계산 기록의 전환 배수'))
    run['detail_tables']['전환점 검토의 실제 미대응·평상시 대응 계수'] = [dict(후보=p['label'],예보=short_model(row['model']) if row['model'] else '기준 예보',
        미대응일=row['missed'],평상시대응일=row['ordinary']) for p in items for row in p['rows']]
    run['chart'] = chart
    return run
