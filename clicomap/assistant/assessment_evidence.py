"""Ground assessment purposes and the inputs needed to carry them out."""

import re

from .decision_context import declines_metric
from .region_intake import city_label
from .turn_scope import calculation_text


BENMAP = 'https://www.epa.gov/benmap/how-benmap-ce-estimates-health-and-economic-effects-air-pollution'
ACCOUNTABILITY = 'https://assessments.epa.gov/risk/document/%26deid%3D364752'
WEATHER_STUDY = 'https://pmc.ncbi.nlm.nih.gov/articles/PMC9957566/'
UPWIND_STUDY = 'https://repository.library.noaa.gov/view/noaa/59555/noaa_59555_DS1.pdf'
OZONE_PM_GUIDE = 'https://www.epa.gov/scram/guidance-ozone-and-fine-particulate-matter-permit-modeling'
VOC_SPECIATE = 'https://www.epa.gov/air-emissions-modeling/speciate'
LIVESTOCK_BAT = 'https://publications.jrc.ec.europa.eu/repository/bitstream/JRC107189/JRC107189_01.pdf#page=738'
CONTRACT_LEDGER = 'https://www.yw.go.kr/confin/contract/continfo/status/conservice?ctrtAcctBookMngNo=202400213469'
HEALTH_EVENT = r'병원\s*(?:방문|이용)|응급실|입원|외래\s*(?:건수|이용)|사망|질환'
MONITOR = r'측정소|대기\s*관측|농도\s*(?:관측|개선|하락|변화)|(?:PM\s*2[.]5|미세먼지)\s*농도'
EMITTER = r'사업장|굴뚝|공장|산업단지|발전소|석탄\s*발전|제철소|소각장|항만|선박|배출원'
EXPOSURE_AREAS = r'(?:초등)?학교\s*주변|공업\s*지역|산업\s*단지\s*주변'
GROUP = (EXPOSURE_AREAS + r'|65\s*세\s*이상|\d{1,3}\s*세\s*(?:이상|이하|미만)|다른\s*연령(?:대)?|'
         r'초등학생|학생|교직원|아동|어린이|고령자|노인\s*시설|요양\s*시설|경로당|학교|작업자|근로자|주민')
GROUP_NAMES = {'학교': '학생', '노인시설': '노인시설 이용자', '요양시설': '요양시설 이용자', '경로당': '경로당 이용자'}
NUMERIC_SCOPE = ('paired_observations', 'spatial_attribution')
_MONTH = r'(?:0?[1-9]|1[0-2])\s*월'
_DATE = rf'(?<!\d)20\d{{2}}\s*년(?:\s*(?:0?[1-9]|1[0-2])\s*[~–-]\s*{_MONTH}|\s*{_MONTH}(?:\s*\d{{1,2}}\s*일)?)?'
_ISO_DATE = r'(?<!\d)20\d{2}[-/](?:0[1-9]|1[0-2])(?:[-/]\d{2})?'
_END_DATE = rf'(?:{_DATE}|{_ISO_DATE}|{_MONTH}(?:\s*\d{{1,2}}\s*일)?|\d{{1,2}}\s*일)'
_OBSERVED_PERIOD = re.compile(rf'(?:{_DATE}|{_ISO_DATE})(?:\s*(?:부터|[~–])\s*{_END_DATE}(?:까지)?)?|작년|지난해|올해')
_SITE_TYPE = r'(?:공장|발전소|소각장|제철소|사업장|굴뚝|배출구)'
_SITE_ANSWER = re.compile(
    rf'(?:대상\s*)?(?:사업장|배출원|공장|시설)(?:\s*(?:이름|명칭))?\s*(?:은|는|이|가|:|=)\s*'
    rf'(?P<site>[가-힣A-Za-z0-9·#-]+?(?:\s+[가-힣A-Za-z0-9·#-]+?){{0,4}}?)(?=\s*(?:입니다|이에요|이요|예요|[.,!?\n]|$))'
)
_SHORT_SITE = re.compile(
    rf'(?P<site>[가-힣A-Za-z0-9·#-]+(?:\s+[가-힣A-Za-z0-9·#-]+){{0,3}}\s*{_SITE_TYPE})(?:입니다|이에요|이요|예요)?[.!]?$'
)
_ACTIVITY = re.compile(r'(?:통학|출퇴근)\s*(?:이동|시간|중|경로)|(?:실내|실외|이동|작업장)\s*체류\s*시간')
_ACTUAL_COUNTS = r'(?:실제|공식)\s*(?:집계치|집계|세대\s*수|가구\s*수)'
_TOTAL_EMISSIONS = r'총\s*배출(?:량)?'
_TOTAL_SHARE = re.compile(r'전체\s*(?:지원금|보조금|예산)(?:의|\s*중)?\s*(?:농촌\s*)?(?:몫|비중|배정)|농촌\s*최소\s*배정률')
_PROJECT_COST = re.compile(r'농촌\s*(?:개별\s*)?사업비\s*(?:대비|의)?\s*(?:보조율|지원율|중)|사업비에\s*대한\s*보조율')
_HEALTH_DATA = (r'필요한\s*(?:인구|질병|보건|건강|기저|자료|통계).{0,28}|'
                r'(?:인구|질병|건강|기저|보건).{0,20}(?:자료|통계).{0,12}(?:무엇|어떤|필요)')
_ENDPOINT = r'심혈관(?:계)?|뇌혈관(?:질환)?|호흡기(?:계)?|폐암|전원인(?:\s*사망)?'
_EXPOSURE_CHANGE = (r'(?:(?:연평균|장기\s*평균)\s*)?\d+(?:[.,]\d+)?\s*(?:[µμu]g|㎍)\s*/\s*(?:m[³3]|㎥)\s*'
                    r'(?:만큼\s*)?(?:이\s*|가\s*)?(?:감소|하락|낮아|늘|증가)')
_EXTERNAL_BACKGROUND = r'배경\s*농도|(?:지역\s*밖|외부|국외|장거리).{0,8}유입'
_WIND = r'풍향|풍속|바람|약풍|강풍|해풍|육풍'
_LOCAL_EMISSIONS = r'(?:지역|현지|인근|현장)(?:\s*내)?\s*배출'
_TRANSPORT = r'(?:장거리|지역\s*밖|외부|국외).{0,8}(?:이동|수송|이류|유입)'
_WIND_COMPARISON = (r'(?:풍속|바람(?:\s*세기)?)\s*(?:이|은|가)?\s*(?:낮은|높은|약한|강한)\s*(?:날|시각|시간대)'
                    r'|(?:약풍|강풍|해풍|육풍)\s*(?:인|이\s*부는)?\s*(?:날|시각|시간대)')
_OBSERVED_ONLY = (r'(?:보간|대치)(?:을|를)?\s*(?:하)?지\s*(?:말|않)'
                  r'|(?:실제|유효)\s*관측(?:값|일|시각)?\s*만')
_CAUSAL_CONCENTRATION = r'정책\s*(?:의\s*)?(?:효과|기여(?:도)?).{0,14}(?:인정|귀속|입증|판별)|정책\s*때문인지|인과\s*(?:효과|관계)'
_CHANGE = r'(?P<direction>줄었|감소|낮아|늘었|증가|올랐|높아)'
_STACK_TREND = re.compile(rf'배출(?:량|\s*질량)?\s*(?:은|는|이|가)?\s*{_CHANGE}')
_AMBIENT_TREND = re.compile(rf'(?:측정소|주변|지역|대기|관측).{{0,20}}?농도\s*(?:는|가)?\s*{_CHANGE}')
_LOWER = ('줄었','감소','낮아')
_SINGLE_STATION = re.compile(r'(?:(?:한|하나의|1\s*개)\s*측정소|측정소\s*(?:하나|(?:한|1)\s*(?:곳|개소))).{0,14}(?:만|밖에)')
_NORMAL_OUTPUT = r'(?:평상시|정상\s*가동(?:\s*시)?)(?:의)?\s*배출'
_ALIGNMENT = r'어떤\s*시점으로\s*맞추|시간\s*기준.{0,8}맞추|어느\s*시간에\s*대조'
_EVIDENCE_GAP = r'(?:근거|자료).{0,12}(?:비어|빠졌|누락|부족)'
_OZONE = r'오존|(?<![A-Za-z])O[3₃](?![A-Za-z0-9])'
_PM_FINE = r'초미세\s*먼지|PM\s*2[.]5'
_JOINT_AIR = re.compile(rf'(?:(?:{_OZONE})\s*(?:과|와|하고|및|[·/,])\s*(?:{_PM_FINE})|'
                       rf'(?:{_PM_FINE})\s*(?:과|와|하고|및|[·/,])\s*(?:{_OZONE}))',re.I)
_CHEMISTRY_CHANGE = (r'전구\s*물질|(?<![A-Za-z0-9])(?:VOCs?|NOx|SOx|NH3)(?![A-Za-z0-9])|'
                     r'질소산화물|황산화물|휘발성\s*유기화합물')
_VOC = r'(?<![A-Za-z0-9])VOCs?(?![A-Za-z0-9])|휘발성\s*유기화합물'
_CHEMICAL_COMPOSITION = r'화학\s*성분|성분별|조성|종별|물질별'
_OZONE_TIME = re.compile(rf'(?:{_OZONE})(?:\s*농도)?\s*(?:은|는|도|을|이)?\s*'
                         r'(?P<window>(?:한여름|여름철?|겨울철?|봄철|가을철|(?:0?[1-9]|1[0-2])\s*월)\s*(?:오후|오전|야간|낮|밤))',re.I)
_MANURE_CONCENTRATION = r'(?:농도|농도값|측정값)(?:를|을)?\s*(?:만|하나로)|(?:사료|덮개)\s*(?:의\s*)?효과.{0,14}(?:구분|분리|판별)'
_CONTRACT_AMOUNT = r'(?:총\s*)?계약\s*(?:금액|금|액)|(?:초기|당초|원|변경|최종)\s*계약'
_PAID_ACTION = r'(?:실제|확정)?\s*(?:집행|지급|지출)\s*(?:확정\s*|완료\s*)?'
_ACTUAL_PAYMENT = rf'{_PAID_ACTION}(?:금액|액|일자|일|날짜|내역|기간|범위)'
_PAYMENT_DATE_ROLE = rf'{_PAID_ACTION}(?:일자|일(?!정|수)|날짜|기간|범위)'
_PAYMENT_SPAN = rf'(?:{_DATE}|{_ISO_DATE})(?:\s*(?:부터|[~–])\s*{_END_DATE}(?:까지)?|\s*(?:이후|이전|부터|까지))?'
_PAYMENT_BOUND = rf'{_PAYMENT_DATE_ROLE}\s*(?:(?:은|는|이|가|:|：)\s*)?{_PAYMENT_SPAN}|{_PAYMENT_SPAN}\s*(?:(?:은|는|이|가)\s*)?{_PAYMENT_DATE_ROLE}'
FUND_CHOICES = ('농촌 개별 사업비 대비 보조율','전체 지원금 중 농촌 배정 비중')
_LABELS = dict(review_purpose='검토 목적',review_region='대상 지역',review_facility='대상 시설·배출원',
               review_period='자료 비교 기간',review_population='비교 집단',review_activity='시간대별 노출 범위',
               review_funding_basis='농촌 보조율의 기준', review_counts='대상 세대·가구 수의 자료 기준',
               review_emission_basis='배출량의 표시 기준',review_endpoint='건강 결과 범위',
               review_exposure_change='사용자 제시 농도 변화',review_background='다르게 둘 배경 조건',
               review_payment_boundary='실제 지급일·집행 범위', review_wind_group='비교할 바람 조건',
               review_observation_basis='관측 결측 처리', review_trend_directions='사용자가 말한 배출·농도 변화',
               review_monitor_coverage='사용자가 확인한 농도 관측 범위', review_normal_output='평상시 배출 비교',
               review_time_alignment='자료의 시각 정렬 문의', review_pollutants='비교할 대기오염물질',
               review_ozone_window='오존을 먼저 볼 시기·시간대',review_chemistry_view='요청한 대기화학 검토')


def _requested(text, pattern):
    return next((match for match in re.finditer(pattern,text,re.I) if not declines_metric(text,match.end())),None)


def _quote(text, *matches):
    return text[min(match.start() for match in matches):max(match.end() for match in matches)]


def chemistry_review(text):
    text = calculation_text(text)
    breakdown = _requested(text,r'따로|별도|나눠|구분|항목별|분리')
    columns = [_requested(text,term) for term in (r'대안|시나리오',r'전구\s*물질',r'기상',r'농도')]
    if breakdown and all(columns):
        return '대안별 전구물질·기상·농도',_quote(text,breakdown,*columns)
    reactivity = _requested(text,r'반응성|광화학\s*반응')
    if reactivity and (voc:=_requested(text,_VOC)) and (composition:=_requested(text,_CHEMICAL_COMPOSITION)):
        return 'VOC 총량·성분별 반응성',_quote(text,voc,composition,reactivity)
    if ((pair:=_JOINT_AIR.search(text)) and not declines_metric(text,pair.end())
            and _requested(text,_CHEMISTRY_CHANGE) and re.search(r'영향|반응|차이|변화|달라|서로\s*다른',text)):
        return '오존과 PM2.5 공동 비교',pair[0]
    return None


def _groups(text):
    return [match[0] for match in re.finditer(GROUP,text) if not declines_metric(text,match.end())]


def _opposing_trends(text):
    stack, ambient = _STACK_TREND.search(text), _AMBIENT_TREND.search(text)
    if not (stack and ambient):
        return None
    stack_down = stack['direction'] in _LOWER
    ambient_down = ambient['direction'] in _LOWER
    if stack_down != ambient_down:
        return ('배출 감소 · 주변 농도 상승' if stack_down else '배출 증가 · 주변 농도 하락', text)
    return None


def identify(text):
    """Recognize a requested comparison from the text before assigning a data source."""
    text = calculation_text(text)
    if (contract:=_requested(text,_CONTRACT_AMOUNT)) and _requested(text,_ACTUAL_PAYMENT):
        if re.search(r'구분|비교|별도|대조|따로|표로|표를',text):
            return 'contract_expenditure',contract[0]
    health_claim = _requested(text,r'어디까지\s*성과|성과라고|확인된\s*효과\s*범위|어디까지\s*입증')
    if health_claim and re.search(HEALTH_EVENT,text,re.I) and re.search(MONITOR,text,re.I):
        return 'observed_health_claim',health_claim[0]
    manure = _requested(text,_MANURE_CONCENTRATION)
    if (manure and re.search(r'저장조|저장\s*시설|분뇨',text)
            and re.search(r'사료|덮개|환기',text)
            and re.search(r'판별|구분|비교|분리|볼\s*수|검증|추정',text)):
        return 'manure_attribution',manure[0]
    if re.search(r'농촌|읍\s*[·ㆍ/·-]?\s*면|농가',text) and re.search(r'도시|동네|시가지',text):
        funding = _requested(text,r'최소\s*(?:보조율|지원율|배정\s*비중)|농촌.{0,14}(?:보조율|배정률)|(?:농촌|농가).{0,14}최소\s*지원')
        if funding and re.search(r'노출|농도|고농도',text):
            return 'funding_exposure',funding[0]
    comparison = _requested(text,r'중복(?:하지\s*않|\s*제외|을\s*피)|(?:두|각)\s*집단.{0,18}(?:비교|영향)|'
                                  r'건강\s*영향.{0,12}따로|(?:누가|어느\s*집단이)\s*더\s*큰\s*건강')
    if comparison and len(set(_groups(text)))>=2 and re.search(r'건강|노출',text):
        return 'population_comparison',comparison[0]
    health_data = _requested(text,_HEALTH_DATA)
    if health_data and re.search(r'건강\s*(?:편익|영향|효과|평가)|질병\s*(?:예방|발생)|회피\s*사망',text):
        return 'health_inputs',health_data[0]
    wind = _requested(text,_WIND)
    if wind and re.search(_LOCAL_EMISSIONS,text) and re.search(_TRANSPORT,text) and re.search(r'비교|구분|분리|영향|기여',text):
        return 'wind_attribution',wind[0]
    background = _requested(text,_EXTERNAL_BACKGROUND)
    if (background and re.search(r'같은\s*(?:정책|사업|감축)|정책.{0,16}(?:효과|감축)',text)
            and re.search(r'달라|민감|영향|비교|변하|차이',text)):
        return 'background_sensitivity',background[0]
    causal = _requested(text,_CAUSAL_CONCENTRATION)
    if causal and re.search(r'농도|PM\s*2[.]5',text,re.I) and re.search(r'예측|모의|관측|측정',text):
        return 'concentration_attribution',causal[0]
    if chemistry:=chemistry_review(text):
        return 'concentration_attribution',chemistry[1]
    if (re.search(EMITTER,text) and re.search(rf'이유|동시에|왜|어떻|설명|검증|{_NORMAL_OUTPUT}|{_ALIGNMENT}|{_EVIDENCE_GAP}',text)
            and (trends:=_opposing_trends(text))):
        return 'concentration_attribution',trends[1]
    if re.search(EMITTER,text) and re.search(r'농도|측정소|PM\s*2[.]5',text,re.I):
        timed = _requested(text,r'(?:같은\s*날|날이\s*같|같은\s*시각|시점을\s*맞춰|월별로\s*대조|날짜별로\s*(?:맞|대조))')
        if timed and re.search(r'배출|굴뚝',text):
            return 'paired_observations',timed[0]
        spatial = _requested(text,r'어느\s*지역.{0,14}(?:더|영향)|(?:인접|주변)\s*(?:지역|구|읍|면).{0,14}(?:더|영향)|'
                                  r'배출\s*(?:지역|지점).{0,24}(?:농도|노출).{0,18}(?:지역|권역|지점)')
        if spatial:
            return 'spatial_attribution',spatial[0]
    return None


def changes(text,kind,regions,*,intent=None,pending=None,region=None,region_issue=None):
    """Propose role-specific slots whose literal evidence is present this turn."""
    text = calculation_text(text)
    rows=[]

    def keep(key,value,quote):
        rows.append(dict(key=key,value=value,quote=quote,label=_LABELS[key]))

    if intent:
        keep('review_purpose',kind,intent[1])
    if region:
        name=next(row['name'] for row in regions if row['code']==region)
        aliases=(name,*name.split()[1:])
        keep('review_region',name,next((alias for alias in aliases if alias in text),text))
    elif not region_issue and (city:=city_label(text,regions)):
        name,quote=city
        keep('review_region',name,quote)
    dates=list(dict.fromkeys(m[0] for m in _OBSERVED_PERIOD.finditer(text) if not declines_metric(text,m.end())))
    if kind!='contract_expenditure' and dates and not (len(dates)>1 and re.search(r'또는|혹은|중\s*하나',text)):
        keep('review_period',dates,dates[0] if len(dates)==1 else text)
    if kind in NUMERIC_SCOPE:
        match=_SITE_ANSWER.search(text)
        if not match and pending=='facility':
            match=_SHORT_SITE.fullmatch(text.strip())
        if match:
            keep('review_facility',match['site'],match[0])
        if emission_basis := _requested(text,_TOTAL_EMISSIONS):
            keep('review_emission_basis','총배출량',emission_basis[0])
    elif kind=='population_comparison':
        quotes=_groups(text)
        groups=list(dict.fromkeys(GROUP_NAMES.get(re.sub(r'\s+', '', quote),quote) for quote in quotes))
        if quotes:
            keep('review_population',groups,quotes[0] if len(set(quotes))==1 else text)
        if activity:=_ACTIVITY.search(text):
            keep('review_activity',activity[0],activity[0])
    elif kind=='funding_exposure':
        if counts := _requested(text,_ACTUAL_COUNTS):
            keep('review_counts','실제 지역별 세대·가구 집계',counts[0])
        share,cost=_TOTAL_SHARE.search(text),_PROJECT_COST.search(text)
        if bool(share)!=bool(cost):
            match=share or cost
            if not declines_metric(text,match.end()):
                keep('review_funding_basis','total_allocation' if share else 'eligible_cost',match[0])
    elif kind=='health_inputs':
        endpoints = list(dict.fromkeys(match[0] for match in re.finditer(_ENDPOINT,text)
                                       if not declines_metric(text,match.end())))
        if endpoints:
            keep('review_endpoint',endpoints,endpoints[0] if len(endpoints)==1 else text)
        exposure = list(dict.fromkeys(match[0] for match in re.finditer(_EXPOSURE_CHANGE,text,re.I)
                                      if not declines_metric(text,match.end())))
        if len(exposure)==1:
            keep('review_exposure_change',exposure[0],exposure[0])
    elif kind=='background_sensitivity':
        if background := _requested(text,_EXTERNAL_BACKGROUND):
            keep('review_background',background[0],background[0])
    elif kind=='concentration_attribution':
        if trends:=_opposing_trends(text):
            keep('review_trend_directions',*trends)
        if coverage:=_SINGLE_STATION.search(text):
            keep('review_monitor_coverage','측정소 1곳',coverage[0])
        if normal_output:=_requested(text,_NORMAL_OUTPUT):
            keep('review_normal_output',normal_output[0],normal_output[0])
        if alignment:=_requested(text,_ALIGNMENT):
            keep('review_time_alignment','굴뚝·기상·주변 농도 시각 맞춤',alignment[0])
        if (pair:=_JOINT_AIR.search(text)) and not declines_metric(text,pair.end()):
            keep('review_pollutants',['오존','PM2.5'],pair[0])
        if window:=_OZONE_TIME.search(text):
            keep('review_ozone_window',window['window'],window[0])
        if chemistry:=chemistry_review(text):
            keep('review_chemistry_view',*chemistry)
    elif kind=='contract_expenditure':
        if boundary := _requested(text,_PAYMENT_BOUND):
            keep('review_payment_boundary',boundary[0].strip(),boundary[0])
    elif kind=='wind_attribution':
        if group := _requested(text,_WIND_COMPARISON):
            keep('review_wind_group',group[0],group[0])
        if observed := re.search(_OBSERVED_ONLY,text):
            keep('review_observation_basis','실제 유효 관측만 사용',observed[0])
    return rows


def label(key, value):
    if key == 'funding_basis':
        value = FUND_CHOICES[0 if value == 'eligible_cost' else 1]
    return _LABELS['review_'+key], ' / '.join(value) if isinstance(value, list) else value


def next_question(kind,context,region_issue=None):
    evidence=context['evidence_review']
    if kind in NUMERIC_SCOPE:
        if region_issue:
            return 'region',str(region_issue),()
        if not context.get('region'):
            return 'region','배출이나 농도를 살펴볼 지역을 알려주세요.',()
        if not evidence.get('facility') and not context.get('policy_handoff'):
            return 'facility','어느 사업장이나 배출원을 비교할까요?',()
        if not evidence.get('period') and not context.get('policy_handoff'):
            return 'period','비교할 연도나 시작·종료일을 알려주세요. 예를 들어 2025년 1~3월입니다.',()
    if kind=='funding_exposure' and not evidence.get('funding_basis'):
        return 'funding_basis','농촌에 보장하려는 비율은 개별 사업비 대비 보조율인가요, 전체 지원금 중 농촌 배정 비중인가요?',FUND_CHOICES
    return None


def describe(kind, *, review=None):
    """Return the public methods and evidence requirements for this purpose."""
    if kind=='contract_expenditure':
        boundary = (review or {}).get('payment_boundary')
        summary = ('같은 계약의 원계약액과 변경 후 총계약액을 구분합니다. 변경계약서에 변경 후 합계가 적혀 있으면 '
                   '그 금액을 최신 총액으로 쓰고, 증감분만 적혀 있으면 원계약액에 더합니다. 해당 연도의 실제 집행액은 '
                   '확정 지급일이 기간 안에 든 지급 건만 합산합니다.')
        if boundary:
            summary += f' 입력하신 “{boundary}”는 지급 기록을 고르는 조건으로 보존했습니다.'
        return (
            '계약액과 실제 집행액 대조',summary,
            [('원계약액','계약번호와 당초 계약금액','당초 계약 원장 필요'),
             ('변경 후 총계약액','같은 계약의 변경일·변경 후 합계 또는 계약 증감분','합계와 증감분 구분 필요'),
             ('요청 연도의 실제 집행액','회계연도 및 확정 지급일별 선급금·기성금·준공금','요청 기간의 지급 원장 필요')],
            ('영월군 공개 계약과 지급 기록 예시',CONTRACT_LEDGER),
        )
    if kind=='observed_health_claim':
        return (
            '관측된 대기질과 건강 성과',
            '측정소에서 확인한 농도 하락은 해당 장소·기간의 관측 성과로 보고할 수 있습니다. '
            '정책의 기여 정도는 시행일·시행 강도·기상·비교 지역을 맞춰 평가합니다. 병원 방문 감소는 같은 지역·기간의 방문 건수와 '
            '비교 자료가 확보될 때 판단할 수 있습니다.',
            [('관측된 농도','같은 지점·시간대의 확정 관측과 유효 관측 수','관측 변화로 보고'),
             ('정책 기여','시행일·시행 강도·기상·다른 배출원·비교 지역','정책 효과 검증 자료 필요'),
             ('병원 방문·건강','동일 인구·기간의 진료자료·기저율·대조 자료','건강 성과 검증 자료 필요')],
            ('대기 정책 성과 검증 연구',ACCOUNTABILITY),
        )
    if kind=='population_comparison':
        groups=(review or {}).get('population',[])
        activity=(review or {}).get('activity')
        scopes=[]
        if groups:
            scopes.append('비교 집단은 '+' / '.join(groups)+'입니다.')
        if activity:
            scopes.append(activity+' 시간대의 체류와 농도를 따로 비교합니다.')
        if {'주민','작업자'} <= set(groups):
            scopes.append('주민과 작업자가 겹치면 주민만, 작업자만, 두 집단에 속한 사람으로 나눕니다.')
        areas = any(re.fullmatch(EXPOSURE_AREAS,group) for group in groups)
        if areas:
            scopes.append('같은 예산으로 비교할 때는 각 지역에서 실제 구매 가능한 조치와 그 조치의 농도 변화부터 추정합니다.')
        return (
            '대상 집단별 노출과 건강 효과',
            '집단별로 사람 수, 장소·활동별 체류시간, 기간별 농도, 같은 건강지표의 기저 발생률과 역학계수를 맞춰 비교합니다. '
            '같은 사람의 노출은 시간대별로 한 번씩 반영합니다. ' + ' '.join(scopes),
            ([('같은 예산의 대안','지역별 조치·비용·동일 기간의 적용·미적용 농도','같은 지출에서 실행 가능한 각각의 정책 필요')] if areas else [])
            + [('집단과 중복','집단별 인원과 교집합 인원','중복을 제거한 인구 집계 필요'),
             ('시간대별 노출','통학·거주·업무 등 장소별 체류시간과 해당 시간대 농도','같은 기간의 개인 활동 또는 집계 자료 필요'),
             ('건강 효과','집단별 기저 발생률과 같은 건강지표의 농도–반응 계수','같은 연령대·건강지표의 자료 필요')],
            ('EPA 건강영향 평가 입력',BENMAP),
        )
    if kind=='funding_exposure':
        return (
            '농촌 지원과 도시 노출을 함께 비교',
            '먼저 농촌 지원의 최소 기준을 예산 제약으로 정합니다. 그 기준을 충족하는 대안에 대해 도시 측정소나 인구 분포에서의 '
            '기간별 농도·노출 변화를 비교합니다. 도시와 농촌 사이의 오염 이동을 포함하려면 두 지역을 다룬 같은 조건의 대기모의가 필요합니다.',
            [('농촌 지원 제약','사업비·공공지원액·총예산과 보조율의 분모','분모와 최소 비율을 확인할 자료 필요'),
             ('도시 노출 성과','도시의 대상 인구·고농도 시간대·정책별 적용·미적용 농도','대안별 노출 평가 필요'),
             ('공간 이동','배출원 위치·기상·도시와 농촌 사이의 수송','두 지역을 포함한 모의 필요')],
            ('대기 정책 성과 검증 연구',ACCOUNTABILITY),
        )
    if kind=='health_inputs':
        review = review or {}
        requested = review.get('endpoint',[])
        endpoint = ' / '.join(requested) if requested else '선택할 질병과 건강 결과'
        summary = (
            f'{endpoint}에 맞는 연령별 인구, 같은 지역·기간의 기저 발생률, 같은 건강지표의 농도–반응 계수가 필요합니다. '
            '입원·발생·사망은 각각의 자료와 단위로 봅니다. 지역 평균 농도는 주민 분포를 반영한 노출 변화와 구분합니다.'
        )
        if exposure := review.get('exposure_change'):
            summary += f' 제시한 {exposure} 조건을 농도 변화 가정으로 기록했습니다.'
        return (
            '농도 변화의 건강영향 평가에 필요한 자료',summary,
            [('대상 인구','평가 연도의 거주 인구를 연령·지역별로 집계','관심 집단의 인구와 분모 확인'),
             ('농도와 노출','같은 기간의 적용·미적용 농도와 주민 분포','제시한 농도 차이가 지역 평균인지 인구가중 노출인지 확인'),
             (endpoint,'질병 정의와 입원·발생·사망별 기저율, 동일 건강지표의 역학계수','같은 대상과 기간의 자료로 비교')],
            ('EPA 건강영향 평가 입력',BENMAP),
        )
    if kind=='background_sensitivity':
        return (
            '외부 유입에 따른 지역 정책 효과',
            '외부 유입이 단순히 더해진다면 같은 농도 감소량도 배경농도가 높은 날에 개선율이 작아질 수 있습니다. '
            '유입되는 입자·전구물질이 2차 생성에 관여하면 절대 감소량도 달라질 수 있습니다. 같은 정책과 기상을 두고 '
            '높은 배경과 낮은 배경에서 각각 적용·미적용을 모의해, 절대 감소량과 개선율을 함께 비교합니다.',
            [('외부 유입','격자 경계의 시간별 입자·전구물질 농도와 수송 자료','같은 기간의 높음·낮음 조건 필요'),
             ('지역 정책','외부 유입 조건별로 같은 배출 감축률을 적용','배경별 적용·미적용 4개 모의 필요'),
             ('관측 대조','같은 지점·날짜의 PM2.5 관측과 모의','배경과 기상의 재현을 먼저 확인')],
            ('국내 PM2.5 외부 유입 추정 연구',UPWIND_STUDY),
        )
    if kind=='wind_attribution':
        review = review or {}
        summary = ('풍속이 비슷한 날을 고르면 비교 조건 하나를 맞출 수 있습니다. 약한 바람에 오염이 쌓이거나 외부에서 들어온 PM2.5가 '
                   '남을 수 있어, 풍향·혼합층 높이·강수와 상풍 배경농도도 맞춰야 지역 배출 영향을 판단할 수 있습니다. '
                   '같은 시각의 상풍·하풍 농도차와 실제 가동·배출 변화를 함께 대조합니다.')
        if group := review.get('wind_group'):
            summary += f' 비교할 바람 조건은 “{group}”입니다.'
        if review.get('observation_basis'):
            summary += ' 보간값을 빼고 두 지점의 실제 동시 관측만 사용하며 유효 시각 수를 함께 표시합니다.'
        return (
            '지역 배출과 장거리 유입의 관측 대조',summary,
            [('기상 조건','시간별 풍향·풍속·혼합층 높이·강수','비슷한 기상 조건을 묶어 비교'),
             ('상풍·하풍 관측','같은 시각의 PM2.5 관측과 측정소 위치·유효 시간','짝이 맞는 실제 관측 자료 필요'),
             ('배출원 기여','동시 가동·배출량과 상풍 배경농도, 기상이 맞는 모의 또는 대조','지역 배출의 기여량 산정에는 별도 근거 필요')],
            ('기상 변동을 고려한 대기질 추세 연구',WEATHER_STUDY),
        )
    if kind=='concentration_attribution':
        review = review or {}
        if review.get('chemistry_view')=='VOC 총량·성분별 반응성':
            return (
                'VOC 총량과 성분별 반응성에 필요한 자료',
                '산업 배출원의 VOC 총량과 성분 구성을 별도로 확보합니다. 공정별 총배출량에 해당 공정·연료의 성분별 질량분율을 곱해 성분별 배출량을 구합니다. '
                '오존 반응을 평가하려면 성분을 대기화학 모형의 물질군에 연결하고 차량 NOx, 일사, 기상과 함께 대조해야 합니다. '
                '미국 EPA의 성분 자료는 대체 근거 후보로, 적용하려는 국내 공정의 실측 성분표와 비교가 필요합니다.',
                [('VOC 총량','공정·시설·시간별 배출량과 질량 기준','같은 VOC 정의와 단위 확인 필요'),
                 ('성분별 배출','공정·연료별 성분 질량분율 또는 성분 농도·유량 실측','현장 성분표와 대체 근거를 구분'),
                 ('광화학 반응','성분과 모형 물질군 대응표, 차량 NOx, 일사·기상, 관측 오존','성분별 반응성과 실제 농도는 별도 대조')],
                ('미국 EPA 배출원 성분 자료 SPECIATE',VOC_SPECIATE),
            )
        if review.get('chemistry_view')=='대안별 전구물질·기상·농도':
            return (
                '정책 대안별 전구물질·기상·농도 비교',
                '미시행, 정책별 단독 시행, 동시 시행을 같은 지역·기간으로 비교합니다. 각 대안의 전구물질 배출 변화와 공통 기상 조건을 먼저 정리하고, '
                '정책 적용 모의에서 미시행 모의를 빼 물질별 농도 변화를 구합니다. 이 질문과 일치하는 적용·미적용 모의가 확보되면 농도 차이를 채울 수 있습니다.',
                [('전구물질','기준과 대안별 배출원·격자·시간별 NOx, VOC 등 배출량과 단위','배출 변화 근거 필요'),
                 ('기상','같은 지역·기간의 일사·온도·바람·강수와 외부 유입 경계조건','대안별로 같은 조건인지 확인'),
                 ('농도 변화','같은 지점·기간의 기준과 정책별 모의 농도 및 실제 관측','적용·미적용 모의와 관측 검증 필요')],
                ('미국 EPA 오존·PM2.5 대기모형 지침',OZONE_PM_GUIDE),
            )
        if review.get('pollutants'):
            summary = ('두 물질의 농도는 다르게 반응할 수 있습니다. 오존은 NOx·VOC의 비율과 일사에 따라 생성되고, '
                       '배출 직후 NO가 오존을 소모하는 반응도 작용합니다. PM2.5는 직접 배출과 대기 중에서 생성되는 입자가 함께 구성하며, '
                       'NOx·VOC 감축에 따른 변화는 암모니아·기상과 배경농도에 따라서도 달라집니다. '
                       '같은 기상에서 미시행·각 조치 단독·동시 시행을 모의해 오존과 PM2.5를 각각 비교합니다.')
            if window := review.get('ozone_window'):
                summary += f' 오존은 말씀하신 {window}부터 검토하고, 두 물질의 차이는 같은 시간대의 관측으로 대조합니다.'
            return (
                '오존과 PM2.5의 대기화학 반응 비교',summary,
                [('전구물질','시간별·배출원별 NOx·VOC와 직접 PM2.5, VOC 성분과 암모니아','배출원별 기준과 감축량 필요'),
                 ('정책별 농도','같은 기상·외부 유입의 미시행, 조치별 단독, 두 조치 동시 적용 모의','물질별 적용·미적용 농도 필요'),
                 ('관측 대조','같은 지역·시각의 오존·PM2.5 관측과 일사·기상','기간을 맞춘 관측 검증 필요')],
                ('미국 EPA 오존·PM2.5 대기모형 지침',OZONE_PM_GUIDE),
            )
        summary = ('같은 기상과 외부 유입에서 정책을 적용한 경우와 미적용한 경우를 비교합니다. 관측소별 자료로 보정에 쓰지 않은 기간의 '
                   '모의 오차를 확인하고, 실제 시행 시점·강도에 맞춰 대조 지역의 동시 변화도 확인합니다. 예측의 정확도와 정책 기여도는 각각 평가합니다.')
        if review.get('trend_directions'):
            summary = ('굴뚝 배출 질량과 측정소의 농도는 서로 다른 방향으로 움직일 수 있습니다. 풍향이 바뀌거나 혼합층이 낮아지면 '
                       '같은 측정소에 들어오는 오염량이 달라집니다. 외부 유입, 다른 배출원과 2차 생성도 함께 확인합니다. '+summary)
        if review.get('monitor_coverage'):
            summary += ' 측정소 1곳은 그 지점의 변화만 보여줍니다. 같은 시각의 풍향·굴뚝 가동과 배출을 먼저 맞추고, 대조 관측의 확보 여부를 표시합니다.'
        if review.get('normal_output'):
            summary += (' 가동기록에서 정상 가동과 정비·정지를 구분합니다. 같은 부하나 처리량을 기준으로 정상 가동일의 배출 질량과 처리 단위당 배출을 비교합니다. '
                        '정비일 배출은 확인된 값으로 기간 총량에 반영합니다.')
        if review.get('time_alignment'):
            summary += (' 굴뚝 농도·유량·처리량과 측정소 농도는 같은 시간대와 평균 구간으로 맞춥니다. '
                        '풍향·풍속은 그 구간의 관측을 붙이고, 수송 시차를 검토할 때는 거리와 풍속에 따른 별도 범위를 비교합니다.')
        return (
            '예측 농도로 정책 효과를 판단하는 조건',
            summary,
            [('관측 일치','배출원 주변과 영향 지역의 측정소 위치·유효 시간·PM2.5 관측','보정에 쓰지 않은 기간에서 오차 확인'),
             ('다른 변화','시행일·실제 감축 강도·기상·외부 유입·동시 정책','정책 이외 조건을 맞춘 대조 필요'),
             ('정책 차이','같은 조건의 적용·미적용 모의 또는 적합한 대조 지역','관측 비교와 효과 범위를 함께 검토')],
            ('대기 정책 성과 검증 연구',ACCOUNTABILITY),
        )
    if kind=='manure_attribution':
        return (
            '분뇨 저장조에서 사료와 덮개 효과를 구분하는 방법',
            '저장조 농도만으로는 사료와 덮개의 기여를 분리하기 어렵습니다. 사료는 배설 질소를, 덮개는 저장조에서 공기로 이동하는 비율을 바꿉니다. '
            '환기량이 다르면 같은 농도라도 배출 질량이 다릅니다. 사료와 덮개를 각각 바꾼 조건과 함께 바꾼 조건을 비교합니다.',
            [('사료·분뇨','기준·대안 사료의 단백질과 급여량, 분뇨량과 암모니아성 질소','농가별 질소 유입 자료 필요'),
             ('저장조 배출','덮개·저장 기간·온도, 강제 배기조의 내외 농도와 같은 시간의 배기 유량','자연 개방조는 표면 플럭스 등 검증된 질량 측정 필요'),
             ('정책별 기여','사료와 덮개를 각각 적용·미적용한 4개 조건의 배출 질량','두 정책의 상호작용을 포함해 비교')],
            ('유럽연합 양돈·가금 BAT 배출 측정 방법',LIVESTOCK_BAT),
        )
    if kind=='spatial_attribution':
        return (
            '배출원과 주변 지역의 농도 영향',
            '배출원에 가까운 측정소와 바람이 향한 측정소의 농도는 서로 다를 수 있습니다. 배출구별 가동·배출량을 시간대별 풍향·풍속과 '
            '각 측정소 관측에 맞추고, 어느 지역에서 영향이 더 컸는지는 같은 기상에서 시행·미시행 모의나 적절한 대조 관측으로 비교합니다.',
            [('배출원','배출구 위치와 시간대별 가동·배출량','시설별 자료 필요'),
             ('풍향과 수용 지역','측정소 위치·관측시간·풍향·풍속과 대조 지점','측정소별 짝지은 시계열 필요'),
             ('영향 차이','기상이 같은 적용·미적용 모의 또는 타당한 대조 관측','지역별 정책 효과 자료 필요')],
            ('기상 변동을 고려한 대기질 추세 연구',WEATHER_STUDY),
        )
    if kind=='paired_observations':
        return (
            '사업장 배출과 측정소 관측 대조',
            '사업장의 일별 배출 질량과 측정소의 일평균 농도를 같은 날짜로 먼저 짝짓고, 월별로 두 값이 함께 낮았던 날과 유효한 날 수를 셉니다. '
            '비교 기준과 결측 처리 방식을 먼저 정합니다. 결과는 동시 변화이며, 사업장의 기여도 해석에는 가동 강도·풍향·다른 배출원과 대조 지점이 필요합니다.',
            [('날짜별 입력','일별 배출 질량과 같은 날짜의 측정소 농도','같은 물질·기간의 시계열 자료 필요'),
             ('월별 동시 변화','저배출·저농도의 비교 기준, 양쪽 자료가 유효한 날짜','월별 두 조건 동시 충족일과 유효일 집계'),
             ('정책 기여','해당 배출원의 가동 강도, 풍향, 다른 배출원, 대조 지점','기여도 검증 자료 필요')],
            ('기상 변동을 고려한 대기질 추세 연구',WEATHER_STUDY),
        )
    raise ValueError('지원하는 검토 목적을 확인해 주세요.')
