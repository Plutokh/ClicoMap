"""Versioned templates: every number comes from the scored prediction ledger."""
from clicomap.planning.forecast_review_focus import METHODS,label


def metric(name,value,unit,basis):return dict(label=name,value=value,unit=unit,basis=basis)


def criteria_label(document):
    focus=document.get('focus')
    if not focus:
        return '전체 유효 관측'
    use_label=label
    if document['version']=='question_forecast_review_v3':
        from clicomap.planning.forecast_input_clock_focus import label as use_label
    elif document['version']=='question_forecast_review_v4':
        from clicomap.planning.regional_forecast_focus import label as use_label
    return use_label(focus)


def legacy(doc):
    base=next(s for s in doc['scores'] if s['model']=='hybrid_cqr' and s['subset']=='all')
    summary=f"{doc['region_name']} {doc['start']}~{doc['end']} 학습·보정 밖 과거 비교 {doc['pairs']:,}개 지역·일입니다. 기존 중심·보정 범위의 평균 절대오차 {base['mae']:.2f}µg/m³, 실제 포함률 {base['coverage']:.1%}입니다. 이미 평가한 기간의 후향 검토이며 현재 예보·정책효과 검증이 아닙니다."
    if doc['missing_pairs']:summary+=f" 유효 예측·관측 쌍이 없는 {doc['missing_pairs']:,}개 지역·일은 채점하지 않았습니다."
    return summary,[metric('예측·관측 쌍',doc['pairs'],'지역·일','같은 대상의7개 방법을 비교'),
        metric('기존 보정 평균오차',base['mae'],'µg/m³','평균 절대오차'),
        metric('기존 보정 실제 포함률',100*base['coverage'],'%','목표90% 범위의 실제 관측 포함')]


def focused(doc,*,methods=None,criterion_label=None):
    methods=METHODS if methods is None else methods
    criterion_label=label if criterion_label is None else criterion_label
    f=doc['focus'];value=next(x for x in doc['focus_scores'] if x['model']==f['reference']);n=value['n']
    method=methods[f['reference']];basis=method+' / '+criterion_label(f)
    summary=f"{doc['region_name']} {doc['start']}–{doc['end']} · {criterion_label(f)} {n:,}개 지역·일/{value['dates']}개 날짜를 검토했습니다. "
    metrics=[metric('검토 기준에 해당한 관측',n,'지역·일',basis+f" · 전체 유효{doc['pairs']}개 중 해당 사례")]
    if not n:
        summary+='해당 기준을 만족한 관측이 없어 이 기준의 오차·포함률을 채점하지 않습니다. 전체 관측의 좋은 점수로 대신 답하지 않습니다. '
        metrics.extend([metric('해당 기준 평균오차',None,'µg/m³','관측0건으로 통계 산출 안 함'),metric('해당 기준 포함률',None,'%','관측0건으로 통계 산출 안 함')])
    elif f['measure'] in ('underprediction','overprediction','bias'):
        summary+=f"{method}의 평균 편향은 {value['bias']:+.2f}µg/m³(음수는 과소예측), 과소예측 비율은 {value['under_rate']:.1%}입니다. "
        summary+=f"과대예측 비율은 {value['over_rate']:.1%}입니다. "
        summary+=f"목표90% 범위에 실제 관측 {value['hits']}/{n}개가 포함됐습니다. "
        metrics.append(metric('평균 편향 · 음수는 과소',value['bias'],'µg/m³',basis))
        metrics.append(metric('예측범위에 포함된 관측',value['hits'],'개 / '+str(n)+'개',basis) if f['subset']!='all' else
            metric('과대예측 비율',100*value['over_rate'],'%',basis) if f['measure']=='overprediction' else metric('과소예측 비율',100*value['under_rate'],'%',basis))
    elif f['measure']=='coverage':
        summary+=f"{method}의 목표90% 범위에 실제 관측 {value['hits']}/{n}개({value['coverage']:.1%})가 포함됐고, 평균 폭은 {value['width']:.2f}µg/m³입니다. "
        metrics.extend([metric('실제 관측 포함률',100*value['coverage'],'%',basis),metric('평균 예측범위 폭',value['width'],'µg/m³',basis)])
    elif f['measure']=='range':
        summary+=f"{method}의 평균 범위 폭 {value['width']:.2f}µg/m³, 구간 점수 {value['interval_score']:.2f}, 실제 포함률 {value['coverage']:.1%}입니다. 폭과 구간 점수를 함께 보며 구간 점수는 낮을수록 양호합니다. "
        metrics.extend([metric('평균 예측범위 폭',value['width'],'µg/m³',basis),metric('구간 점수 · 낮을수록 양호',value['interval_score'],'µg/m³',basis)])
    else:
        summary+=f"{method}의 평균 절대오차 {value['mae']:.2f}µg/m³, 제곱근 평균오차 {value['rmse']:.2f}µg/m³, 실제 범위 포함률 {value['coverage']:.1%}입니다. "
        metrics.extend([metric('평균 절대오차',value['mae'],'µg/m³',basis),metric('실제 관측 포함률',100*value['coverage'],'%',basis)])
    if n and all(x['hits']==0 for x in doc['focus_scores']):summary+=f"이번 기준의 관측은{len(doc['focus_scores'])}가지 방법의 범위가 모두 놓쳤습니다. "
    if n and f['subset']!='all' and value['dates']==1:summary+='한 날짜의 사례로 일반적인 고농도 성능을 단정하지 않습니다. '
    summary+='이미 평가한 기간의 후향 비교이며 현재 예보·정책 인과효과 검증이 아닙니다.'
    if doc['missing_pairs']:summary+=f" 유효 쌍이 없는 {doc['missing_pairs']:,}개 지역·일은 제외했습니다."
    return summary,metrics
