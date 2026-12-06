"""Show public demand context and replayable shuttle calculations side by side."""

from collections import defaultdict
from datetime import date
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from clicomap.planning.tourist_shuttle import ARMS, FIELDS, KIND, PARKING, evaluate, monthly_schedule, survey
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


SOURCE_PATH = Path(__file__).resolve().parents[2]/'data/tourist_shuttle/2026-11-22/haeundae-2025.json'
SOURCE_HASH = '211b6d5ab9d73abfabe89ccda2b371eab4a53f0410df66eb83443152e6b56f2a'
BEACH = dict(title='해운대구 · 해운대해수욕장 일별 방문객 2025',url='https://www.data.go.kr/data/15037510/fileData.do')
PARK = dict(title='부산시설공단 · 공영주차장 시설과 실시간 주차',url='https://www.data.go.kr/data/15157490/openapi.do')
OSIRIA = dict(title='부산광역시 · 오시리아 관광단지 전기 셔틀',url='https://www.busan.go.kr/nbtnewsBU/1696876')
BID = dict(title='창원시 · 진해군항제 옐로라인 셔틀 입찰 공고',url='https://www.g2b.go.kr/pn/pnp/pnpe/UntyAtchFile/downloadFile.do?bidPbancNo=R26BK01387091&bidPbancOrd=000&fileSeq=2&fileType=&prcmBsneSeCd=03')
METHOD = '달력상 운행일에 수요와 편도 공급의 작은 값을 적용하고, 승용차 대체 주행의 배기관 배출과 셔틀 배기관 배출을 비교합니다.'
VALIDATION = '승객 설문은 셔틀이 없었다면 승용차를 탔을 응답을 분리합니다. 같은 날짜·시간대·주차장을 맞춘 입차 자료로 변화 방향을 대조합니다.'
LIMITS = [
    '일 단위 정원은 편도 운행과 승객 수요의 합계이며, 방향·회차별 과밀을 확인하려면 운행별 관측이 필요합니다.',
    '운행을 쉬어도 연 고정비는 유지되고 실제로 피할 수 있는 운행일당 변동비만 절감됩니다. 유료안 수요와 실수취 평균 운임은 각각 입력합니다.',
    '전기 셔틀은 주행 중 직접 배기관 배출만 0입니다. 발전 배출, 타이어·도로 재비산, 지역 농도와 건강은 별도 범위입니다.',
    '해수욕장 방문객에는 모든 접근수단이 섞입니다. 개장 밖 날짜의 방문객·셔틀 탑승·승용차 대체 비중을 이 집계에서 추정하지 않습니다.',
    '주차장 실시간 점유는 입차 횟수와 다릅니다. 주차장의 전후 차이는 축제·날씨·주차 이동 등을 별도 통제하기 전까지 사업의 인과효과로 해석할 수 없습니다.',
]


@lru_cache(maxsize=1)
def public_observations():
    raw=SOURCE_PATH.read_bytes()
    if sha256(raw).hexdigest()!=SOURCE_HASH:
        raise ValueError('해운대 일별 방문객 참고자료 지문을 확인해 주세요.')
    data=json.loads(raw)
    return data['source_sha256'],tuple((date.fromisoformat(day),volume) for day,volume in data['rows'])


def has_beach_reference(place):
    return place == '부산광역시 해운대구'


def _observations_monthly(observations):
    buckets=defaultdict(list)
    for day,visits in observations:
        buckets[day.isoformat()[:7]].append((day,visits))
    return [{'월':month,'관측 시작':rows[0][0].isoformat(),'관측 끝':rows[-1][0].isoformat(),
             '공표 일수':len(rows),'개장기간 방문객(명)':sum(v for _,v in rows),
             '그중 토·일 방문객(명)':sum(v for day,v in rows if day.weekday()>=5)} for month,rows in buckets.items()]


def _measure(label,value,unit,formula):
    return dict(label=label,value=value,unit=unit,expression=f'{formula} = {n(value)} {unit}')


def _boarding(label,arm):
    cap,peak,off=(arm[key] for key in ('capacity','peak_demand','off_pct'))
    high=f"{n(arm['peak_days'])} × min({n(peak)},{n(cap)})" if arm['peak_days'] else '0'
    low=f"{n(arm['off_days'])} × min({n(peak)} × {n(off)}%,{n(cap)})" if arm['off_days'] else '0'
    return _measure(label,arm['boarding'],'인통행',high+' + '+low)


def _arm_outputs(fields, arms):
    outputs=[]
    if 'pause' in arms:
        paid,paused=arms['paid'],arms['pause']
        if None not in (paid['net'],paused['net']):
            outputs.append(_measure('휴업 시 순지출 절감',paid['net']-paused['net'],'원',f"{n(paid['net'])} − {n(paused['net'])}"))
        if None not in (paid['saved'],paused['saved']):
            outputs.append(_measure('휴업 시 포기하는 '+fields['species']+' 감축',paid['saved']-paused['saved'],'kg',
                                    f"{n(paid['saved'])} − {n(paused['saved'])}"))
        if outputs:
            return outputs
    for key,arm in arms.items():
        label=ARMS[key]
        gross,days,cost,net,revenue=(arm[name] for name in ('gross_fixed','days','day_cost','net','revenue'))
        if net is not None:
            money=f'{n(gross)} + {n(days)} × {n(cost)} − {n(revenue)}'
            outputs.append(_measure(label+' 순지출',net,'원',money))
        if arm['saved'] is not None:
            car_km=arm['car_vkt']
            shuttle=days*arm['shuttle_g_per_day']
            outputs.append(_measure(label+' '+fields['species']+' 순감축',arm['saved'],'kg',
                                    f"({n(car_km)} × {n(fields['factor'])} − {n(shuttle)}) ÷ 1,000"))
        if net is None and arm['saved'] is None and arm['boarding'] is not None:
            outputs.append(_boarding(label+' 예상 탑승',arm))
    return outputs[:4]


def _schedule_tables(arms,fields):
    limit=fields.get('budget')
    totals=[]
    monthly=[]
    for key,arm in arms.items():
        net=arm['net']
        totals.append({'대안':ARMS[key],'전체 운행일':arm['days'],'성수기 운행일':arm['peak_days'],
                       '비수기 운행일':arm['off_days'],'예상 탑승(인통행)':arm['boarding'],
                       '회피 승용차 주행(km)':arm['car_vkt'],'직접 배기관 순감축(kg)':arm['saved'],
                       '총지출(원)':arm['gross'],'실수취 운임(원)':arm['revenue'],'순지출(원)':net,
                       '순지출 예산 내':net<=limit if None not in (net,limit) else None})
        monthly.extend({'월':row['month'],'대안':ARMS[key],'운행일':row['days'],'성수기 운행일':row['peak_days'],
                        '예상 탑승(인통행)':row['boarding'],'회피 승용차 주행(km)':row['car_vkt'],
                        '직접 배기관 순감축(kg)':row['saved']} for row in arm['rows'])
    return {'대안별 비용과 감축':totals,'월별 탑승과 순감축':monthly} if arms else {}


def _intermediates(fields,arms):
    detail=[]
    for key,arm in arms.items():
        calculations=[]
        if arm['capacity'] is not None:
            calculations.append(_measure('하루 편도 수송 상한',arm['capacity'],'인통행',
                                         f"{n(fields['seats'])} × {n(fields['runs'])}"))
        if arm['boarding'] is not None:
            calculations.append(_boarding('연간 예상 탑승',arm))
        if arm['car_vkt'] is not None:
            calculations.append(_measure('승용차 회피 주행',arm['car_vkt'],'km',
                f"{n(arm['boarding'])} × {n(fields['car_share'])}% ÷ {n(fields['occupancy'])} × {n(fields['car_km'])}"))
        if arm['gross'] is not None:
            calculations.append(_measure('연간 총지출',arm['gross'],'원',
                f"{n(arm['gross_fixed'])} + {n(arm['days'])} × {n(arm['day_cost'])}"))
        if arm['revenue'] is not None:
            formula=f"round({n(arm['boarding'])} × {n(arm['rate'])})" if arm['rate'] else '무료 또는 실수취 운임 0원'
            calculations.append(_measure('연간 운임 수입',arm['revenue'],'원',formula))
        detail.extend({'대안':ARMS[key],'단계':entry['label'],'대입식과 결과':entry['expression']} for entry in calculations)
    return detail


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    public = has_beach_reference(fields.get('place'))
    raw_sha,observations=public_observations() if public else (None,())
    if fields.get('public_season') and (not public or fields.get('year')!=2025):
        raise ValueError('해운대해수욕장 2025년 개장일 달력은 해운대구의 2025년 평가에서만 적용할 수 있습니다.')
    mode=fields.get('mode','scenario')
    sources_for_inputs={}
    if fields.get('year_from_public'):
        sources_for_inputs['year']=('선택한 공개 개장 달력의 기록연도',BEACH['url'])
    if fields.get('survey_basis'):
        car,total=fields['survey_basis']
        sources_for_inputs['car_share']=('사용자가 양쪽에 적용한 자체 조사값',f'같은 지역의 사용자가 입력한 설문 {n(car)} / {n(total)} 인통행')
    validation_keys={'survey_total','survey_car',*PARKING}
    shown_keys=({'place',*validation_keys} if mode=='validation' else FIELDS.keys()-validation_keys)
    inputs=[_input(label,fields[key] if key!='peak' else f"{fields[key][0]}~{fields[key][-1]}월",unit,
                   *sources_for_inputs.get(key,())) for key,(label,unit) in FIELDS.items() if key in fields and key in shown_keys]
    if mode=='scenario' and fields.get('electric'):
        inputs.append(_input('전기 셔틀 직접 배기관 계수',0,'g/km','배기관 경계 · 순수 전기 차량'))
    if mode=='scenario' and 'listed_seats' in fields and 'seats' not in fields:
        inputs.append(_input('차량 표기 정원',fields['listed_seats'],'인승','운전자 제외 실제 승객 정원 확인 필요'))
    tables={}
    arms={}
    outputs=[]
    notes=[*LIMITS]
    method=VALIDATION if mode=='validation' else METHOD
    if not fields.get('place'):
        missing=('place',)
    elif mode=='validation':
        share,parking,missing=survey(fields)
        if share is not None:
            outputs.append(_measure('설문 승용차 대체 비중',share,'%',f"{n(fields['survey_car'])} ÷ {n(fields['survey_total'])} × 100"))
        if parking is not None:
            before,after,base_before,base_after=(n(fields[key]) for key in PARKING)
            outputs.append(_measure('대조 차감 대상 주차장 입차 감소',parking,'대',f'({before} − {after}) − ({base_before} − {base_after})'))
            inputs.append(_input('입차 대조 범위','같은 기간·요일·시간대·집계 기준','', '사용자가 비교 가능성 확인'))
        method=VALIDATION
    else:
        ref=[day for day,_ in observations] if fields.get('public_season') else ()
        peak=fields.get('peak',())
        schedule=monthly_schedule(fields['year'],peak,ref) if fields.get('year') and (peak or ref) else ()
        if ref:
            inputs.append(_input('성수기 대용 달력',f'{ref[0]}~{ref[-1]}','', '선택 적용 · 공표 개장일',BEACH['url']))
        arms,missing=evaluate(fields,schedule)
        if arms:
            inputs.append(_input('성수기/비수기 운행일',' · '.join(f"{ARMS[key]} {arm['peak_days']}/{arm['off_days']}일" for key,arm in arms.items()),'',
                                 '달력 산출 · 주말은 토·일'))
            outputs=_arm_outputs(fields,arms)
            tables.update(_schedule_tables(arms,fields))
            if trace:=_intermediates(fields,arms):
                tables['단계별 수치 대입']=trace
    if public:
        months=_observations_monthly(observations)
        tables['해운대 개장기간 방문객']=months
        tables['공개 셔틀 사업 참고']=[
            {'사례':'부산 오시리아 전기 셔틀','구분':'시범 운행 발표','운행 범위':'평일, 2개 노선, 전기버스 4대, 차량당 최대 승객 15명','공고 기초금액(원)':None},
            {'사례':'창원 진해군항제 옐로라인','구분':'2026년 입찰 공고','운행 범위':'4일, 300회, 45인승 이상','공고 기초금액(원)':53168650},
        ]
        notes.append('오시리아 운행 사양과 진해군항제 부가세 포함 공고 기초금액은 각 사업의 공개 참고입니다. 해운대 대안의 가격이나 계약 확정액으로 적용하지 않습니다.')
    summary=' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in outputs)
    if public and not summary:
        summary='해운대구 공개 원자료는 개장기간 86일, 방문객 9,994,915명을 집계했습니다.'
    if fields.get('electric') and not arms and mode=='scenario':
        summary+=' 전기 셔틀 직접 배기관 계수는 0g/km를 적용합니다.'
    if 'pause' in arms and len(outputs)==2 and all(key in arms for key in ('paid','pause')):
        before,after=arms['paid'],arms['pause']
        if None not in (before['net'],after['net'],before['saved'],after['saved']):
            skipped=[row['month'][5:]+'월' for row in after['rows'] if row['days']==0]
            summary+=f". 비수기 휴업일은 {before['days']-after['days']}일입니다." + (' 전월 휴업은 '+', '.join(skipped)+'입니다.' if skipped else '')
    if 'budget' in fields and arms and all(arm['net'] is not None for arm in arms.values()):
        eligible=[ARMS[key] for key,arm in arms.items() if arm['net']<=fields['budget']]
        summary+='. 순지출 한도 이내는 '+(', '.join(eligible)+'입니다.' if eligible else '없습니다.')
    sources=([BEACH,OSIRIA,BID] if public else [])+[PARK]
    doc=dict(mode=mode,method=method,work=dict(missing=missing,outputs=outputs,arms=arms),source_snapshot=dict(sources=sources,sha256=raw_sha))
    return _envelope(KIND,'관광 셔틀 · 전환 실적 확인' if mode=='validation' else '관광 셔틀 · 운행 대안 비교',
                     f'{summary.rstrip(".")}. {method}' if summary else method,
                     [_metric(row['label'],row['value'],row['unit'],'확정한 조건의 계산') for row in outputs],outputs,inputs,doc,notes,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    from clicomap.planning.documents import fingerprint

    request=result['adapter_request']
    actual=fingerprint({key:value for key,value in result.items() if key!='seal'})
    if actual!=result['seal'] or actual!=build(request['fields'],request['question'])['seal']:
        raise ValueError('관광 셔틀 적용 조건과 저장 계산식이 일치하지 않습니다.')


def columns(result):
    compact={
        '대상 지역':'지역','평가연도':'연도','성수기 월 범위':'성수기',
        '무료안 성수기 하루 수요':'성수기 일수요(무료)','유료안 성수기 하루 수요':'성수기 일수요(유료)',
        '무료안 연 고정비':'무료 고정비','무료안 운행일당 변동비':'무료 일변동비',
        '유료안 연 고정비':'유료 고정비','유료안 운행일당 변동비':'유료 일변동비',
        '유료안 실수취 평균 운임':'평균 수취운임','승용차 직접 배기관 배출계수':'승용차 계수',
        '전기 셔틀 직접 배기관 계수':'전기 셔틀 계수','대체 차량통행당 회피 거리':'건당 회피거리',
    }
    grouped=defaultdict(list)
    for row in result['inputs']:
        label,value,unit=(row[k] for k in ('label','value','unit'))
        group=('비용·운임' if any(token in label for token in ('고정비','변동비','운임','예산')) else
               '운영과 수요' if any(token in label for token in ('운행','수요','정원','달력')) else
               '승용차·배출' if any(token in label for token in ('배기관','승용차','회피')) else '비교 범위')
        shown=n(value) if type(value) in (int,float) and label!='평가연도' else str(value)
        grouped[group].append(f'{compact.get(label,label)} {shown}{unit}')
    inputs=[EquationValue(group,' · '.join(values)) for group,values in grouped.items()] or [EquationValue('정책 범위',result['title'])]
    work=result['document']['work']
    if not work['outputs']:
        values=' · '.join(FIELDS.get(key,('입차 집계 비교 가능성',''))[0] for key in work['missing'][:2])
        return inputs,[EquationValue('수치 계산 보류',result['document']['method'])],[EquationValue('확인할 조건',values or '조사 범위')]
    return (inputs,[EquationValue(row['label'],row['expression']) for row in work['outputs']],
            [EquationValue(row['label'],f"{n(row['value'])} {row['unit']}") for row in work['outputs']])
