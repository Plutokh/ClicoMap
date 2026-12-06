"""Seal the lifecycle schedule and separate financial results from other metrics."""

from copy import deepcopy

from clicomap.data_access.lifecycle_references import DISCOUNT, PPS_ASSETS, PPS_SOURCE, PPS_TITLE
from clicomap.planning.asset_lifecycle import DOMAINS, INPUTS, PERSPECTIVES, evaluate, field_spec, receipt_label
from clicomap.planning.documents import fingerprint


KIND='asset_lifecycle'
TITLE='장비 교체와 종료 비용의 현재가치'
METHOD='같은 평가 기간과 불변가격에서 연도별 설치·운영·교체·철거 비용 및 종료 회수액을 할인합니다.'
SOURCES=(
    dict(title='KDI 공공투자관리센터 · 비용, 잔존가치와 민감도 분석',url='https://pimac.kdi.re.kr/study/study_view.jsp?pub_no=2355'),
    dict(title='KDI · 현재가치의 분석 시점과 이전지출 구분',url='https://pimac.kdi.re.kr/guide/15989_2.pdf'),
)
LIMITS=[
    '입력한 불변가격 기준의 비용 비교입니다. 적용 할인율은 사용자가 지정하며, 해당 사업의 예타 지침 또는 지급 실적으로 해석하지 않습니다.',
    '설치는 0년, 교체와 나머지 지출은 각 해 말에 둡니다. 평가기간이 끝나는 해에는 신규 장비를 교체하지 않습니다.',
    '연간 필터비는 가동 연도마다 반영합니다. 회당 교체 방식은 다음 가동기간이 있는 시점에 교체하며 장비 교체 직전·종료 직전은 건너뜁니다.',
    '사용자가 적은 종료 회수액을 할인해 비용에서 뺍니다. 회계 장부가는 원가·감가상각 정보로 별도 표시합니다. 입력하지 않은 항목은 비용 합계 범위에 포함되지 않습니다.',
    '가동 중 연간 감축량을 입력하면 가동 연수와 곱합니다. 주소만 같아도 주민 노출이나 건강편익을 가정하지 않습니다.',
]


def shown(number,digits=0):
    return f'{number:,.{digits}f}'.rstrip('0').rstrip('.') if digits else f'{number:,.0f}'


def _component_rows(options):
    values=[]
    for name,option in options.items():
        row=option['components']
        values.append({'대안':name,'설치':row['initial'],'장비 교체':row['replacement'],'기타 운영':row['operating'],
                       '필터':row['filter'],'철거':row['demolition'],'회수(차감)':row['residual'],
                       '순비용 현재가치':option['pv_net_cost']})
        if 'savings' in row:
            values[-1]['연간 '+receipt_label(option['conditions'])+'(차감)의 현재가치']=row['savings']
    return values


def build(fields,question,pending=None,*,work=None):
    options,missing = work if work is not None else evaluate(fields)
    metrics,inputs,overview,timeline=[],[],[],[]
    sources=list(SOURCES)
    if 'region_name' in fields:
        inputs.append(dict(label='대상 지역',value=fields['region_name'],unit='',basis='대화로 지정',source='사용자'))
    if fields.get('constant_prices'):
        inputs.append(dict(label='물가 기준',value='물가 상승 제외',unit='',basis='사용자 지정',source='대화'))
    if fields.get('perspective')=='city' and fields.get('city_flows') in ('confirmed','costs'):
        inputs.append(dict(label='재정 범위',value='사용자가 확인한 시비 지출과 절감',unit='',basis='사용자 지정',source='대화'))
    for key,value in fields.items():
        name = key[2:] if key.startswith(('a_','b_')) else key
        if name=='life_reference':
            item, years = PPS_ASSETS[value]
            title,unit=field_spec(key.removesuffix('_reference'))
            inputs.append(dict(label=title,value=years,unit=unit,basis='조달청 행정 내용연수 참고',
                               source=f'{item} · {value} · {PPS_TITLE}'))
            if not any(source['url']==PPS_SOURCE for source in sources):
                sources.append(dict(title=PPS_TITLE,url=PPS_SOURCE))
            continue
        if name=='discount_reference':
            title,unit=field_spec('discount')
            inputs.append(dict(label=title,value=DISCOUNT['percent'],unit=unit,basis='예비타당성조사 지침 참고',source=DISCOUNT['title']))
            sources.append(dict(title=DISCOUNT['title'],url=DISCOUNT['url']))
            continue
        if name not in INPUTS:
            continue
        title,unit=field_spec(key)
        if name=='annual_savings' and fields.get(key.removesuffix(name)+'annual_cash_basis',fields.get('annual_cash_basis'))=='revenue':
            title=title.replace('지출 절감액','운영 수입')
        basis='회계 참고 · 현금흐름 제외' if name=='book' else '사용자가 지정한 비교 조건'
        inputs.append(dict(label=title,value=value,unit=unit,basis=basis,source='대화 또는 사업 자료 입력'))
    perspective=PERSPECTIVES[fields.get('perspective','equipment')]
    mass_unit='kg '+fields['pollutant'] if 'pollutant' in fields else 'kg'
    summary=[]
    for name,option in options.items():
        value=option['pv_net_cost']
        summary.append(f"{name} **{shown(value)}원**")
        metrics.extend((
            dict(label=name+' 순비용 현재가치',value=value,unit='원',basis=perspective),
            dict(label=name+' 가동기간',value=option['active_years'],unit='년',basis='입력한 만료 후 운영 방식'),
        ))
        if option['cumulative_effect'] is not None:
            metrics.append(dict(label=name+' 분석기간 감축량',value=option['cumulative_effect'],unit=mass_unit,basis='입력 연간 감축량 × 가동 연수'))
        conditions=option['conditions']
        annual='회차별 적용' if 'filter_cost' in conditions else conditions.get(
            'annual_om',conditions.get('annual_other_om',0)+conditions.get('annual_filter',0))
        row={'대안':name,'가동(년)':option['active_years'],'장비 교체 연도':' · '.join(str(r['year']) for r in option['rows'] if r['replaced']) or '없음',
             '연간 운영비(원)':annual,'순비용 현재가치(원)':value}
        if 'undiscounted_net_cost' in option:
            face=option['undiscounted_net_cost']
            row['미할인 순지출(원)']=face
            metrics.append(dict(label=name+' 미할인 순지출',value=face,unit='원',basis=perspective+' · 같은 가격 가정의 합계'))
            summary[-1]=f'{name} 미할인 순지출 **{shown(face)}원**, 순지출 현재가치 **{shown(value)}원**'
        if option['cumulative_effect'] is not None:
            row['기간 감축('+mass_unit+')']=option['cumulative_effect']
        overview.append(row)
        for entry in option['rows']:
            inflow='운영 수입' if conditions.get('annual_cash_basis')=='revenue' else '절감'
            fiscal={inflow+'(원)':entry['savings']} if 'savings' in entry else {}
            if 'undiscounted_net_cost' in option:
                fiscal['미할인 순지출(원)']=entry['cost_krw']-entry['receipts_krw']
            timeline.append({'대안':name,'연도':entry['year'],'설치(원)':entry['initial'],'교체(원)':entry['replacement'],
                             '운영(원)':entry['operating'],'필터(원)':entry['filter'],'철거(원)':entry['demolition'],'회수(원)':entry['residual'],
                             **fiscal,'가동':'가동' if entry['active'] else '해당 없음','순비용 현재가치(원)':-entry['present_net_krw']})
    delta=None
    if set(options)=={'A안','B안'}:
        delta=options['B안']['pv_net_cost']-options['A안']['pv_net_cost']
        metrics.append(dict(label='B안−A안 순비용 차이',value=delta,unit='원',basis='같은 분석기간과 비용 관점'))
        summary.append(f"B안은 **{shown(abs(delta))}원 {'더 높음' if delta>0 else '더 낮음'}**" if delta else '두 안의 비용이 같습니다.')
        a_years,b_years=(options[name]['active_years'] for name in ('A안','B안'))
        if a_years!=b_years:
            summary.append(f'가동기간은 A안 {a_years}년, B안 {b_years}년입니다.')
    text=' · '.join(summary) if summary else '기간, 수명, 비용을 확인하면 같은 시점의 값으로 비교할 수 있습니다.'
    if missing and options:
        text+=' · 나머지 대안의 조건을 확인 중입니다.'
    if any(key.endswith('life_reference') for key in fields):
        text+=' 조달청 내용연수를 교체 시점의 참고값으로 사용했습니다.'
    if 'discount_reference' in fields:
        text+=f" 할인율은 예타 지침의 연 {DISCOUNT['percent']:g}%를 적용했습니다."
    tables={'대안별 비용과 가동':overview,'비용 구성별 현재가치(원)':_component_rows(options),'연도별 비용과 회수액':timeline}
    doc=dict(version='asset-lifecycle-v1',method=METHOD,options=options,missing=missing,delta=delta,source_snapshot={'sources':sources})
    limitations=LIMITS
    if len(sources)>len(SOURCES):
        limitations=[*LIMITS, '조달청 내용연수는 행정상 물품 기준입니다. 장비의 실제 수명, 법정 교체 시점 또는 정책 감축효과를 판정하는 값과 구분합니다.',
                     '예타 할인율은 일반 장비 비용의 비교 가정으로 사용합니다. 공식 예비타당성조사 결과나 민간 자본비용과 구분합니다.']
    title=DOMAINS[fields.get('domain','equipment')]+'의 현재가치'
    if fields.get('fixed_cashflow'):
        title=('시비 부담' if fields.get('perspective')=='city' else '사업 지출')+'의 미할인 합계와 현재가치'
        limitations=[*limitations,'미할인 합계와 현재가치에 같은 불변가격 금액을 사용합니다. 연간 운영비와 지출 절감액은 가동 연도의 말에 반영합니다.',
                     '장비 수명을 따로 주지 않았다면 입력한 평가 기간의 현금흐름을 사용합니다. 시비 지출 절감은 입력한 재정 항목입니다.']
    if any(option['conditions'].get('annual_cash_basis')=='revenue' for option in options.values()):
        limitations=[*limitations,'연간 운영 수입은 운영비를 차감하기 전의 수입으로 보고, 같은 회계 범위의 현금 유입으로 반영합니다.']
    result=dict(kind=KIND,title=title,summary=text,metrics=metrics,
                inputs=inputs,tables=tables,rows=[],limitations=limitations,document=doc,
                adapter_request=dict(fields=deepcopy(fields),question=question,pending=pending))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if build(request['fields'],request['question'],request['pending'])!=result:
        raise ValueError('장비 현금흐름과 저장한 비용 결과가 일치하지 않습니다.')
