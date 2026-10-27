"""Question-level coverage from existing results, never a new effect model.

Version 1 includes its saved prose and meaning checks. Preserve its reader when
introducing a new contract version; do not reinterpret old saved records.
"""
from copy import deepcopy
import math
import re

TARGETS=dict(observations='과거 관측·시계열',emissions='정책의 배출 감축량',ambient_pm25='정책으로 인한 대기 PM2.5 변화',
             public_cost='비용',health='건강편익',investment='투자수익·사회적 순편익')
STATUS=dict(available='관측 기술통계',partial='부분 관측',context_only='별도 참고 맥락',
            conditional='가정에 따른 산출',missing='미산출',needs_inputs='조건 확인 필요')
NEEDED={
    'observations':['질문과 같은 지역·기간의 품질 확인된 관측, 측정소 구성과 결측 정보',
                    '과거 비교의 계절·기상·활동량·외부유입·동시 정책 차이'],
    'emissions':['같은 대상·기간의 실제 활동량, 차량군별 배출계수와 기준 시나리오',
                 '실제 준수율·면제·우회·대체 이동과 감축량 검증 근거'],
    'ambient_pm25':['정책 대상·기간·기상·외부유입에 대응하는 검증된 배출→농도 반응',
                     '관측 재현 오차와 별도로 검증한 정책 개입·동시 정책의 영향'],
    'public_cost':['같은 사업·기간의 추가 준비비·운영비와 항목별 수량·단가·가격연도·집행 근거',
                   '전체 비용을 묻는 경우 민간 시간·생산 손실·대체교통 비용과 평가 관점'],
    'health':['검증된 정책 농도 변화와 노출 인구·기준 발생률·적용 가능한 단기 역학 근거',
              '금전 환산의 가격연도·가치평가 범위와 불확실성'],
    'investment':['투자자 현금흐름 또는 사회적 비용·편익 중 평가 관점과 기준 대안',
                  '같은 기간·가격연도의 전체 비용·편익·수명·할인율·유지비·잔존가치'],
}


def validate_targets(values):
    if (not isinstance(values,list) or not values or any(not isinstance(v,str) or v not in TARGETS for v in values) or
        len(values)!=len(set(values))):raise ValueError('답변에서 확인할 항목을 하나 이상 중복 없이 선택하세요.')
    return [key for key in TARGETS if key in values]


def infer_targets(question):
    """Editable local keyword suggestions, not a complete semantic interpretation."""
    patterns=dict(observations=r'관측|실측|시계열|전후|추이|과거|실제\s*공고',
        emissions=r'배출|감축량|NOx|질소산화물',ambient_pm25=r'PM\s*2[.]?5|미세먼지|농도',
        public_cost=r'비용|사업비|설치비|운영비|예산',health=r'건강|사망|질병|입원',investment=r'투자|수익|순편익|(?<![A-Za-z])B\s*/?\s*C(?![A-Za-z])|회수기간')
    hits=[key for key,pattern in patterns.items() if re.search(pattern,question,re.I)]
    return hits or ['observations']


def _scope(request):return {key:deepcopy(request.get(key)) for key in ('region','start','days')}


def _item(target,status,finding,boundary,refs=()):
    return dict(target=target,label=TARGETS[target],status=status,finding=finding,boundary=boundary,
                required_evidence=deepcopy(NEEDED[target]),evidence_refs=list(refs))


def _number(value):return type(value) in (float,int) and math.isfinite(value) and value>=0


def _observation(history,request,*,prefix='historical_context.'):
    if history is None:
        return _item('observations','missing','아직 연결한 관측 조회가 없습니다.','연간 배출재고나 인구자료는 이 질문의 일별 관측을 대신하지 않습니다.')
    window=history['windows'][0];source=history['request'];matches=_scope(source)==_scope(request)
    valid=window['valid_days'];expected=window['expected_days'];mean=window['observed_full_mean'];partial=window['observed_partial_mean']
    status='available' if valid==expected and mean is not None else 'partial' if valid else 'missing'
    value=mean if mean is not None else partial
    finding=f"{source['region_name']} · {window['start']}~{window['end']} · 유효 {valid}/{expected}일. "
    finding+=('평균 미산출.' if value is None else ('전기간' if mean is not None else '유효일 부분')+f' 관측 평균 {value:,.4f} µg/m³.')
    if not matches:status='context_only'
    boundary=('선택한 관측 조회의 지역·기간입니다. ' if not prefix else
              '정책 요청과 지역·기간이 일치합니다. ' if matches else '정책 요청과 지역 또는 기간이 다릅니다. 별도 조회입니다. ')
    return _item('observations',status,finding,boundary+'지역 대기 배경의 기술통계이며 정책 효과·실내·굴뚝·도로변 노출 검증이 아닙니다.',
                 [prefix+'windows[0] (id=requested)',prefix+'source_snapshot'])


def _missing(target):
    findings=dict(emissions='배출 감축량은 미산출입니다. 공고·현장점검·관측 농도 차이는 실제 배출 감축량이 아닙니다.',
        ambient_pm25='정책으로 인한 대기 PM2.5 변화는 미산출입니다. 관측 전후 차이와 회고 모델 오차는 정책의 인과효과가 아닙니다.',
        public_cost='같은 사업의 비용 자료를 이 결과에 연결하지 않아 미산출입니다. 미확보는 0이 아닙니다.',
        health='정책으로 인한 건강편익은 미산출입니다. 관측 평균·전후 차이만으로 건강 효과를 환산하지 않습니다.',
        investment='투자수익·사회적 순편익·B/C는 미산출입니다. 공공 지출이나 건강 금전환산만으로 확정하지 않습니다.')
    boundaries=dict(emissions='같은 대상·기간의 기준 대비 배출 변화가 필요합니다.',ambient_pm25='관측 재현과 정책 농도반응 검증을 구분합니다.',
        public_cost='공공 집행비·민간 부담·사회적 비용의 포함 범위가 다릅니다.',health='정책 노출 변화와 역학·가치평가의 적용 범위 확인이 필요합니다.',
        investment='투자자 수익·공공예산·사회적 편익을 구분합니다.')
    return _item(target,'missing',findings[target],boundaries[target])


def _document(mode,request,targets,items):
    return dict(version=1,mode=mode,requested_targets=validate_targets(targets),request_scope=_scope(request),items=items,
        note='이 표는 선택한 결과 항목과 현재 기록의 근거 범위를 대조합니다. 신뢰도 점수·과학적 검증 인증이 아니며 계산값을 바꾸지 않습니다.')


def history_answer_scope(history,targets):
    targets=validate_targets(targets);request=history['request']
    items=[_observation(history,request,prefix='') if key=='observations' else _missing(key) for key in targets]
    return _document('historical_review',request,targets,items)


def road_answer_scope(result,targets,history=None):
    targets=validate_targets(targets);request=result['request'];metrics={m['key']:m for m in result['metrics']}
    if len(metrics)!=len(result['metrics']):raise ValueError('답변 근거의 계산 항목이 중복되었습니다.')
    items=[]
    for key in targets:
        if key=='observations':item=_observation(history,request)
        elif key in ('ambient_pm25','investment'):item=_missing(key)
        else:
            names={'emissions':['emission_reduction'],'public_cost':['public_cost'],'health':['avoided_cases','health_benefit']}[key]
            selected=[metrics[name] for name in names]
            for metric in selected:
                if ((metric['value'] is None and metric['status']!='missing') or
                    (metric['value'] is not None and (not _number(metric['value']) or metric['status']!='conditional'))):
                    raise ValueError('실제 계산값의 미산출·조건부 상태를 확인하세요.')
            if all(m['value'] is not None for m in selected):
                finding=' / '.join(f"{m['label']}: {m['value']:,.6g} {m['unit']}" for m in selected)
                boundary={'emissions':'연간 재고의 일별 배분과 명시한 비율에 따른 조건부 산술값입니다. 현장 감축량 검증이 아닙니다.',
                    'public_cost':'입력한 추가 공공 집행비만 포함합니다. 실제 지출 검증·전체 사회적 비용이 아닙니다.',
                    'health':'명시 선택한 선형 농도환산 가정에 의존하는 건강 참고값입니다. 검증된 정책 건강편익이 아닙니다.'}[key]
                item=_item(key,'conditional',finding,boundary,[m['basis']+' · '+m['source'] for m in selected])
            else:
                item=_missing(key)
                if key=='health' and request['health_mode']=='none':item['finding']='건강 참고평가를 선택하지 않아 미산출입니다. 정책 농도반응은 별도로 검증되지 않았습니다.'
        items.append(item)
    return _document('road_scenario',request,targets,items)


def road_preflight(request,targets,history=None):
    """Input guidance only. No success/data-availability assertion before evaluation."""
    targets=validate_targets(targets);items=[]
    labels=dict(region='지역',start='시행일',days='일수',target_group='차량군',target_share='대상 배출 비중',restriction='주행 감소율',
        compliance='준수율',source_note='비율 근거·가정',cost_fixed='준비비',cost_daily='일당 운영비',cost_source='비용 근거',population='인구',population_source='인구 출처')
    for key in targets:
        if key=='observations':item=_observation(history,request)
        elif key in ('ambient_pm25','investment'):item=_missing(key)
        elif key=='health' and request.get('health_mode')!='illustrative':
            item=_missing(key);item['finding']='건강 참고평가가 선택되지 않았습니다. 실제 정책 건강편익은 현재 검증되지 않았습니다.'
        else:
            fields={'emissions':['region','start','days','target_group','target_share','restriction','compliance','source_note'],
                    'public_cost':['cost_fixed','cost_daily','cost_source','start','days'],
                    'health':['population','population_source']}[key]
            missing=[labels[field] for field in fields if request.get(field) is None or request.get(field)=='']
            finding='아직 확인할 입력: '+', '.join(missing) if missing else '입력값은 계산 단계에서 검증합니다. 아직 산출하거나 자료 확보를 확인한 상태가 아닙니다.'
            item=_item(key,'needs_inputs',finding,'유효 입력·자료 검사를 통과한 경우에만 조건부 산출합니다. 실제 정책효과 검증과 구분합니다.')
        items.append(item)
    return _document('road_preflight',request,targets,items)
