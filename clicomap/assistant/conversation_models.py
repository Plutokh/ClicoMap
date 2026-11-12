"""Explicit model adapters consumed by both conversation and reporting."""
from copy import deepcopy
from datetime import date
import math

from clicomap.planning.documents import fingerprint
from .conversation_parse import LABELS

CAPABILITIES = [
    dict(id='forecast',label='농도 전망·예측 검증',description='보유 날짜의 PM2.5 전망·실제 관측 대조, Timestral 미세조정·고농도·계산비용 비교. 실시간 예보는 미연결',outputs=['과거 전망과 관측','예측 범위와 한계','기간별 모델 검증'],mode='auto'),
    dict(id='regional_iam',label='지역 대기·건강 평가',description='지역·기간·대상 집단을 확인. 공개 연간 공동 시나리오의 조건부 65세 이상 뇌혈관 사망 또는 새 사업의 자료 연결 검토',outputs=['권역별 농도·건강 근거','실제 자료와 이전 가정','신규 정책의 추가 검증 항목'],mode='auto'),
    dict(id='pathway',label='기간별 정책 실행계획',description='연차별 예산·설치·효과 지연·수명, 정책별 지출 상한과 전용 재원의 교부·잔액·이월·불용, 계정별 성과 분기. 공개 참고 또는 명시한 사업 입력으로 계산',outputs=['월별 비용·설치·공동 감축','시점별 목표·재원 계정 원장','입력 경우 안의 정수 최적화'],mode='auto'),
    dict(id='capacity',label='예산으로 지원할 수 있는 가구 수',description='가정용 LNG 보일러 지원금의 예산상 상한. 신청·적격·당초 계획과 부족액을 구분',outputs=['지원 물량 상한','재원별 잔액·부족액','공개 참고 단가와 사용자 설계 단가'],mode='auto'),
    dict(id='portfolio',label='예산별 실행 정책·조합',description='대형 경유버스 PM·NOx 장치와 가정용 LNG 보일러 지원. 공개 단가·물리계수로 실행 대수를 선택',outputs=['단일·복합 대안','정수 실행량·지원예산','물질별 목표·대표 절충안'],mode='auto'),
    dict(id='comparison', label='정책 후보 통합 비교', description='차량 운행제한·사업장 가동조정·전기차 전환·산업 저감시설', outputs=['9종 공동 배출 원장','물질별 목표·예산','정책별 순현재비용'],mode='auto'),
    dict(id='indoor', label='보완 검토 · 공공시설 실내 노출 보호',description='취약계층 이용시설 등의 환기·정화 운전 조건 비교. 지역 대기배출 저감과 다른 지표',outputs=['체적','조건부 실내 농도 시계열','전력비 차이'],mode='auto'),
    dict(id='voc', label='도료·용제 VOC',description='함유량·공기배출 물질수지와 국내 사업 산정자료',outputs=['함유 VOC','조건부 방출량','공개 산정'],mode='auto'),
    dict(id='shore',label='육상전력 운전 비교',description='자체 수요·부하별 제조사 곡선의 조건부 연료·에너지비·순NOx 비교와 나라호 2019~2023년 공개 기록',outputs=['부하별 연료·시간','운전 에너지비·NOx 목표','가정·전체 사업비 경계'],mode='auto'),
    dict(id='specialist',label='세부 정책 모델',description='보일러·히트펌프·차량군·도로 먼지·조리매연·농축산·과거 관측',outputs=['분야별 모델과 근거','입력 조건에 따른 계산'],mode='specialist')]


class NeedInput(ValueError):
    def __init__(self,prompt,choices=(),reason='계산에 필요한 조건을 확인합니다.',field=None):
        super().__init__(prompt);self.prompt=prompt;self.choices=list(choices);self.reason=reason;self.field=field


def _input(label,value,unit='',basis='사용자 입력(미검증)',source='질문·후속 응답'):
    return dict(label=LABELS.get(label,label),value=value,unit=unit,basis=basis,source=source)


def _metric(label,value,unit,basis='입력 조건의 모델 계산'):
    return dict(label=label,value=value,unit=unit,basis=basis)


def _envelope(kind,title,summary,metrics,rows,inputs,document,limitations,curve=None,*,adapter_request,tables=None,stages=None):
    from .policy_constraints import unpack
    from .constraint_intake import CONDITIONS
    waived=unpack(adapter_request['fields'].get('waived_conditions'))
    if waived:
        labels=', '.join(CONDITIONS[k][0] for k in sorted(waived))
        summary='이번 산정은 '+labels+'을 제외한 범위입니다. '+summary
        inputs=[*inputs,_input('사용자가 이번 계산 범위에서 제외한 제약',labels,'','명시적 범위 변경 · 제약을 충족했다는 뜻이 아님')]
        limitations=[*limitations,'이번 산정 범위에서 사용자가 제외한 조건: '+labels+'. 해당 조건까지 만족하는 실행 가능안으로 해석하지 않습니다.']
    released=unpack(adapter_request['fields'].get('released_nonincrease'))
    if released:
        labels=', '.join(sorted(released))+' 비증가 조건'
        summary='이번 산정은 '+labels+'을 제외한 범위입니다. '+summary
        inputs=[*inputs,_input('사용자가 제외한 물질 조건',labels,'','명시적 범위 변경 · 조건 충족 판정 아님')]
        limitations=[*limitations,'사용자가 제외한 '+labels+'은 이번 계산에서 충족 여부를 판정하지 않습니다.']
    result=dict(kind=kind,title=title,summary=summary,metrics=metrics,rows=rows,inputs=inputs,
        document=document,limitations=list(limitations),curve=curve or [],adapter_request=deepcopy(adapter_request))
    if tables is not None:result['tables']=tables
    if stages is not None:result['stages']=stages
    result['seal']=fingerprint(result)
    return result


def _required(f,keys,labels):
    for k in keys:
        if f.get(k) is None:raise NeedInput(labels[k]+'을 알려주세요.',reason='이 값은 근거 없이 추정하지 않습니다.')


def _comparison_request(f,r,question,today,*,require_effect=True):
    from clicomap.planning.policy_demo import assess,SERVICES
    from clicomap.reporting.policy_demo import summary,rows
    if r.get('capss') is None or r['capss'].empty:raise NeedInput('지역 배출 재고를 읽지 못했습니다. 자료를 준비한 뒤 다시 시도해 주세요.')
    if not f.get('group'):raise NeedInput('며칠 동안의 실행과 여러 해의 투자 중 어느 쪽을 검토할까요?',
        ['단기 실행으로 검토','장기 투자로 검토'])
    if not f.get('region'):raise NeedInput('어느 지역의 정책인가요? 시도와 시군구를 함께 알려주세요.',['서울 강남구','울산 남구','부산 해운대구'])
    traffic=None
    if f.get('traffic_scheme') and 'vehicle_restriction' in f.get('excluded_policies','').split('|'):
        raise NeedInput('선택한 2부제 정책을 비교에서 제외했습니다. 다른 정책을 자동으로 선택하지 않습니다. 새로 검토할 정책을 알려주세요.')
    from .traffic_intake import PARAMS
    if not f.get('traffic_scheme') and PARAMS.keys()&f.keys():
        raise NeedInput('명시한 대상·면제·준수·주행 조건은 현재 2부제 활동 시나리오에 연결되어 있습니다. 다른 정책에 같은 계수를 자동 적용하지 않습니다. 검토할 규제 방식과 적용할 활동 변화 근거를 확인해 주세요.')
    if {'traffic_scheme','traffic_week','traffic_months','traffic_recheck'}&f.keys():
        from .traffic_intake import prepare
        traffic=prepare(f)
    short=f['group']=='short';period=traffic['days'] if traffic else f.get('days' if short else 'years')
    if period is None:raise NeedInput('시행 일수를 알려주세요.' if short else '평가할 연수를 알려주세요.',
        ['이틀 동안','일주일 동안'] if short else ['향후 3년','향후 5년'])
    capss=r['capss'];base=int(f.get('base_year',max(capss.year)))
    if base not in set(capss.year):raise NeedInput('해당 배출 기준연도 자료가 없습니다. 보유 자료 기준으로 검토할까요?',['보유 배출 기준연도로 검토'])
    start=f.get('start') or (today if short else str(date.fromisoformat(today).year)+'-01-01')
    if f.get('reference_period'):start=f'{base+1}-01-01'
    if not short:
        d=date.fromisoformat(start)
        if not base<d.year<=d.year+int(period)-1<=base+5:
            raise NeedInput(f'보유 {base}년 재고의 장기 계산 범위는 {base+1}~{base+5}년입니다. 자료 기준 기간으로 조건부 비교할까요?',
                ['자료 기준 기간으로 비교'],reason='미래 배출량 예측 자료를 임의로 만들지 않습니다.')
        if (d.month,d.day)!=(1,1):raise NeedInput('장기 모델은 1월~12월의 온전한 연도를 비교합니다. 해당 연도 기준으로 계산할까요?',['연단위로 비교'])
    if require_effect and f.get('reduction_pct') is None and not f.get('illustrative'):
        raise NeedInput('어느 정도의 NOx 순감축 목표를 가정할까요? 운행제한 비율과 실제 배출 감축률은 다릅니다. 설명용 가정을 선택하면 목표 10%·20%, 초기비 5·10백만원, 반복 운영비 5·8백만원, 절감액 0으로 비교합니다.',
            ['설명용 목표·비용 가정 사용','감축 목표를 직접 입력할게요'])
    policy=f.get('policy');kinds=[k for k,v in SERVICES.items() if v['group']==f['group']]
    from .policy_constraints import unpack,LABELS as POLICY_LABELS
    excluded=unpack(f.get('excluded_policies'))
    if policy and SERVICES[policy]['group']!=f['group']:raise NeedInput('선택한 정책과 단기·장기 기간이 맞지 않습니다. 검토할 유형을 다시 알려주세요.',['단기 실행으로 검토','장기 투자로 검토'])
    selected=[kind for kind in ([policy] if policy else kinds) if kind not in excluded]
    if not selected:raise NeedInput('현재 비교에 연결된 정책 후보를 모두 제외했습니다. 제외 조건을 유지한 채 다른 분야의 자료·모형을 검토하거나 포함할 정책을 알려주세요.',reason='제외한 정책을 우선안으로 다시 선택하지 않습니다.')
    names={x['code']:x['name'] for x in r['regions']};candidates=[]
    if len(selected)==1:
        candidates.append(dict(id='baseline',name='추가 조치 없음',policy=selected[0],reduction_pct=0.,
            active_days=int(period) if short else 1,investment=0.,operating=0.,savings=0.,source='기준안 정의: 추가 정책·추가 집행비 없음. 기존 운영비가 0이라는 뜻은 아님.'))
    for i,kind in enumerate(selected):
        industry=kind.startswith('industrial');prefix='industrial_' if industry and (len(selected)>1 or excluded) else ''
        example_index=kinds.index(kind) if excluded else i
        pct=f.get(prefix+'reduction_pct',f.get('reduction_pct'))
        example=bool(f.get('illustrative')) and not traffic
        if example and pct is None:pct=[10.,20.][example_index]
        row=dict(id=kind,name=SERVICES[kind]['label'],policy=kind,reduction_pct=pct,
            active_days=int(period) if short else 1,source='사용자가 선택한 설명용 목표·비용 가정. 실제 효과/집행비 아님.' if example else '질문에서 명시한 순감축 목표·비용. 사용자 입력(미검증).')
        for key,vals in [('investment',[5.,10.]),('operating',[5.,8.]),('savings',[0.,0.])]:
            row[key]=f.get(prefix+key,vals[example_index] if example else None)
        candidates.append(row)
    request=dict(question=question,group=f['group'],region=f['region'],region_name=names[f['region']],base_year=base,
        start=start,days=int(period) if short else 1,years=1 if short else int(period),discount_pct=float(f.get('discount_pct',3)),
        price_year=int(f.get('price_year',date.fromisoformat(today).year)),budget_million=f.get('budget_million'),minimum_tonnes=f.get('minimum_tonnes'),
        objective=f.get('objective','max_reduction'),confirmed=True,candidates=candidates,
        source_note='사용자가 명시한 조건의 비교. 기준 재고 유지·일별 균등분배; 날짜·할인율·가격연도는 결과 조건에 공개. 설명용 가정은 사용자가 대화에서 선택한 때만 적용.')
    if traffic:
        request['schedule_version']='explicit_active_dates_v1'
        for row in candidates:
            row['active_dates']=traffic['active_dates'];row['active_days']=len(traffic['active_dates'])
        request['source_note']+=' 명시한 달력과 시행 요일의 날짜만 집계.'
        if f.get('traffic_scheme'):request['source_note']+=' 2부제:50% 번호판 제한 설계×대상 비중×비면제 비중×준수율×순주행 반응. 대상 배출 구성·활동당 계수 일정 가정이며 실증 감축률 아님.'
    inputs=[_input('지역',names[f['region']]),_input('배출 기준연도',base,'년','공개 배출 재고','CAPSS·자료 버전 참조'),
        _input('시작일',start,'','사용자 입력' if f.get('start') else '평가 달력의 출발값'),_input('평가기간',int(period),'일' if short else '년'),
        _input('할인율',request['discount_pct'],'%','사용자 입력' if 'discount_pct' in f else '표시한 기본 가정'),
        _input('가격 기준연도',request['price_year'],'년','사용자 입력' if 'price_year' in f else '표시한 기본 가정'),
        _input('총지출 예산',f.get('budget_million'),'백만원','미설정' if f.get('budget_million') is None else '사용자 입력')]
    if excluded:
        inputs.append(_input('비교에서 제외한 정책',', '.join(POLICY_LABELS[k] for k in sorted(excluded)),'','사용자 제외 조건 · 현재 연결 후보 안에서 비교'))
        request['source_note']+=' 사용자 제외 정책: '+', '.join(POLICY_LABELS[k] for k in sorted(excluded))+'. 다른 분야 전체를 최적화한 결과가 아닙니다.'
    for row in candidates:
        for k,label,unit in [('reduction_pct','순감축 목표','%'),('investment','초기비','백만원'),('operating','반복 운영비','백만원/일' if short else '백만원/년'),('savings','반복 절감액','백만원/일' if short else '백만원/년')]:
            inputs.append(_input(row['name']+' '+label,row[k],unit,'미확보' if row[k] is None else '명시한 가정',row['source']))
    if traffic:
        inputs.extend([_input('시행 종료일',traffic['end']),_input('실제 시행일',len(traffic['active_dates']),'일','명시한 요일·달력에서 산술 계산'),
            _input('시행 요일','월~금 · 공휴일도 포함' if f['traffic_week']=='weekdays' else '매일')])
        if f.get('traffic_scheme'):
            inputs.extend([_input('제한 번호판 비율',50,'%','2부제 설계 정의 · 실제 배출 효과 아님'),
                _input('조건부 도로 활동 감소',traffic['activity_pct'],'%','설계·참여·면제·준수·주행 반응의 곱 · 실증 효과 아님')])
        inputs.extend(_input(k,v,'%','사용자 입력(미검증)' if k in f else '사용자가 선택한 예비 가정') for k,v in traffic['parameters'].items())
    return request,inputs


def _comparison_v1(f,r,question,today):
    """Replay earlier saved single-pollutant envelopes without migration."""
    from clicomap.planning.policy_demo import assess
    from clicomap.reporting.policy_demo import summary,rows
    request,inputs=_comparison_request(f,r,question,today)
    doc=assess(r['capss'],request,r.get('versions',{}));metrics=[]
    for x in doc['candidates']:
        if x['id']=='baseline':continue
        metrics.extend([_metric(x['name']+' NOx',x['reduction_tonnes'],'t','입력한 순감축 목표의 조건부 환산'),
            _metric(x['name']+' 순현재비용',x['net_present_cost_million'],'백만원','미확보 비용은 미산출')])
    return _envelope('comparison','정책 후보 비교',summary(doc),metrics,rows(doc),inputs,doc,[doc['limitation'],doc['cost_basis']],adapter_request=dict(fields=f,question=question,today=today))


def comparison(f,r,question,today):
    from clicomap.planning.integrated_policy import assess,CONDITIONS
    from clicomap.reporting.integrated_policy import summary,species_rows,candidate_rows,matrix_rows
    from clicomap.scenarios.emission_inventory import SPECIES
    from .conversation_parse import SPECIES_KEYS
    joint=r.get('joint');prepared=r
    if joint is not None:
        import pandas as pd
        prepared=dict(r)
        old=r['capss'].loc[r['capss'].year.ne(joint['version']['year'])] if 'year' in r['capss'] else pd.DataFrame()
        prepared['capss']=pd.concat([old,joint['inventory']],ignore_index=True)
    request,inputs=_comparison_request(f,prepared,question,today,require_effect=False)
    inputs=[x for x in inputs if not x['label'].endswith(' 순감축 목표')]
    primary=f.get('primary_pollutant','NOx')
    from .conversation_parse import RATE_FIELDS
    traffic=None
    if f.get('traffic_scheme'):
        from .traffic_intake import prepare
        traffic=prepare(f)
    if not traffic and not f.get('illustrative') and not (RATE_FIELDS|{'reduction_pct','industrial_reduction_pct','activity_pct','industrial_activity_pct','vehicle_activity_pct'})&f.keys():
        raise NeedInput('효과를 계산할 시행 강도를 알려주세요. 예: 차량 활동20% 감소, 사업장 활동10% 감소. 차량은 규제 대상·면제·준수·주행 변화, 사업장은 대상 시설·가동시간·방지시설 운전 조건이 필요합니다. 초기 집행비·일 운영비·절감액과 출처도 따로 확인합니다. 활동당 배출 일정의 예비 계산이며 실제 효과·비용 자료를 자동 생성하지 않습니다. 물질별 순감축률을 알고 있다면 직접 입력하거나 설명용 가정으로 동작만 살펴볼 수 있습니다.',
            ['설명용 목표·비용 가정 사용','감축 목표를 직접 입력할게요'])
    request.update(primary_pollutant=primary,minimum_tonnes_by_pollutant={},
        boundary_note='동일 지역·평가기간의 정책 대상 부문 보고 배출 소계. 영역 외 전력·통행 전이 효과는 미평가.')
    if f.get('minimum_tonnes') is not None:request['minimum_tonnes_by_pollutant'][primary]=f['minimum_tonnes']
    for species,key in SPECIES_KEYS.items():
        if f.get(key+'_minimum_tonnes') is not None:request['minimum_tonnes_by_pollutant'][species]=f[key+'_minimum_tonnes']
    for species,value in request['minimum_tonnes_by_pollutant'].items():
        inputs.append(_input(species+' 최소 감축 목표',value,'t','사용자 제약 조건','대표 물질과 별개로 적용하는 동시 목표'))
    for row in request['candidates']:
        industrial=row['policy'].startswith('industrial')
        prefix='industrial_' if industrial else 'vehicle_'
        effects={}
        for species,key in SPECIES_KEYS.items():
            if row['id']=='baseline':
                effects[species]=dict(method='unaffected',source=row['source']);continue
            pct=None if traffic and not industrial else f.get(prefix+key+'_pct',f.get(key+'_pct'))
            common=traffic['activity_pct'] if traffic and not industrial else f.get(prefix+'activity_pct',f.get('activity_pct'))
            if pct is None and species=='NOx' and not (traffic and not industrial):
                legacy_prefix='industrial_' if industrial and not f.get('policy') else ''
                pct=f.get(legacy_prefix+'reduction_pct',f.get('reduction_pct'))
                if pct is None and common is None:pct=row['reduction_pct']
            if pct is not None:entry=dict(method='rate',reduction_pct=pct,source=row['source']+' '+species+' 물질별 입력값.')
            elif common is not None:entry=dict(method='shared_activity',reduction_pct=common,source='사용자가 명시한 활동 감소. 모든 물질의 활동당 배출·구성 일정, 우회·회피·반동 없음 가정. 실제 효과 아님.')
            else:entry=dict(method='unassessed',source='이 정책의 '+species+' 효과 근거 미입력')
            effects[species]=entry
            inputs.append(_input(row['name']+' '+species+' 순감축률',entry.get('reduction_pct'),'%','미평가' if entry['method']=='unassessed' else '명시한 가정',entry['source']))
        row['effects']=effects
        row.pop('reduction_pct',None)  # Only the species evidence is operative in this contract.
    stock=prepared['capss'];versions=dict(r.get('versions',{}))
    if joint is not None and request['base_year']==joint['version']['year']:
        stock=joint['inventory'];versions['integrated_inventory']=joint['version']
    doc=assess(stock,request,versions);metrics=[]
    for x in doc['candidates']:
        if x['id']=='baseline':continue
        metrics.extend([_metric(x['name']+' '+primary,x['reductions'][primary],'t','물질별 공동 원장 중 선택한 판단 지표'),
            _metric(x['name']+' 순현재비용',x['net_present_cost_million'],'백만원','정책별 한 번 계산·미확보 비용은 미산출')])
    inputs.append(_input('추천 대표 물질',primary,'','명시한 기준' if 'primary_pollutant' in f else '표시한 기본 기준','다른 물질의 결과는 공동 원장에 함께 표시'))
    inputs.append(_input('배출 재고 범위','보고 상세값의 지역·부문 소계','','공개 배출 추정·완전성 미확인','상세 빈칸·해상 미배분 보존, 현장 실측 감축 아님'))
    answer=summary(doc)
    if traffic:
        row=next(x for x in doc['candidates'] if x['id']!='baseline')
        value=row['reductions'][primary]
        amount=f'{value:,.3f}t' if value is not None else '추가 배출자료 필요'
        answer=f"{request['region_name']}에서 {request['start']}~{traffic['end']} 중 {len(traffic['active_dates'])}일 시행하는 2부제의 조건부 {primary} 배출 감축량은 {amount}입니다. 비용은 입력한 항목만 계산합니다.\n\n* 주의사항: 공개 연간 도로배출 재고에 확인한 활동·참여 가정을 적용한 예비 추정입니다. 실제 정책 효과나 대기농도 감소를 검증한 결과가 아닙니다."
    return _envelope('comparison','정책 후보 통합 비교',answer,metrics,species_rows(doc),inputs,doc,
        [*CONDITIONS,'백만원·동일 가격연도 불변가격. 정책비 한 번 계산, 예산은 절감액 차감 전 총지출.'],
        adapter_request=dict(fields=f,question=question,today=today),tables={'정책·비용 비교':candidate_rows(doc),'물질별 순감축량 (t · 음수는 증가)':matrix_rows(doc)},stages=doc['stages'])


def indoor(f,r,question,today):
    from clicomap.planning.indoor_schedule import assess
    from clicomap.reporting.indoor_schedule import summary,result_rows
    if 'indoor' not in r:raise NeedInput('실내 정화 근거 자료를 읽지 못했습니다. 자료를 준비한 뒤 다시 시도해 주세요.')
    f=deepcopy(f)
    if f.get('illustrative'):
        defaults=dict(volume_m3=150.,initial_ug_m3=35.,outside_ug_m3=35.,hours=8.,air_h=.5,penetration=1.,deposition_h=.1,source_ug_h=0.,base_cadr=0.,policy_cadr=300.)
        for k,v in defaults.items():f.setdefault(k,v)
    if f.get('area_m2') is not None and f.get('height_m') is not None:f['volume_m3']=f['area_m2']*f['height_m']
    required=['volume_m3','initial_ug_m3','outside_ug_m3','hours','base_cadr','policy_cadr']
    labels=dict(volume_m3='실 체적(m³) 또는 면적(m²)과 높이(m)',initial_ug_m3='시작 실내 PM2.5 농도(µg/m³)',outside_ug_m3='실외 PM2.5 농도(µg/m³)',hours='평가할 시간',base_cadr='기준 유효 CADR(m³/h)',policy_cadr='대안 유효 CADR(m³/h)')
    missing=next((k for k in required if f.get(k) is None),None)
    if missing:raise NeedInput(labels[missing]+'을 알려주세요. 값이 없다면 가상의 조건으로 먼저 살펴볼 수 있습니다.', ['설명용 실내 조건 사용'])
    if any(f.get(k) is None for k in ('air_h','penetration','deposition_h','source_ug_h')):
        raise NeedInput('환기율·통과율·침착·실내 발생량이 필요합니다. 환기 0.5/h·통과율 1·침착 0.1/h·발생 0의 가정을 사용하거나 실제 값을 알려주세요.', ['보조 실내 조건을 가정해 계산'])
    segment=dict(label='입력한 일정 운전',hours=f['hours'],occupied=True,outside_ug_m3=f['outside_ug_m3'],source_ug_h=f['source_ug_h'],deposition_h=f['deposition_h'],
        evidence='가정',note='질문·대화에서 명시한 일정 조건. 실제 관측 검증 없음.')
    for prefix in ('base','policy'):
        segment.update({prefix+'_air_h':f['air_h'],prefix+'_penetration':f['penetration'],prefix+'_cadr_m3h':f[prefix+'_cadr'],prefix+'_power_w':f.get(prefix+'_power_w')})
    req=dict(question=question,space_note='질문에 명시된 공간·농도와 대화에서 선택한 가정의 조건부 계산. 면적×높이가 있으면 체적을 산술 유도. 현장 인과효과가 아님.',
        volume_evidence='가정',initial_evidence='가정',reference_house_id=None,volume_m3=f['volume_m3'],initial_ug_m3=f['initial_ug_m3'],segments=[segment],
        price_krw_kwh=f.get('tariff'),price_note='사용자가 명시한 동일 기간 원/kWh 시나리오. 실제 고지서 요금제 미검증.' if f.get('tariff') is not None else '',confirmed=True)
    doc=assess(r['indoor'],req);x=doc['result']
    inputs=[_input(k,v,{'area_m2':'m²','height_m':'m','volume_m3':'m³','hours':'h','base_cadr':'m³/h','policy_cadr':'m³/h'}.get(k,''),
        '면적×높이의 산술 유도' if k=='volume_m3' and 'area_m2' in f and 'height_m' in f else '명시한 가정' if f.get('illustrative') else '사용자 입력(미검증)') for k,v in sorted(f.items()) if k not in ('illustrative','reference_period')]
    return _envelope('indoor','실내 정화 조건 비교',summary(doc),[_metric('계산한 공간 체적',f['volume_m3'],'m³','면적×높이 또는 직접 입력'),
        _metric('기준 평균 PM2.5',x['base_mean_ug_m3'],'µg/m³'),_metric('대안 평균 PM2.5',x['policy_mean_ug_m3'],'µg/m³'),
        _metric('전력비 절감',x['energy_cost_saving_krw'],'원')],result_rows(doc),inputs,doc,[doc['method'],'완전혼합·일정 계수의 모델 계산이며 실제 정화효과·건강편익은 미검증입니다.'],doc['curve'],adapter_request=dict(fields=f,question=question,today=today))


def voc(f,r,question,today):
    from clicomap.planning.voc import assess
    from clicomap.reporting.voc import summary,result_rows
    if 'voc' not in r:raise NeedInput('VOC 근거 자료를 불러오지 못했습니다.')
    source=r['voc'];material=any(k in f for k in ('quantity','base_quantity','policy_quantity','base_content','policy_content'))
    if material:
        if f.get('budget_million') is not None and f.get('voc_scope')!='material_only':
            raise NeedInput('이 현장의 실제 설치·운영비가 없어 예산 내 투자 가능성이나 최적 규모를 판정하지 못합니다. 원래 예산을 보존하고 물질수지만 별도로 비교할까요?',['전체 사업비 판단과 별도로 VOC 물질수지만 비교'])
        from .conversation_parse import SPECIES_KEYS
        targets={species:f[key+'_minimum_tonnes'] for species,key in SPECIES_KEYS.items() if f.get(key+'_minimum_tonnes') is not None}
        if f.get('minimum_tonnes') is not None:
            if not f.get('primary_pollutant'):raise NeedInput('최소 감축 목표가 어느 물질의 조건인지 알려주세요. VOC 함유량과 공기방출량·PM2.5는 다른 지표입니다.')
            targets[f['primary_pollutant']]=f['minimum_tonnes']
        if set(targets)-{'VOC'}:raise NeedInput(', '.join(sorted(set(targets)-{'VOC'}))+' 목표는 보존했지만 이 물질수지로 충족을 판정할 수 없습니다. 함유 VOC 감소를 다른 물질의 감축으로 대체하지 않습니다.')
        quantities={prefix:f.get(prefix+'_quantity',f.get('quantity')) for prefix in ('base','policy')}
        for prefix,label in [('base','기준'),('policy','대안')]:
            if quantities[prefix] is None:raise NeedInput(label+' 용제 사용량을 L 또는 kg로 알려주세요. 반대편 사용량을 자동 복사하지 않습니다.',field=prefix+'_quantity')
        _required(f,['base_content','policy_content','voc_basis'],dict(base_content='기준 제품 함유량',policy_content='대안 제품 함유량',voc_basis='함유량 단위(g/L 또는 질량%)'))
        expected_unit='L' if f['voc_basis']=='volume' else 'kg'
        for prefix,label in [('base','기준'),('policy','대안')]:
            unit=f.get(prefix+'_quantity_unit',f.get('quantity_unit'))
            if unit and unit!=expected_unit:raise NeedInput(label+' 사용량 단위와 함유량 단위체계가 맞지 않습니다. g/L에는 L, 질량%에는 kg 사용량을 알려주세요. 밀도 없이 kg과 L를 자동 환산하지 않습니다.',field=prefix+'_quantity')
        if targets and any(f.get(key) is None for key in ('base_airborne','policy_airborne')):
            raise NeedInput('VOC 감축 목표는 함유량이 아니라 조건부 공기방출량의 변화와 비교합니다. 기준·대안 공기배출분율을 각각 %로 알려주세요. 미확보 분율을100%로 두지 않습니다.')
        s=dict(label='같은 사용·작업 범위의 용제 전환',evidence='가정',note='질문에 명시한 사용량·함유량·분율. 실제 측정 검증 없음.')
        for prefix in ('base','policy'):s.update({prefix+'_basis':f['voc_basis'],prefix+'_quantity':quantities[prefix],prefix+'_content':f[prefix+'_content'],prefix+'_airborne_pct':f.get(prefix+'_airborne')})
        req=dict(question=question,mode='material_scenario',record_id=None,segments=[s],context_note=('기준·대안의 별도 명시 사용량에 따른 물질수지.' if {'base_quantity','policy_quantity'}&f.keys() else '동일한 명시 사용량의 기준·대안 물질수지.')+' 공기배출분율이 없으면 함유량만 산출.',incremental_cost_krw=None,cost_note='',confirmed=True)
    else:
        if not f.get('year'):raise NeedInput('공개 VOC 사업의 어느 연도를 검토할까요?',['2023년 자동차 도장 VOC','2024년 건축 도료 VOC'])
        prefixes={'auto':'auto','construction':'building','printing':'ink','laundry':'laundry'}
        prefix=prefixes.get(f.get('voc_program'))
        if not prefix:raise NeedInput('어떤 VOC 사업의 공개 산정자료를 볼까요?',['자동차 도장 VOC','건축 도료 VOC','인쇄 VOC','세탁 VOC'])
        rid=prefix+'-'+str(int(f['year']))
        if rid not in {x['id'] for x in source['records']['records']}:raise NeedInput('해당 사업·연도 조합은 확보하지 못했습니다. 다른 공개 기록을 선택해 주세요.',['2023년 자동차 도장 VOC','2024년 건축 도료 VOC'])
        req=dict(question=question,mode='record_review',record_id=rid,segments=[],context_note='선택한 원문 연도·코호트의 산정 검토. 새 지역 전용·실측 인과효과 아님.',incremental_cost_krw=None,cost_note='',confirmed=True)
    doc=assess(source,req);x=doc['result'];metrics=[]
    if material:
        metrics=[_metric('기준 함유 VOC',x['base_contained_voc_kg'],'kg','사용량×함유량의 물질수지'),_metric('대안 함유 VOC',x['policy_contained_voc_kg'],'kg','사용량×함유량의 물질수지'),
            _metric('공기방출 VOC 감소',x['conditional_air_voc_change_kg'],'kg','배출분율이 없으면 미산출')]
        text=summary(doc)
        if not x['complete']:text=f"함유 VOC는 기준 {x['base_contained_voc_kg']:,.3g}kg, 대안 {x['policy_contained_voc_kg']:,.3g}kg입니다. 공기배출분율이 없어 대기 방출량 변화는 미산출입니다."
    else:
        text=summary(doc);metrics=[_metric('원문 발표 변화',x['reported_change_kg_per_year'],'kg/년','공개 사업 산정'),_metric('표시 입력 재계산',x['recalculated_change_kg_per_year'],'kg/년','원문 입력·식의 재계산')]
    extra={}
    if material and targets:
        target=targets['VOC']*1000;passed=x['conditional_air_voc_change_kg']>=target-1e-9
        extra['tables']={'명시 목표의 판정':[{'물질':'VOC','최소 공기방출 감축(kg)':target,'조건부 공기방출 변화(kg)':x['conditional_air_voc_change_kg'],'판정':'조건부 충족' if passed else '미충족'}]}
        text=('명시 VOC 목표를 분율 가정하에 조건부 충족합니다. ' if passed else '명시 VOC 공기방출 감축 목표에 미달합니다. 목표 충족안으로 추천하지 않습니다. ')+text
    if material and f.get('budget_million') is not None:text='원래 예산의 실행 가능성과 별도로 물질수지만 비교했습니다. '+text
    return _envelope('voc','VOC 함유·방출량 검토',text,metrics,result_rows(doc),[_input(k,v) for k,v in sorted(f.items())],doc,
        [doc['method'],'함유량 감소와 공기배출량·PM2.5·오존·건강편익은 다른 지표입니다.'],adapter_request=dict(fields=f,question=question,today=today),**extra)


def shore(f,r,question,today):
    if f.get('shore_mode')=='load_scenario_v1':
        from .shore_scenario import evaluate
        return evaluate(f,r,question,today)
    from clicomap.planning.shore_power import assess,FIELDS
    from clicomap.reporting.shore_power import summary
    if 'shore' not in r:raise NeedInput('항만 공개 근거를 읽지 못했습니다.')
    from .policy_constraints import nara_reference_allowed
    if not nara_reference_allowed(question):raise NeedInput('요청하신 항만·선박의 사업에 다른 선박인 나라호의 연간 기록을 자동 전용하거나 대체해 계산하지 않습니다. 해당 현장의 선석별 접안시간, 보조엔진 출력·부하, 실제 전력 접속률, 전력·연료 단가와 설치·운영비를 먼저 맞춰야 합니다. 확보한 현장 자료나 검토할 대상 선석·선박 범위를 알려주세요.',reason='개별 선박의 공개 기록 조회와 다른 항만 전체의 정책 효과를 구분합니다.')
    if not f.get('year'):raise NeedInput('나라호 공개 기록의 연도를 선택해 주세요.',['나라호 2023년 공개 기록 보기','나라호 2022년 공개 기록 보기','나라호 2019년 공개 기록 보기'])
    year=int(f['year'])
    if not 2019<=year<=2023:raise NeedInput('확보된 나라호 기록은 2019~2023년입니다. 어느 연도로 볼까요?',['나라호 2023년 공개 기록 보기','나라호 2022년 공개 기록 보기'])
    req=dict.fromkeys(FIELDS);req.update(question=question,profile_use='published_case',site_note='나라호의 선택한 원문 연간 전력·요금 기록 조회. 다른 항만의 사업효과 아님.',year=year,
        fuel_method='none',price_basis='none',load_segments=[],price_note='',shore_cost_note='',grid_note='',confirmed=True,proxy_confirmed=False)
    doc=assess(r['shore'],req);ref=next(x for x in r['shore']['case']['records'] if x['year']==year)
    unit=ref['electricity_krw']/ref['shore_kwh']
    return _envelope('shore','나라호 육상전력 공개 기록',summary(doc),[_metric('보고 전력량',ref['shore_kwh'],'kWh','공개 연간 기록'),
        _metric('보고 전기요금',ref['electricity_krw'],'원','공개 연간 기록'),_metric('전력당 보고 요금',unit,'원/kWh','보고 요금÷전력량·일반 요금제 단가 아님')],
        [dict(연도=year,전력_kWh=ref['shore_kwh'],요금_원=ref['electricity_krw'],전력당_보고요금=unit)],
        [_input('선박·범위','나라호 연간 기록','','공개자료','자료 버전 참조'),_input('연도',year,'년','공개자료')],doc,
        ['전력당 보고 요금은 같은 기록의 산술비이며 새 사업의 전력단가·설치비·전체 운영비가 아닙니다.','PM2.5·건강편익·현장 감축량으로 확장하지 않습니다.'],adapter_request=dict(fields=f,question=question,today=today))


from .portfolio import portfolio
from .support_requirements import evaluate as support_requirements
from .calendar_policy import evaluate as calendar_policy
from .support_capacity import evaluate as support_capacity
MODELS={'comparison':comparison,'portfolio':portfolio,'indoor':indoor,'voc':voc,'shore':shore,'requirements':support_requirements,'calendar':calendar_policy,'capacity':support_capacity}


def validate_result(result):
    if not isinstance(result,dict):raise ValueError('계산 결과를 확인하세요.')
    if result.get('kind')=='stack_mass':
        from .stack_mass_question import validate_result as check_stack
        return check_stack(result)
    if result.get('kind')=='exhaust_balance':
        from clicomap.reporting.exhaust_balance import validate_result as check_exhaust
        return check_exhaust(result)
    if result.get('kind')=='road_treatment':
        from clicomap.reporting.road_treatment import validate_result as check_treatment
        return check_treatment(result)
    if result.get('kind')=='road_observation':
        from clicomap.reporting.road_observation import validate_result as check_road_observation
        return check_road_observation(result)
    if result.get('kind')=='road_cleaning_study':
        from clicomap.reporting.road_cleaning_study import validate_result as check_cleaning_study
        return check_cleaning_study(result)
    if result.get('kind')=='road_hourly_case':
        from clicomap.reporting.road_hourly_case import validate_result as check_hourly
        return check_hourly(result)
    if result.get('kind')=='industry_reference':
        from clicomap.reporting.industrial_installation import validate_result as check_industry
        return check_industry(result)
    if result.get('kind') == 'incinerator_reference':
        from clicomap.reporting.incinerator_reference import validate_result as check_incinerator
        return check_incinerator(result)
    if result.get('kind')=='forecast':
        from clicomap.reporting.forecast_outlook import validate_result as check_forecast
        return check_forecast(result)
    if result.get('kind')=='forecast_review':
        from clicomap.reporting.forecast_review import validate_result as check_review
        return check_review(result)
    if result.get('kind')=='regional_iam':
        from .regional_iam_conversation import validate_result as check_iam
        return check_iam(result)
    if result.get('kind')=='pathway':
        from clicomap.reporting.policy_pathways import validate_result as check_pathway
        return check_pathway(result)
    if result.get('adapter_request',{}).get('fields',{}).get('unmodeled_conditions'):
        raise ValueError('미연결 제약이 남은 요청을 조건 충족 수치 결과로 표시할 수 없습니다.')
    if result.get('kind')!='shore' and result.get('adapter_request',{}).get('fields',{}).get('evidence_preference')=='observed_only':
        raise ValueError('실측만 사용 요청을 대용 가정의 정책효과 계산으로 표시할 수 없습니다.')
    unsigned=deepcopy(result);seal=unsigned.pop('seal',None)
    if fingerprint(unsigned)!=seal:raise ValueError('계산 기록이 변경되었습니다. 다시 계산해 주세요.')
    doc=result['document'];kind=result['kind']
    if kind=='comparison':
        if doc['kind']=='integrated_policy_comparison':from clicomap.planning.integrated_policy import validate
        else:from clicomap.planning.policy_demo import validate
        validate(doc)
    elif kind=='shore':
        from clicomap.planning.shore_power import validate
        validate(doc)
    elif kind=='requirements':
        from clicomap.planning.support_requirements import validate
        validate(doc)
    elif kind=='capacity':
        from clicomap.planning.support_capacity import validate
        validate(doc)
    elif kind=='calendar':
        if doc.get('model')=='feasibility_calendar_policy_v1':from clicomap.planning.feasibility_calendar_policy import validate
        elif doc.get('model')=='inventory_calendar_policy_v1':from clicomap.planning.inventory_calendar_policy import validate
        elif doc.get('model')=='earmarked_calendar_policy_v1':from clicomap.planning.funded_calendar_policy import validate
        else:from clicomap.planning.calendar_policy import validate
        validate(doc)
    elif kind=='portfolio':
        if doc.get('model')=='fixed_execution_effects_v1':from clicomap.planning.fixed_policy import validate
        else:from clicomap.planning.policy_portfolio import validate
        validate(doc)
    elif kind in ('indoor','voc'):
        if kind=='indoor':from clicomap.planning.indoor_schedule import assess
        else:from clicomap.planning.voc import assess
        data=dict(records=doc['reference_snapshot'],manifest=doc['source_snapshot'],versions=doc['data_versions'])
        if assess(data,doc['request'])!=doc:raise ValueError('계산 기록과 입력이 다릅니다.')
    else:raise ValueError('지원하지 않는 계산 기록입니다.')
    if any(not math.isfinite(m['value']) for m in result['metrics'] if type(m['value']) in (int,float)):raise ValueError('결과 숫자의 범위를 확인하세요.')
    # Bind titles, metrics, input provenance, rows and curves to the same native
    # calculation, even if somebody recomputes the outer accidental-change seal.
    if kind=='comparison':
        import pandas as pd
        columns=None if doc['kind']=='integrated_policy_comparison' else ['sgg_code','year','sector','nox_tpy']
        resources=dict(capss=pd.DataFrame(doc['baseline'],columns=columns),
            regions=[dict(code=doc['request']['region'],name=doc['request']['region_name'])],versions=doc['versions'])
    elif kind in ('portfolio','requirements','calendar','capacity'):
        material=doc['source_snapshot']
        if kind=='calendar' and 'inventory_fuel_facts' in material:
            from clicomap.planning.inventory_fuel_proxy import replay_material
            material=replay_material(doc)
        resources=dict(portfolio=material,regions=[dict(code=doc['request']['region'],name=doc['request']['region_name'])])
        if kind=='calendar':
            resources['seasonal']=dict(profile=doc['source_snapshot']['profile'],versions=doc['source_snapshot']['seasonal_versions'])
            if 'inventory_fuel_facts' in material:resources['inventory_fuel_proxy']=dict(facts=material['inventory_fuel_facts'],versions=material['inventory_fuel_versions'])
    elif kind=='shore':resources={'shore':doc['source_snapshot']}
    else:resources={kind:dict(records=doc['reference_snapshot'],manifest=doc['source_snapshot'],versions=doc['data_versions'])}
    gateway=result['adapter_request']
    adapter=_comparison_v1 if kind=='comparison' and doc['kind']=='policy_demo_comparison' else MODELS[kind]
    if adapter(gateway['fields'],resources,gateway['question'],gateway['today'])!=result:
        raise ValueError('표시 결과와 입력·모델 재계산이 다릅니다.')
    return result
