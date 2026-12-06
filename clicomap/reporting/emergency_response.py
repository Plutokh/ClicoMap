"""Render the same two response ledgers in analysis, exports and calculation records."""
from math import isfinite

import pandas as pd

from clicomap.planning.emergency_response import ACTIONS, NOTICE, OBS_URL, compare, period_days, plan
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from .worked_model import EquationValue


KIND = 'emergency_response'
STRATEGIES = {'paired':'같은 날 두 조치','single':'하루 최대 한 조치'}
METHOD = '예산 일수는 일일 합계로 나눈 정수 몫입니다. 일별 모의는 보관 점예측과 선택 기준으로 집행한 뒤 같은 날짜 관측과 대조합니다.'
RULE_LABELS = {'gt':'초과','ge':'이상'}


def evidence_for(fields):
    region = fields.get('place',{}).get('code')
    if fields['mode']=='history' and region=='31140':
        from clicomap.data_access.paths import DataPaths
        from clicomap.data_access.policy_history import quality_checked_observations

        path = DataPaths.from_environment().processed/'pm25_sgg_daily.parquet'
        dates = [row['date'] for row in NOTICE]
        try:
            observations = pd.read_parquet(path, filters=[('sgg_code','==',region)])
            selected = observations.loc[observations.date.between(*dates) & observations.timezone.eq('Asia/Seoul')]
            if selected.date.duplicated().any():
                raise ValueError('날짜 중복')
            checked = quality_checked_observations(selected)
        except (OSError,ValueError,KeyError):
            return dict(rows=[])
        return dict(rows=[dict(date=row.date.date().isoformat(),pc=float(row.pm25),stations=int(row.station_count),
                               source_hash=row.source_sha256)
                          for row in checked.itertuples() if isfinite(row.pm25) and row.pm25>=0])
    if fields['mode']!='replay' or not (region and fields.get('window') and fields.get('criterion')
                                      and fields.get('priority') and plan(fields)):
        return None
    from clicomap.data_access.regional_forecast import END, REGIONS, START, load
    if region not in REGIONS:
        raise ValueError('이 지역에는 연결된 6지역 보관 예측·관측 쌍이 없습니다. 다른 지역의 예측을 대신 적용하지 않습니다.')
    days = period_days(fields['window'])
    if days[0] < pd.Timestamp(START) or days[-1] > pd.Timestamp(END):
        raise ValueError(f'보관 점예측의 대상일은 {START}~{END}입니다. 공고와 관측은 과거 기록으로 별도 조회할 수 있습니다.')
    try:
        frame,lineage,_ = load()
    except (OSError,ValueError,KeyError):
        raise ValueError('검증된 보관 예측·관측 파일을 불러오지 못했습니다. 예산상 시행 일수는 따로 볼 수 있습니다.') from None
    selected = frame.loc[frame.region.eq(region)&frame.horizon.eq(1)&frame.model.eq('timestral_pm')
                         &frame.date.between(*fields['window'])].sort_values('date')
    if not pd.DatetimeIndex(selected.date).equals(days):
        raise ValueError('선택 기간에 보관 예측·관측이 빠진 날이 있습니다. 보유 기간 안에서 완비된 범위를 알려주세요.')
    return dict(rows=[dict(date=r.date.date().isoformat(),horizon=1,predicted=r.predicted,observed=r.observed,previous=r.previous)
                      for r in selected.itertuples()], archive_hash=lineage['source_hashes']['paired-forecasts.parquet'])


def _won(value):
    return f'{value:,}원'


def build(fields, question, evidence=None):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = fields['mode']
    if mode=='history' and fields.get('place',{}).get('code')!='31140':
        raise ValueError('이 두 공고와 관측을 대조할 때는 울산 남구를 지정해 주세요.')
    fixed = plan(fields)
    inputs = [_input('대상 지역',fields['place']['name'])] if 'place' in fields else []
    if 'budget' in fields and mode!='history':
        inputs.append(_input('공통 예산 상한',fields['budget'],'원'))
    if mode!='history':
        inputs.extend(_input(RESPONSE_ACTIONS[key]+' 하루 비용',value,'원/일') for key,value in sorted(fields.get('costs',{}).items()))
    metrics = []; tables = {}; sources = []; proof = []
    limits = ['비용은 입력한 조치별 하루 지출을 사용합니다. 실제 지출·감축량·건강편익은 별도 자료가 필요합니다.']
    title = {'plan':'고농도 대응의 동시 시행 예산','history':'울산 남구 비상저감조치 공고와 관측',
             'replay':'고농도 대응 예산과 미탐·오탐 비용'}[mode]
    summary = '같은 날짜에 경유차 제한과 사업장 가동조정을 각각 시행할 때의 조건을 확인합니다.'
    scope = True
    if mode=='plan' and fixed:
        days,rate,remaining = (fixed[key] for key in ('days','day_cost','remaining'))
        summary = f'두 조치를 같은 날 시행하면 하루 {_won(rate)}입니다. 예산으로 최대 {days:,}일, 지출 {_won(fixed["spent"])}, 잔액 {_won(remaining)}입니다.'
        if fields.get('costs_confirmed'):
            summary += ' 두 금액은 하루 지출 가정으로 적용했습니다.'
        metrics = [_metric('동시 시행 가능 일수',days,'일'),_metric('동시 시행 하루 비용',rate,'원/일'),_metric('남는 예산',remaining,'원')]
        a,b = (fields['costs'][key] for key in ACTIONS)
        proof = [('하루 두 조치 비용',f'{a:,} + {b:,} = {rate:,} 원'),
                 ('동시 시행 상한',f'⌊{fields["budget"]:,} ÷ {rate:,}⌋ = {days:,} 일'),
                 ('남는 예산',f'{fields["budget"]:,} − {days:,} × {rate:,} = {remaining:,} 원')]
        scope = False
    elif mode=='replay' and evidence is not None:
        combined = compare(fields,evidence,fixed)
        budget = fields['budget']
        criterion = f'{fields["criterion"]["threshold"]:g}㎍/㎥ {RULE_LABELS[fields["criterion"]["operator"]]}'
        inputs += [_input('비교 날짜',' ~ '.join(fields['window'])),_input('평가 기준',criterion),
                   _input('단독 시행 우선 조치',RESPONSE_ACTIONS[fields['priority']]),
                   _input('예측 시점','전날 관측까지의 보관 점예측',basis='검증된 연구 원장',
                          source='6지역 지역별 예측 검증 원장')]
        for key,response in combined.items():
            label = STRATEGIES[key]; s=response['stats']
            tables.setdefault('운영안 비교',[]).append({
                '운영안':label,'관측 고농도일':s['high'],'미대응 고농도일':s['unserved'],
                '예측 미탐일':s['counts']['미탐'],'예산 부족 고농도일':s['unserved']-s['counts']['미탐'],
                '미탐일 집행액(원)':s['spending']['미탐'],
                '예측 오탐일':s['counts']['오탐'],'오탐일 집행액(원)':s['spending']['오탐'],
                '총 집행액(원)':s['spent']})
            tables[label+' · 날짜별 모의'] = [
                {'날짜':r['date'],'점예측':r['forecast'],'관측':r['observed'],'판정':r['classification'],
                 '대응':', '.join(RESPONSE_ACTIONS[a] for a,status in r['actions'].items() if status=='responded') or '없음',
                 '미대응 사유':{'rule':'예측 기준 미충족','budget':'예산 부족'}.get(r['reason'],''),
                 '가정 지출(원)':r['spent_krw'],'잔액(원)':r['remaining_krw']} for r in response['days']]
            false_days = [r for r in response['days'] if r['classification']=='오탐']
            by_action = [sum(r['actions'][a]=='responded' for r in false_days) for a in ACTIONS]
            cost_parts = ' + '.join(f'{count} × {fields["costs"][a]:,}' for a,count in zip(ACTIONS,by_action,strict=True))
            proof.extend([(label+' 미대응 고농도일',f'{s["high"]} − {s["high"]-s["unserved"]} = {s["unserved"]} 일'),
                          (label+' 집행액',f'{budget:,} − {budget-s["spent"]:,} = {s["spent"]:,} 원'),
                          (label+' 오탐일 집행액',f'{cost_parts} = {s["spending"]["오탐"]:,} 원')])
        a,b = (combined[key]['stats'] for key in STRATEGIES)
        summary = (f'고농도 {a["high"]}일 중 동시안은 {a["unserved"]}일, 하루 한 조치안은 {b["unserved"]}일에 대응하지 못했습니다. '
                   f'동시안 {_won(a["spent"])}, 하루 한 조치안 {_won(b["spent"])}입니다.')
        metrics = [_metric('동시안 미대응 고농도일',a['unserved'],'일'),_metric('한 조치안 미대응 고농도일',b['unserved'],'일'),
                   _metric('동시안 모의 지출',a['spent'],'원'),_metric('한 조치안 모의 지출',b['spent'],'원')]
        limits += ['예측 적중 여부는 관측 기준으로 판정합니다. 미탐일에 집행하지 않은 비용은 0원이며 피해나 사후 대응 비용은 자료가 필요합니다.',
                   '같은 날 두 조치는 하루 비용 전액이 있을 때 시행합니다. 하루 한 조치안은 우선 조치를 시도하고 예산이 부족하면 다음 조치를 확인합니다.',
                   '보관 점예측을 이용한 모의이며 공식 발령 이력과는 별도로 표시합니다. 당시 자료 공개 시각은 검증 범위 밖입니다.']
        sources = [dict(title='에어코리아 확정 관측 자료', url=OBS_URL)]
        scope = False
    elif mode=='history':
        observations = {row['date']:row for row in evidence['rows']}
        tables['실제 발령 공고와 당일 관측'] = [
            {'시행일':row['date'],'공고 등록일':row['posted'],'정책 시간대':'06:00~21:00 KST','차량':row['traffic'],
             '공공기관 2부제':row['public_fleet'],'사업장':row['industry'],
                 '울산 남구 당일 24시간 평균 PM2.5(㎍/㎥)':observations.get(row['date'],{}).get('pc'),
             '관측 포함 측정소':observations.get(row['date'],{}).get('stations')} for row in NOTICE]
        proof = [('확인한 발령 일수','1월 6일 1건 + 1월 7일 1건 = 2 일')]
        metrics = [_metric('확인한 발령 일수',2,'일','에어코리아 발령 공고')]
        for row in NOTICE:
            if item:=observations.get(row['date']):
                label = row['date']+' 24시간 관측'
                metrics.append(_metric(label,item['pc'],'㎍/㎥','시군구 도시대기 확정 관측'))
                proof.append((label,f'시군구 관측 원장 · 유효 측정소 {item["stations"]}곳 · {item["pc"]:.2f} ㎍/㎥'))
        inputs.append(_input('확인한 공고 기간','2023-01-06 ~ 2023-01-07',basis='공개 공고',source=NOTICE[0]['url']))
        sources = [dict(title=row['date']+' 발령 공고',url=row['url'],raw_sha256=row['sha256']) for row in NOTICE]
        sources.append(dict(title='에어코리아 확정 관측 자료',url=OBS_URL))
        summary = '울산은 1월 6일과 7일 모두 비상저감조치가 발령됐습니다. 6일에는 대상 5등급 차량 제한, 7일에는 휴일 차량 제한 미시행이 공고됐습니다.'
        limits += ['공고 시간은 06:00~21:00, 농도는 울산 남구 24시간 평균입니다. 공고는 시설별 이행 강도나 비용을 증명하지 않습니다.',
                   '확인한 두 날짜를 표시합니다. 그 밖의 날짜의 발령 여부는 이 목록으로 판단할 수 없습니다.']
        scope = False
    if proof:
        tables['대입식'] = [dict(항목=label,계산식=expression) for label,expression in proof]
    if mode=='replay' and scope:
        for label,value in (('비교 날짜',' ~ '.join(fields.get('window',[]))),
                            ('평가 기준',fields.get('criterion') and f'{fields["criterion"]["threshold"]:g}㎍/㎥ {RULE_LABELS[fields["criterion"]["operator"]]}'),
                            ('우선 조치',RESPONSE_ACTIONS.get(fields.get('priority')))):
            if value: inputs.append(_input(label,value))
    return _envelope(KIND,title,summary,metrics,[],inputs,dict(method=METHOD,scope_pending=scope,
                     source_snapshot={'sources':sources},proof=[list(row) for row in proof]),limits,
                     adapter_request=dict(fields=fields,question=question,evidence=evidence),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('고농도 대응의 비용·관측과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    def entry(item):
        value = item['value']
        formatted = f'{value:,}' if type(value) is int else f'{value:,.2f}' if type(value) is float else value
        return EquationValue(item['label'],(formatted+' '+item['unit']).strip())
    inputs = [entry(row) for row in result['inputs']]
    outputs = [entry(row) for row in result['metrics']]
    proof = result['document']['proof']
    mode = result['adapter_request']['fields']['mode']
    if mode=='replay' and proof:
        inputs = [EquationValue('예산과 일당',' · '.join(i.label+' '+i.expression for i in inputs[1:4])),
                  EquationValue('기간과 판정 기준',' · '.join(i.expression for i in inputs[4:6])),
                  *inputs[:1],*inputs[6:]]
        a,b = result['tables']['운영안 비교']
        proof = [*[proof[index] for index in (0,3,1,4)],
                 ('오탐일 집행액 · 동시안 / 한 조치안',proof[2][1]+' / '+proof[5][1])]
        outputs.append(EquationValue('오탐일 집행액 · 동시안 / 한 조치안',
                                     f'{_won(a["오탐일 집행액(원)"])} / {_won(b["오탐일 집행액(원)"])}'))
    return (inputs[:5] or [EquationValue('계산 대상',result['title'])],
            [EquationValue(*row) for row in proof] or [EquationValue('계산 구조',METHOD)],
            outputs or [EquationValue('검토 상태','입력 확인 중')])
