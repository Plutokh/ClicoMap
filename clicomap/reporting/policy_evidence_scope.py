"""Show what each source can establish before joining a policy's evidence."""

from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_evidence_scope import coverage
from clicomap.planning.forecast_review_focus import METHODS, label, validate as validate_focus
from .worked_model import EquationValue, _matched


KIND = 'policy_evidence_scope'
VERSION = 'policy_evidence_scope_v1'
INTENTS = {'causality','health_assumptions','evidence_chain','versions','coverage'}
OH = 'https://doi.org/10.4178/epih.e2025028'
JEONG = 'https://doi.org/10.5572/KOSAE.2026.42.2.306'
BENMAP = 'https://www.epa.gov/benmap/how-benmap-ce-estimates-health-and-economic-effects-air-pollution'


def _period(value):
    return '~'.join(value) if value else '겹치는 기간 없음'


def _chain():
    return [
        {'단계':'하루 앞 농도 예측','확인 가능한 것':'같은 지역·대상일의 PM2.5 예측과 관측을 대조합니다.',
         '다음 계산에 필요한 자료':'지역·대상일·예측 시점·관측 단위에 맞는 쌍'},
        {'단계':'정책으로 인한 농도 변화','확인 가능한 것':'같은 기상·배경조건에서 정책 배출 시나리오의 차이를 평가합니다.',
         '다음 계산에 필요한 자료':'같은 지역·기간의 정책 시행/미시행 배출·농도 쌍 또는 신뢰할 수 있는 대조 설계'},
        {'단계':'건강영향·편익','확인 가능한 것':'정책 노출 차이와 적용 가능한 역학계수로 기대 위험 변화를 환산합니다.',
         '다음 계산에 필요한 자료':'대상 연령·지역·기간의 노출 차이, 인구, 기저 발생률, 역학계수. 화폐 편익에는 가치와 가격연도'},
    ]


def _health_material():
    from clicomap.data_access.regional_iam import load_regional_iam

    evidence,_ = load_regional_iam()
    sources = {source['id']:source for source in evidence['sources']+evidence['reused_sources']}
    health, chemistry = evidence['health'], evidence['chemistry']
    risk = health['rr_per_10_ug_m3']
    health_text = f"{health['age_min']}세 이상 · 뇌혈관질환 {health['icd10']} · 12개월 이동평균 PM2.5 10µg/m³당 HR {risk['central']:.3f} (95% CI {risk['low']:.3f}~{risk['high']:.3f})"
    return dict(chemistry=dict(period=chemistry['meteorology_year'],inventory=chemistry['inventory_year'],
                               title=chemistry['model'],doi=chemistry['doi'],sha256=sources['jeong2026']['sha256']),
                cohort=dict(window='2010~2019년',title='Oh 등(2025) · 표 3 Model 4',doi=sources['oh2025']['doi'],
                            sha256=sources['oh2025']['sha256'],description=health_text),
                transfer=dict(year=health['demographic_year'], baseline=health['baseline_per_100000_year'],
                              price_year=evidence['valuation']['price_year'], source_id=evidence['id'],
                              revision=fingerprint(evidence)))


def _assumptions(material):
    transfer = material['transfer']
    return [
        {'구분':'연구의 노출·결과','확인한 내용':material['cohort']['description'],
         '근거 위치':'Oh 등(2025) 연구방법 · 표 3 Model 4'},
        {'구분':'연구의 교란 조정','확인한 내용':'개인 특성과 거주지역 지표를 보정했습니다. 개인 흡연·음주·신체활동 및 미측정 교란은 남아 있습니다.',
         '근거 위치':'Oh 등(2025) 연구방법과 논의의 한계'},
        {'구분':'연구의 노출 측정 한계','확인한 내용':'9 km 격자 모사로 거주지 노출을 배정했습니다. 개별 노출의 오분류 가능성이 있습니다.',
         '근거 위치':'Oh 등(2025) 노출 자료와 논의의 한계'},
        {'구분':'ClicoMap의 이전 가정','확인한 내용':f"연간 농도 변화가 {transfer['year']}년 인구에도 유지된다고 가정합니다. 전 연령 노출 변화와 전국 기저 사망률 {transfer['baseline']:g}/10만명·년을 권역의 65세 이상에 적용합니다.",
         '근거 위치':'ClicoMap 지역 통합평가 자료의 건강·제한 항목'},
    ]


def _coverage_text(doc, focus):
    sample = doc['coverage']
    count_unit = '구·일 쌍' if doc['request']['region']=='SEOUL25' else '일'
    request_basis = '기간 미지정으로 보유 원장 전체' if sample['using_entire_archive'] else '요청 기간'
    text=(f"{doc['request']['region_name']}에서 {request_basis} {_period(sample['requested'])}를 확인했습니다. "
          f"로컬 학습·선택·구간 보정은 {doc['forecast']['calibration_end']}까지이며, 보유 예측·관측 쌍은 {sample['paired_rows']:,}{count_unit}입니다. "
          f"이 중 {label(focus)}에 해당하는 표본은 **{sample['selected_rows']:,}{count_unit}**입니다.")
    if sample['eligible_days'] < sample['requested_days']:
        outside = sample['requested_days']-sample['eligible_days']
        text += (f" 보유 기간에 포함된 요청 날짜는 {sample['eligible_days']:,}일, 그 밖은 {outside:,}일입니다. "
                 f"요청 기간과 로컬 개발 기간은 {sample['requested_development_days']:,}일 겹칩니다.")
    if not sample['region_count']:
        text += ' 해당 지역의 검증된 예측·관측 쌍은 이 원장에서 확인되지 않습니다.'
    return text+' 사전학습 자료 중복과 운영 시점의 자료 입수 여부는 별도 확인이 필요합니다.'


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    required = {'intent','region','region_name','window','focus','prior'}
    if set(fields)!=required or fields['intent'] not in INTENTS:
        raise ValueError('검증 근거에 적용할 지역·질문 유형을 확인하세요.')
    intent = fields['intent']
    focus = validate_focus(fields['focus'])
    rows = _chain()
    tables = {'근거별 역할과 추가 입력':rows}
    inputs = [_input('검토 지역',fields['region_name'] or '지역 지정 전','','사용자가 밝힌 범위')]
    doc = dict(model=VERSION,request=fields,source_snapshot={'sources':[]})
    metrics = []
    if intent in ('coverage','versions'):
        from clicomap.data_access.forecast_review import load

        frame,lineage = load()
        doc['forecast'] = lineage
        files = [{'자료':'/'.join(file.split('/')[-3:]),'SHA256':digest}
                 for file,digest in ((path.replace('\\','/'),digest) for path,digest in lineage['source_hashes'].items())
                 if file.endswith('/paired_forecasts.parquet')]
        tables['짝을 맞춘 예측·관측 원장 지문'] = files
        periods = [('로컬 출력부 학습',_period(lineage['head_train'])),('출력부 선택',_period(lineage['head_selection'])),
                   ('구간 보정',_period(lineage['calibration'])),('보유 예측·관측',_period(lineage['eligible_dates']))]
        tables['예측 자료 날짜와 버전'] = [{'항목':name,'값':value} for name,value in [*periods,('검증 원장',lineage['version'])]]
        inputs.extend(_input(name,value,'','동결 예측·관측 연구 원장',lineage['version']) for name,value in periods)
        if intent=='coverage':
            if not fields['region']:
                raise ValueError('예측·관측 표본을 셀 시도·시군구 또는 서울 25구 전체를 알려주세요.')
            sample = coverage(frame,lineage,fields['region'],fields['window'],focus)
            doc['coverage'] = sample
            inputs.extend([_input('요청 기간',_period(sample['requested']),'','보유 원장 전체' if sample['using_entire_archive'] else '사용자 입력'),
                           _input('채점 표본 기준',label(focus),'','관측값 기준',METHODS[focus['reference']])])
            unit = '구·일 쌍' if fields['region']=='SEOUL25' else '일'
            metrics = [_metric('보유 원장의 겹치는 기간',sample['eligible_days'],'일','달력 일수'),
                       _metric('관측 기준 충족 표본',sample['selected_rows'],unit,'같은 지역·날짜와 지정 관측 조건의 예측·관측 쌍'),
                       _metric('로컬 학습·선택·보정과 겹친 표본',sample['evaluated_development_pairs'],unit,'사전학습 중복과 별도')]
            tables['표본과 날짜 구분'] = [{'항목':name,'값':value} for name,value in [
                ('요청 달력일',sample['requested_days']),('요청 구간 중 로컬 개발 기간',sample['requested_development_days']),
                ('보유 기간 중 짝이 빠진 관측',sample['missing_pairs']),('평가에 사용할 예측·관측 쌍',sample['paired_rows']),
                ('조건에 맞는 실제 날짜 수',sample['selected_dates'])]]
    if intent!='coverage':
        material = _health_material()
        doc['health_evidence'] = material
        doc['source_snapshot']['sources'] = [dict(title=material['cohort']['title'],url=OH),
            dict(title='Jeong 등(2026) · 동일 기상 조건의 CAMx 시나리오',url=JEONG),dict(title='EPA BenMAP 건강영향 계산 입력',url=BENMAP)]
        inputs += [_input('공개 화학모형 사례',f"{material['chemistry']['period']}년 기상 · {material['chemistry']['title']}",'','공개 연간 공동 감축 모사',JEONG),
                   _input('역학 자료',material['cohort']['description'],'','공개 연구의 장기 노출 연관성',OH)]
        if intent=='health_assumptions':
            tables['연구의 가정과 ClicoMap의 적용 가정'] = _assumptions(material)
        if intent=='versions':
            tables['화학모형·건강 자료 날짜와 버전'] = [
                {'자료':'연간 공동 감축 모사','날짜':f"{material['chemistry']['period']} 기상",'버전':material['chemistry']['doi'],'SHA256':material['chemistry']['sha256']},
                {'자료':material['cohort']['title'],'날짜':material['cohort']['window'],'버전':material['cohort']['doi'],'SHA256':material['cohort']['sha256']},
                {'자료':'인구·건강 이전 입력','날짜':str(material['transfer']['year']),'버전':material['transfer']['source_id'],'SHA256':material['transfer']['revision']},
            ]
    summaries = {
        'causality':'하루 앞 예측은 관측과 비교해 정확도를 확인할 수 있습니다. 새 정책의 인과효과를 계산하려면 같은 조건에서 정책을 시행했을 때와 시행하지 않았을 때의 농도 차이가 필요합니다.',
        'evidence_chain':'농도 예측, 정책 농도 변화, 건강영향을 같은 표에서 확인합니다. 새 정책의 건강영향에는 해당 정책으로 달라지는 주민 노출 자료가 먼저 필요합니다.',
        'health_assumptions':'Oh 등(2025)의 표 3 Model 4에서 장기 PM2.5 노출과 뇌혈관질환 사망의 연관성을 확인할 수 있습니다. 연구의 교란·노출 한계와 ClicoMap이 이 계수를 적용할 때의 가정을 함께 표시했습니다.',
        'versions':'예측의 로컬 개발·평가 날짜, 공개 대기화학 모사의 기상 연도, 건강 연구의 추적 기간과 인구 기준연도를 함께 정리했습니다.',
    }
    if intent=='coverage':
        summary = _coverage_text(doc,focus)
    else:
        summary = summaries[intent]
        if intent=='evidence_chain':
            prior = fields['prior']
            summary += f" 현재 대화에서 대조한 계산은 ‘{prior['title']}’입니다." if prior else ' 현재 대화에서 이 정책의 농도·건강 계산 기록은 확인되지 않았습니다.'
            if prior:
                tables['대조한 기존 계산'] = [dict(항목=key,값=value) for key,value in prior['rows']]
    limits = ['예측·관측의 일치는 정책의 시행/미시행 인과 대조를 검증하지 않습니다.',
              '건강 환산에는 같은 대상의 노출 기간, 연령, 인구·발생률과 위험계수가 필요합니다. 하루 전망을 장기 노출로 바꾸지 않습니다.']
    if intent in ('coverage','versions'):
        limits.append('보유 구간은 이전에 검토한 후향 원장입니다. 파운데이션 모델의 사전학습 중복과 실제 발표 시각은 확인되지 않았습니다.')
    return _envelope(KIND,'예측·정책·건강의 근거 확인',summary,metrics,rows,inputs,doc,limits,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result.get('document',{}).get('model')!=VERSION or build(**result['adapter_request'])!=result:
        raise ValueError('근거 문서와 검증된 자료를 대조한 결과가 다릅니다.')
    return result


def columns(result):
    doc = result['document']
    req = doc['request']
    if sample := doc.get('coverage'):
        unit = result['metrics'][1]['unit']
        inputs = [EquationValue('요청 기간',_period(sample['requested'])),
                  EquationValue('로컬 보정 종료 · 보유 기간',doc['forecast']['calibration_end']+' · '+_period(doc['forecast']['eligible_dates'])),
                  EquationValue('검증된 예측·관측 쌍',f"{sample['paired_rows']:,} {unit} · {label(req['focus'])}")]
        numbers = [row['value'] for row in result['metrics']]
        interval = (f"{sample['eligible'][1]} − {sample['eligible'][0]} + 1일"
                    if sample['eligible'] else '겹치는 날짜 없음')
        checked = [
            _matched('겹치는 달력 기간',interval,sample['eligible_days'],numbers[0],'일',0),
            _matched('관측 조건 충족 쌍 수',f"{sample['paired_rows']:,}개 쌍 중 {label(req['focus'])}인 표본 수",sample['selected_rows'],numbers[1],unit,0),
            _matched('개발 기간과 겹친 쌍 수',f"{sample['paired_rows']:,}개 쌍 중 대상일 ≤ {doc['forecast']['calibration_end']}",sample['evaluated_development_pairs'],numbers[2],unit,0)]
        equations = [EquationValue(row.label,row.expression+' = '+row.analysis_value) for row in checked]
        return inputs,equations,[EquationValue(row['label'],f"{row['value']:,} {row['unit']}") for row in result['metrics']]
    sources = doc['health_evidence']
    inputs = [EquationValue('공개 화학모형 사례',f"{sources['chemistry']['period']}년 기상 · 연간 공동 감축"),
              EquationValue('공개 역학 연구',sources['cohort']['description'])]
    if req['intent']=='versions':
        inputs.insert(0,EquationValue('보유 예측·관측 날짜와 원장',_period(doc['forecast']['eligible_dates'])+' · '+doc['forecast']['version']))
    return inputs,[EquationValue('수치 계산 보류','정책 농도 차이 = 시행 농도 − 미시행 농도. 같은 지역·기간·배경조건의 두 값이 필요합니다.'),
                   EquationValue('건강 환산에 필요한 값','노출 차이 + 대상 인구 + 기저 발생률 + 일치하는 역학계수')], [
                       EquationValue('현재 근거가 확인하는 범위','과거 예측 검토 · 공개 모사 · 장기 역학 연관성'),
                       EquationValue('새 정책의 지역 농도·건강영향','정책 대비 자료를 확보한 뒤 계산')]
