"""Descriptive same-clock reanalysis; never a weather-adjusted policy estimate."""
from copy import deepcopy
from datetime import date, datetime, timedelta
import hashlib
import json
import math

FIELDS = {
    'wind_speed_mean_ms': ('풍속', 'm/s', 'instant', 0., 213.),
    'pblh_m': ('혼합높이', 'm', 'instant', 0., 15000.),
    'temperature_2m_c': ('기온', '°C', 'instant', -90., 65.),
    'precipitation_mm': ('강수', 'mm', 'accum', 0., 2000.),
}
CONTRACT = dict(version=1, source='CDS/reanalysis-era5-single-levels', timezone='Asia/Seoul',
    grid_degrees=.25, spatial_aggregation='EPSG6933_polygon_native_cell_area_weights',
    instant_selection='KST_start_inclusive_end_exclusive_snapshot_samples',
    rain_selection='KST_start_exclusive_end_inclusive_preceding_one_hour_accumulations',
    wind_aggregation='native_hypot_then_area_mean', missing_cell_renormalization=False,
    variable_validity='independent_except_joint_u_v_for_scalar_wind',
    automatic_numeric_policy_input=False, policy_effect_validated=False)
LIMITATIONS = [
    'ERA5는 관측과 모형을 결합한 재분석의 공간 대용입니다. 현장 기상 관측·당시 예보·시군구 상세 예측으로 해석하지 않습니다.',
    '기온·풍속·혼합높이는 구간 안의 정시 순간값 표본평균입니다. 연속 시간평균을 관측한 값이 아닙니다.',
    '강수는 구간을 덮는 직전1시간 누적값의 합입니다. 결측을0으로 채우거나 누적값의 차분을 취하지 않습니다.',
    '동일 시각의 PM과 기상은 측정 위치와 공간 규모가 다릅니다. 동시 확보일 수는 기상보정·대조군 적합성·정책 인과효과를 검증하지 않습니다.',
    '고정 경계의 면적가중 재분석이며 인구가중 노출이 아닙니다. 규제 이행·외부유입·동시 정책·건강 편익·사업비는 별도 근거가 필요합니다.',
]


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def clock_times(stamp, start, end, kind):
    """Return exact UTC instants; accum validity is its preceding-hour end."""
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= 24:
        raise ValueError('같은 날짜의 정시 범위를 확인하세요.')
    if kind not in ('instant','accum'):raise ValueError('기상 시각의 종류를 확인하세요.')
    base=datetime.combine(date.fromisoformat(stamp),datetime.min.time())-timedelta(hours=9)
    return [base+timedelta(hours=h) for h in range(start+(kind=='accum'),end+(kind=='accum'))]


def _sample(index, stamp, start, end, field):
    times=clock_times(stamp,start,end,FIELDS[field][2]);values=[];lineage=[]
    for at in times:
        row=index.get(at.date().isoformat());value=None if row is None else row['values'][field][at.hour]
        values.append(value)
        lineage.append(dict(utc=at.isoformat()+'Z',source_id=None if row is None else row['source_id'],
            source_time_index=None if row is None else row['source_time_offset']+at.hour,value=value))
    good=[v for v in values if v is not None];complete=len(good)==len(times)
    result=None if not complete else math.fsum(good)
    if result is not None and FIELDS[field][2]=='instant':result/=len(times)
    return dict(expected_samples=len(times),valid_samples=len(good),complete=complete,value=result,samples=lineage)


def _period(rows, key, start, end, pm_available):
    variables={}
    for field in FIELDS:
        selected=[r['variables'][field]['value'] for r in rows];valid=[v for v in selected if v is not None]
        complete=len(valid)==len(rows) and bool(rows)
        variables[field]=dict(valid_days=len(valid),full_value=(math.fsum(valid)/(1 if field=='precipitation_mm' else len(rows))) if complete else None,
            statistic='sum_of_daily_clock_accumulations' if field=='precipitation_mm' else 'mean_of_daily_snapshot_sample_means')
    return dict(period=key,start=start,end=end,expected_days=len(rows),weather_complete_days=sum(r['weather_complete'] for r in rows),
        pm_comparison_available=pm_available,pm_complete_days=sum(r['pm_complete'] is True for r in rows) if pm_available else None,
        joint_complete_days=sum(r['weather_complete'] and r['pm_complete'] is True for r in rows) if pm_available else None,variables=variables)


def compare(material, windows, event, daily, weather_source, pm=None):
    source=material['source_version']
    if material.get('version')!=1 or source.get('contract')!=CONTRACT or material['region']!=source['region']:
        raise ValueError('같은 시각 기상 계약·지역을 확인하세요.')
    first,last=event['start_hour'],event['end_hour'];clock_times(event['date'],first,last,'instant')
    if weather_source is None or source['base_weather_sha256']!=weather_source['sha256']:
        raise ValueError('기존 일별 기상과 시간 원장의 버전이 다릅니다.')
    expected={}
    for w in windows:
        a=date.fromisoformat(w['start']);b=date.fromisoformat(w['end'])
        if not 1<=(b-a).days+1<=366 or w['expected_days']!=(b-a).days+1:raise ValueError('기상 비교 창의 달력일 수가 다릅니다.')
        expected[w['id']]=[(a+timedelta(days=n)).isoformat() for n in range((b-a).days+1)]
    event_date=date.fromisoformat(event['date']);case_dates=[(event_date+timedelta(days=n)).isoformat() for n in range(-3,4)]
    requested=set(sum(expected.values(),[])+case_dates)
    needed={at.date().isoformat() for stamp in requested for kind in ('instant','accum') for at in clock_times(stamp,0,24,kind)}
    rows=sorted([deepcopy(r) for r in material['rows'] if r['utc_date'] in needed],key=lambda r:r['utc_date'])
    index={r['utc_date']:r for r in rows}
    if len(index)!=len(rows):raise ValueError('UTC 기상 날짜가 중복되었습니다.')
    if set(index)!=needed.intersection(source['region_day_sha256']):raise ValueError('확보한 UTC 기상 날짜가 원장에서 빠졌습니다.')
    source_map={s['id']:s for s in source['verified_sources'] if 'month' in s}
    for row in rows:
        stamp=date.fromisoformat(row['utc_date']);s=source_map.get(row['source_id'])
        if (row.get('region')!=material['region'] or s is None or stamp.strftime('%Y-%m')!=s['month'] or
            row['source_time_offset']!=(stamp.day-1)*24 or fingerprint(row)!=source['region_day_sha256'].get(row['utc_date'])):
            raise ValueError('UTC 기상 원장·출처 연결이 다릅니다.')
        if not set(FIELDS)<=set(row['values']):raise ValueError('기상 원장의 변수가 부족합니다.')
        for field,(_,_,_,low,high) in FIELDS.items():
            vector=row['values'][field]
            if len(vector)!=24 or any(v is not None and (type(v) not in (int,float) or not math.isfinite(v) or not low<=v<=high) for v in vector):
                raise ValueError('기상 시간값의 범위·결측을 확인하세요.')
    pm_rows={} if pm is None else {(r['window'],r['date']):r for r in pm['daily']}
    old={(r['window'],r['date']):r for r in daily};out=[]
    for key,stamps in expected.items():
        shift=date.fromisoformat(stamps[0]).year-date.fromisoformat(expected['requested'][0]).year
        try:reference=event_date.replace(year=event_date.year+shift)
        except ValueError:raise ValueError('과거 창에 공고와 같은 월일이 없어 공고일=0을 대응시킬 수 없습니다.') from None
        for stamp in stamps:
            variables={f:_sample(index,stamp,first,last,f) for f in FIELDS};parent=old.get((key,stamp),{})
            reconciliation={}
            for f in FIELDS:
                baseline=parent.get(f)
                # The legacy daily contract includes 24 snapshots, KST01..24.
                times=clock_times(stamp,0,24,'accum')
                values=[None if index.get(t.date().isoformat()) is None else index[t.date().isoformat()]['values'][f][t.hour] for t in times]
                number=(math.fsum(values)/(1 if f=='precipitation_mm' else 24)) if all(v is not None for v in values) else None
                quantized=None if number is None else float(f'{number:.8f}')
                provenance=parent.get('weather_provenance',{})
                comparable=(baseline is not None and quantized is not None and provenance.get('source')==CONTRACT['source'] and
                    provenance.get('aggregation')=='native_grid_polygon_area_weighted_mean' and provenance.get('valid_hours')==24 and provenance.get('is_interpolated') is False)
                reconciliation[f]=dict(existing_daily_value=baseline,recomputed_legacy_daily=quantized,comparable=comparable,
                    matches=None if not comparable else abs(baseline-quantized)<=1.01e-8)
                if reconciliation[f]['matches'] is False:raise ValueError('같은 원본의 기존 일별 기상과 재생 값이 다릅니다.')
            pm_row=pm_rows.get((key,stamp))
            relative=(date.fromisoformat(stamp)-reference).days
            out.append(dict(window=key,date=stamp,relative_day=relative,
                variables=variables,weather_complete=all(v['complete'] for v in variables.values()),
                pm_complete=None if pm is None else pm_row is not None and pm_row['clock_mean'] is not None,legacy_daily_reconciliation=reconciliation))
    periods=[]
    for key,stamps in expected.items():periods.append(_period([r for r in out if r['window']==key],key,stamps[0],stamps[-1],pm is not None))
    case=[]
    for label,a,b in [('직전3일',-3,-1),('공고일',0,0),('직후3일',1,3)]:
        selected=[]
        for n in range(a,b+1):
            stamp=(event_date+timedelta(days=n)).isoformat();variables={f:_sample(index,stamp,first,last,f) for f in FIELDS}
            pm_row=pm_rows.get(('requested',stamp))
            selected.append(dict(variables=variables,weather_complete=all(v['complete'] for v in variables.values()),pm_complete=None if pm is None else pm_row is not None and pm_row['clock_mean'] is not None))
        case.append(_period(selected,label,(event_date+timedelta(days=a)).isoformat(),(event_date+timedelta(days=b)).isoformat(),pm is not None))
    return dict(version=1,region=material['region'],reference_announcement=deepcopy(event),source_version=deepcopy(source),source_rows=rows,
        daily=out,windows=periods,case_comparison=case,policy_effect_validated=False,automatic_numeric_policy_input=False,limitations=deepcopy(LIMITATIONS))


# Reviewed source receipts; pure metadata validation, no file or data-loader access.
SOURCE_METADATA_FIELDS = ('contract', 'manifest_sha256', 'validation_sha256', 'verified_sources', 'verified_dependencies', 'verified_panels', 'base_weather_sha256', 'profiles', 'daily_reconciliation', 'acquisition_note')
SOURCE_METADATA_SHA256 = '27d7304edf0d0797e0ac7cfe7a8a2a71ea1912310a549fe6f6d5e4f53917b135'
REGIONAL_RECEIPTS = {
    "11110": "ebd5722b1804b1b04a24b5f72329f215c6446e718e7c6751fa37e36d6a95d494",
    "11140": "5a5b794bd8691fb542b29fd1cba8382166d4ff0f58aa6a1c5994418df373dd5a",
    "11170": "288022f7e2a6108c35bb5d508ea0a32e9af48a48c5e3796f55c012de4e5cad14",
    "11200": "fc3a0b049e5879b77f6b2c93b5d120e73e7843313bfcae2e50a8d395bc7a1244",
    "11215": "cb0d390759edab78ad82103f96a48aa6b0b535c62cb8404ce68d9ec9a4a7770c",
    "11230": "3c686efb11df366d6a4902e4fe54a3bc53953c9de22e74883faace2cc40b15cd",
    "11260": "c477f8f3f420307061e16ac87fcb858e078eaee0a839791eb1dc340cbb82b127",
    "11290": "088a6239b365fa143bc41de27902de308892b873629a0878f1468b4683b2ceb7",
    "11305": "7039d0e5dfe05fb794776f81fbec182ea92b0125405463adbce8fa738bfa6d87",
    "11320": "4cab5575a945b1451fc2d73a9c8ed5575f0784639cd58c41efd1fd68ae2e711c",
    "11350": "491e3a7dda4beb6da67a4397f9da145887056cf4f90ab6d000f9623ddb3fd7cd",
    "11380": "af8bf145e6b97dcc7c8383a19598b6625fd638124a82b6d91ff757831299c977",
    "11410": "a2b0db75d78a5340f941970fb4b030ac8b2dc91c9a8165cb4c7df5947b05558d",
    "11440": "0c66df840f3a5d710a26ff28e86d0f587c3e632ecf20a4aca2ff64af58c39afa",
    "11470": "2dc0f2bb2addd30d1109ca9588db919db092f3cafef3554f468806ded8192e05",
    "11500": "c1c6bebdb1f53fde00b8b667a4895e22e3dad92a86f83d1f0a686afe48508b1e",
    "11530": "3d0a21283ad627dd829fc9821eeec684596efd7ac1f8ef24a125b4a9f20f7092",
    "11545": "4e2c991af9b461e37475a24e548ebedc9aad04214b11271c422a1e5b2fac6452",
    "11560": "088fe3cc9966b6381c2f261fb0854cc2bfa73617711aae2f46a05f7a965347e3",
    "11590": "2cf7dfb538ad65fde45ecf6b5fc4a0986ce9e8ab570b329f254f2bb5862051e8",
    "11620": "3de242f4960a8bb2c38b5d921090b983cd0db6d27cac3a4ba480abf855e7bd36",
    "11650": "acb3a4f148b37cce63cd7422bc0e9fc4c5d54af742e02edf299cf094d06ea75c",
    "11680": "2c46017d21d023cc1603fd683dff74f68aabf841282cd4a42f188c77daccc740",
    "11710": "03331a4d55ac1abee0d05ce7f078922d4fc4ea551f1d472143c06f00597b6ed5",
    "11740": "f2e31f1692a5a863b9e72c119c293d61daa399872c99fa7d8c82af937cba14f5",
    "26110": "144a476b86c23bb2bc3619569b0260eefebcc1eed6108d097d69f3596e74f120",
    "26140": "876cb9f48377d34ddba8e27ac23eacdffb6d5df7e9cd951066441886faec92a0",
    "26170": "e527b701a9ec216eac2e6818bdb8435f23ec3bf504cde724b46fbe343f59911e",
    "26200": "495daeaecfbd3d9c48f657352fbdf389e4b56f690af604dfad57a63c2dbd9c41",
    "26230": "deb30d4944111184a323eb1f8d3b8717f8d83f97d75e72eed3ee8069de4cf6c7",
    "26260": "2f5f5d5f7351d2e1cd523090d22136081d163d5efa06fb1aef4255eb3e0626d6",
    "26290": "ca6bd1c0ec3815ee93ebe1dd1624797bfa032bc34337b1fe69add639db07ad8a",
    "26320": "a9574acdb79ec88fbe150f0244982c3ea4c12423120f77c35fab7fc2b22d8d5f",
    "26350": "37e2a93ed72a50390ae0400691fd8f87f5ef1cc946a91c9674f15a77752d6e08",
    "26380": "af2a0dcdd9234eed271a4d2e2f355640140118be5a0cafcb1d6e944bbe74a4b0",
    "26410": "6796e574c0b7e81bd1418df53b51a73447cb11ad099fca2efe9962f833534f42",
    "26440": "86060d5c50ed54509a8dd44bdcb80db8e0b41b9cdb018ea78f31b071bbe76057",
    "26470": "2e2fdfebdcfc88d611458f30e7e7821bf5675a3bb3cd35842d376ec93808f504",
    "26500": "02d472979ebc217038595f64e02fdc4541aa8000d1cc44abe793df5836b223c5",
    "26530": "f08bb6bdae6adb7bfc4b442f2f826ebd1d01e7371fa6f671206711274170cf4f",
    "26710": "a1ff1080e8d372a11303305ac8a45b557a952314b36d9e92c1ef98cfa731830c",
    "27110": "5cc157260001fac564f20d2f3881a2f709c37c76c1ac40148572cb8e129c1008",
    "27140": "c5e5e40c559ea0bd2e5a9503e5ea78e602505d1d08cc92b5d189e2fb479a1a37",
    "27170": "389cdc3d3f6222820020e3c5e05b459920fedf3e19a28ca58be887957bd0a288",
    "27200": "75e188b0d03d895edc628824186bf3c2fd6b9d3da36bd2bd6abc9c5ba7bea481",
    "27230": "de984653ad637a39192498213a2752083bfdfb85e3b3131c91ebd09013860f1e",
    "27260": "3c43221c27a32244da6e78a92e96da1de2c87fd756eea1bc3c2a5249d8405e0d",
    "27290": "d9c912349aafbef1e4af9afaae9068186e91e336763ee8bf50ee7d56ae072d80",
    "27710": "0e109d4f341c1e571f4c829254c03394f26835f1ed14a49f6bfeb0f2c3799226",
    "28110": "90cb09697161c399d70f34f79c82be22ab7cfdcb67840cebc2cabc5aa3bbb38c",
    "28140": "5179e1867589a3a7a9c4225955d55129cb2095a27a6aa5307cb3f5b64ea5be6a",
    "28177": "b7c12ca64f09271743b54909d09fb7d8a02c235a91ffb0b5265ed10f72eab139",
    "28185": "b5eea59881f99926fb010c09b7ae8697e4b47e3127379412493f3d480726a830",
    "28200": "84a9307c1915923b868f9da2772eaf3f3771200e52d332127e9b3ddeb601ace5",
    "28237": "82df67263a75212d04987fd801869f8ec2ff1734f17bee2409e3752f71e6b327",
    "28245": "fcf4ae47b4faa4a71a0b5a6768e27e432268e4f12a4807071a6df593968d1572",
    "28260": "c02a8fd69273b2f36e6cbae87b93b8d6ef22f033070564a688fcc9eda7c37305",
    "28710": "2a11cef0d698587a858c962cf82cf1f8e86606d4f7c2879683f060bc3c1e8877",
    "28720": "131e7db730161cede7c8e75c3182cf134b48a385a9f15d631474730ced169237",
    "29110": "0f8885af9e0e9e5c952065816bb97d1d0803a43c2fe20e5d88f8adfd35fd66ea",
    "29140": "aced9c9e571f964472dce421cc93ae8478c644ed2647c665cbbd0418694f5a4a",
    "29155": "6d92462e8450403b5c7f363fda86acfeb4a0e86dcc31f38c145a04cda61c5c1d",
    "29170": "2209108fa64d4e54282219958da9d849d1612ec2006551b7ddd9551ef781e334",
    "29200": "0306c80826938ef7f6ef3306cab064e232f29de88e6f060aacd28e388327e249",
    "30110": "c96de145187d3d9b2817525b81b452ab08de8f411681febf3e2dc05c7a04ca35",
    "30140": "c6c87b3995551f63e044d82678645d8eb67e000e455039d473eb81f196366ced",
    "30170": "9c2573c4b5a0b42c48c2229a954274151c3a0096e92274b32e7eee94a0eceaff",
    "30200": "2d3a0a9b39a834f3b1e3150478f5b5b39b5afc8a2661ac671a0ffc49bf740e0b",
    "30230": "6e1b9697af6a79e0710209f475224b1204335b19e38f2a87e4fd0441990df235",
    "31110": "e8d66ef7db2102528db169dd636426ccbdfba988f981f66e6962e95e60ae59c3",
    "31140": "29a4b32eca93964a4dfbb79b98bdc31f16e902b994309fae55fc1980f2f487b6",
    "31170": "5b6e34279f8d616e3fd3a6b4cc73c9b1ab7629f64562f469576e01617cd82d66",
    "31200": "7b825b7ad78a304c36089e44f5384cf0c716287fa736f3ccd22e13656e829352",
    "31710": "8dbdbabef05ff57a31f676a829f5946dd36379287518860cf5b6f33c6ddc543b",
    "36110": "99c238e59ec182832325af6e79d380b348766fb6b13c116185e0a8d52a225b87",
    "41111": "4f21b33caa40d425046115ae86100e136c39d1dce7b611f83fe36ba0121f888f",
    "41113": "f036f38dc1929f5debeb39f27b9d2d3cba28360b352bfae50ae526e3326da3ce",
    "41115": "8167404e0c1bbf589d59d815cade03cc08d4c653edc99e4079bc4267fcf4f45b",
    "41117": "b92bc0c89469c216fe5a328286d2e21c38541081960b2286fce85a4bafea9fe8",
    "41131": "77c7192ed2757212723edce552cdf07f9391e8bcbd007332ac8e43cb148cfe9e",
    "41133": "727f5679f34d1ac5db76aacce56ed5160eb11ae5f0f8bd69e01752e4b0c4a4a7",
    "41135": "e97d3ad4ec0294f1cda263ed91e2846526d3822a8030fcd0401d8464e92586a1",
    "41150": "7521ecc81eabf46fe35d5507252fbbb12b0a7ee4b04dfc8f17908f4eef619d91",
    "41171": "e082032ed953b4c3970ca1921752fb16116fa8224e92879f8c22453bf3bad3fa",
    "41173": "81c18a5814c1a6bdcaeb3e637cd92666796baadfde60f982c66f36a2da6d3116",
    "41190": "654d286057a46c68930639abbad8a951a4a294827877b92e4e50fcf95061a54b",
    "41210": "9e353fef2f6c2287e488883590a6d98699c77525d3c513ae9c593507fc2d04de",
    "41220": "52637cfdfc90fb40e8a97f2bc8c1e64e56ed9a5adc868c1cecdb694101d85ad4",
    "41250": "b2a8dc16a8023fbb47f5ef465f0d229b4f710d9bbebe83301553a18e289db98c",
    "41271": "701a1881d673b73097e03e6caba136de1d5f446add05bd8cccff824ede80703a",
    "41273": "e940d7cd3a13c9886dcba9b70217a8d80734a7624f650efbb944bd08f04e2c07",
    "41281": "7fbfcfa9358dabe85f67bd1c739fbbf019b792046464b8efb7b706b63f122c13",
    "41285": "651e55b219d2a6a86e798077ad88689c1b364c5b827604d71da0d20ae36b8654",
    "41287": "54788d2549fc5b053f5deed99a9fdf8b42f3ba5e5f3021bc9697f6109dce60d8",
    "41290": "ecc56804d1ab6506710da7c1f899f0285c057b6d07bbdcc375d891cd80f57ca1",
    "41310": "845b25a2517824535de3995bb6fca7b84d34ea2aaccc5c8409be283a4d4faa66",
    "41360": "989a70597229af05dc9cff7d4bc185c02ad88408e5d9d882de5158baff6404d5",
    "41370": "75a27cef3d338ab113bdd59342e457b762a74c0ad642d59de586412faacf11ea",
    "41390": "7a7de78684d7e697906d706a3ea5543079f56c22412122f35c483ffc7a051ba9",
    "41410": "9cf7414174906cbe616ee0c4f3f7cb9c834aa864f81b7d8f505da4573e4d7cbe",
    "41430": "7a4a4ae62229c05fb9c94aa0ef51e9c157ba144ed92d833cb3a4b430c33d233d",
    "41450": "896d063ff4550c1cb79242504aeb65905f2398e5085ab3e0c855bce6a04b9b30",
    "41461": "5f1244687537a4b288597ff25163868f0a43d8b5f9af408600e67d6383b93065",
    "41463": "0e9d9e0e6e3883156cb4a8045ea86f6bfd33188438d0c392efcf7dd3f8d62f35",
    "41465": "e8efb18734ed3f424464e084b2a62d2839a5945b54a001b13b561b9150f606c7",
    "41480": "338dc6471fdbd91ac5886260836f32eb52738fd8fc9c4d3fdc94e09720b414ca",
    "41500": "42602efac3961e48dcdc92cbbf8a62360e0a496c3ed881c1043e440650b160e0",
    "41550": "3b331362150f46d6054791506bf6526a608e1f486d38a9c99a5c668319f3c073",
    "41570": "637e5b232ae1570db6026cabd63382177b1442a49d6e7c73edeb2a31723f3e0d",
    "41590": "95450bacf48b93b52267204fb91510473c731728f364a23b3322fc5180fc0c19",
    "41610": "1f3551186bbf326f13cb93984bfa87d6375641417059923d269719a1418fb219",
    "41630": "4714bc2fa367d65aaf2935d787bf4aadb6baba412e20ff844d6bcb36641dc7fa",
    "41650": "1e1f460504628117f64460a8ccc7c0961aba47319e8802b5902b307f57593349",
    "41670": "f2459072d4a928e379a6a2edfc64bf5877770527ce99214fb8a988cbdb39842c",
    "41800": "964931224836c3bea4fdd6b9b8e108a0537ae0ba56037a8674522df1753db344",
    "41820": "1066dd40b82ecbaea1d58ebd22198261fc12d74272804c5e60a74454f7fe85d2",
    "41830": "3e27bde93692e99327e87bca97502e14bf7e4ca2ff9b8341763a7461d5514142",
    "42110": "c88584f87b64bcfd5adf2f59fa39488b5e05b46799123321d9f55ac20fafa913",
    "42130": "440a3eba17368d267082c60ee2c70998bf04980e80d42a59a5f962e73fab036b",
    "42150": "2a942a0ec3fc4442b49bc0347b73147f019e5fb4dfe7e6476402036988221c80",
    "42170": "7786a02534f2fea85cbf50f3036d52fa2659b7272cfa213e9cd6e77798a47a48",
    "42190": "30a907437cb961c3c92e61f62096ebff3d4666002f3785261ba8035bebf92e85",
    "42210": "08e65f05af9679191973740558fd94c037bc12c3994f79e6d244d51008bd9c2c",
    "42230": "7e1ffeed3db48d3831191b0dddf4659ba70d5099af0efcfcb45dfd854c0d34bf",
    "42720": "6a08d1eacb12bcad819d6eee3beb04c8970729a27a4280b692a07a0446d4393a",
    "42730": "d0787ed8589507dbbe47c7e9ed6f030cd5a5fe762ee8e3332d339bdbc73bff16",
    "42750": "90dee3657b14235232e2cd1ed5b2929908663cb383f6d67087dfd28bff6998d9",
    "42760": "c68bf92be23864be2f4e9369bf77151e3d01ddaf211dc9e8c225b9e70a0164ea",
    "42770": "254031ec78cdd138a242d2a3909c28e3dbbbab75c779b0d244b51542f3bae87e",
    "42780": "1cfe1feb37b5d1808ae063a00c57fc3a0299c9e08e8f23e23e1c3c6385445e1d",
    "42790": "20e506949d2bc4cb7c228f9b852e02a9d5aedbb5ff6d778b42c9671a5046d4dc",
    "42800": "a507c7262a6df51ef7b3a3e5e02ae84086a39ac78d26529b7f5807f6138cd084",
    "42810": "446cd0c8b010229d66901e2d885f071e689bb8d6cecf9f677941258e27479c0b",
    "42820": "93a823f1f122d93d37df74fa71c070795c83d6fb33a9a018d6ac241300199e0e",
    "42830": "5a44952150ef9c172b471a741bee2f7face3dc16e228d09bd5bd9723f9ff50bb",
    "43111": "a6459e21da40649bff605deec8aa83b0409665b89ca62336a804a5c994459556",
    "43112": "533e2cfaed17aaaf91ae10715a56c9452b125604f381f3ef80b84097cace7270",
    "43113": "365a59a414904e2ca584eead153efe53dddb93d0e13389497fc412f5dbc8df11",
    "43114": "87e959976eadef9ca4f24ae9084489a32be3bf033ddbf6e35d5b29e5593a54bc",
    "43130": "62d211fdcf64ff7881bc3243c3b8f8b439678a12220fc95b288e302082abe917",
    "43150": "5a7191fd189619a08f1cb8ad42648a20ecf5a0328e28296760de751c1a160810",
    "43720": "c2d756fb4ef485c315e7cfd55ff3efc4412486ff949ad645bdeb035ee8173823",
    "43730": "1a0bef2d23ec4dab9a9f4dd788f6fec9a07670b095668ce8ae046ecb9cce8068",
    "43740": "16efa5d91fc5136de735fb3e475b91dff51c6d154efd76325643f418583233f4",
    "43745": "85c001bb60c2aabd2915002d3c840ef7c7a08dea13f72f86b21fe90f55244237",
    "43750": "860bff5c9518fc72cf10b0609afe757796029f0443dfdd2eeaa3279d170d3187",
    "43760": "451252c1856080e248ce10dacce792d698b769db61c02a3323a96d9e50ee9975",
    "43770": "84b86a847d64a1dff518e8c7c15503ee33fe8e1d648f7d21c92892b82973260a",
    "43800": "84e7e57fb569f527890888a7b4ec587c4d109859eab4969296dea8ed95ccec34",
    "44131": "1efae3fe9d9ab266e25d20bbf309f29a59d044cedd7ab8a0c8a3a3887f4ebffe",
    "44133": "2829fd05aef61e472275403a539fce676313edb884c157f51fe4de6a0f5d5386",
    "44150": "3f6cad2ef2d2c556369f0b20983cd8ffcd9ee0d46e4f4b49ea4d7a2530d0aa4e",
    "44180": "8aabca046ae152e5004035d577bbfc3cc8ae0ca997ac6e9a8a68d2523634f05e",
    "44200": "e7b772a53118e9dd52125c2a603d800a7c4508355d9256d6e0750b7dcf6d0b5d",
    "44210": "4011bae713339560e3d0768d33f67ecb04da03152a145110b73ba6f7c44ee0ca",
    "44230": "23e39a7dbe69643e9457a91ab325831683905cfe62821c4645fc8e389d319ecd",
    "44250": "d14ce9f4442241c1e58105d23475d92f5374457c320a7d8b15957eee3508d37e",
    "44270": "bec043ff5cad2479337de34a75cc9c6d7e2e8f294637114f757efd445edf945f",
    "44710": "71a9cc18312ebcdb0368b9a9d428c01ea0e7b7c788d747e5f01b212d59d6fc6f",
    "44760": "72192f088fea74b976e3a2531798efe73eb30983e1e5ee255eb97b97344cb469",
    "44770": "3dc8e3171a2a85224af8e0331fa1fe4f607f6f644bcd2fca95c9479ac2a00d81",
    "44790": "55baa6ee757fa53ed7d643a4b0e4e74ce8d7804d5e65ed85ef10ebe626d1a614",
    "44800": "bb4e7fc54775203561a033fb92d68c375cd0cadba99d3ce07c6662e042989f3a",
    "44810": "745f8ab509544b12bca3c66bf96e85bc0ac3b9e9439e24e2bee27e7fc27e3b81",
    "44825": "d4cf199065f9b1b8974fbb2af418588cfaf47f8a2475d1400252c5f522304140",
    "45111": "df6db47c64ba828b2067bfba70eebe6a7e8a994c1efb2eec107be6f1bc10a1a3",
    "45113": "e4f22edda1919b7bfa867618b3342c41a80c99b5d3cbf383fe43e12c3dbad20d",
    "45130": "97e68e6f86a816e25ec780bd4227b4f1c9a4d62d7cdc57642f77640e6b63f899",
    "45140": "ac638af8b501bbf0107588bac4d7deef6ad1c8c8e2fd73b5feb95512a20d7624",
    "45180": "5403baebc66f3b8dc4a5602bfa99f6d3b697241d8d8054330a2712a6b6fe1399",
    "45190": "e28ea1ec539cfa2a94324a8f5c544ab951761536c78d687c8a8a47d3fea64f84",
    "45210": "37295caea3bd5207a6d9bcd9c6684709cdb5208553300ee0cfcd19173c8d0593",
    "45710": "84cfaadef043858182b148644e5acf467398a7dbe196c48e5a0acc8f1131ccd9",
    "45720": "9c6b894783e8f6b08cbffca276d82329cf273465f36f42c2d1cc3296089064b3",
    "45730": "ba63ffae1967d33fc5707f2f8c82421dc17447322e8b04b9c8196643f1cf6e36",
    "45740": "535ae646e206be648d0c72555d9c8619e6e30f577c9c5859a094c3fbf021882a",
    "45750": "4f43b2207d582c7982a6c6f0fdb874f7ca7f7f44cf33ce3f7e4c5bcc9d7e2771",
    "45770": "3de401f2353543840acbd3d652d8704f4056e30f2c8df3193d40741c7fcfa401",
    "45790": "300e142d6d69413e530f3763544205916e53b02f41843f387d70c5e446ecada9",
    "45800": "e0540ef3846d9588cab7f9c5b00a2bef93dff8ec05e607d2377f4d0e38ae0ea8",
    "46110": "11e434b31e64ba64b04d160f5c0b74cc9bef7b1db6d8f1d56dda0d23ca00b512",
    "46130": "6fae485d2d850280c9cbaecbf81ee16577c9fcc7bf331bf2d3e02c9200d216ab",
    "46150": "40db7ec3605367d1fe97e23484a7cdb31f6c6a96902a81e666726ccc6f158c64",
    "46170": "96ceece37093a745b110186f27d8b870760187478858320c3d231eb1f54c6c2f",
    "46230": "800295ce3673306881525143a56510990356a74007968293e04a1fbf86f88d05",
    "46710": "43e63d57ea6894e3ea373127f12e79180279f1c55b91bea5239ccdc867f6425f",
    "46720": "c5223a51395fc775ba8167ee98b435664949f89037a479bc1123e9068829aaa7",
    "46730": "97a15410e2a5d9cd5ecbcf3c0cd6d7b0fbf364a6e1190568d9ed61fd99bbdd4b",
    "46770": "cc8672117e12e32c71c956600ea73e057fc3a4ae29006c6c07fadb2b508aac64",
    "46780": "0c88c34bff0418d167ec9e9c4548f13a517acfe5c2605f19e72ddf4cb898a956",
    "46790": "9ba4991fb455af016900d2d9b02a3ee06d286b1947f4779c1dbc58ab41f1e8dd",
    "46800": "5af62ba6b81a7576de47cc5ee5607e02bafd4ed5a23f44036fe68eafee889851",
    "46810": "88515b9e38ad4f36725191797dfb35b896139c67172248b78bcd0c2871ddbc8a",
    "46820": "cc1aa3bbdca62f2add23890f40787a309c28d48437013f94cb11f5bdf6d6dcd0",
    "46830": "5ba61c164309e65e75b20d69b7fcfe9cfca3d61b2fcf54f16ca69cee5dcb1fdd",
    "46840": "742bb384d1353e5034de91562756aff855f667850a8033b6aff0d7c82f1e55e4",
    "46860": "c72573b4a8304d8af057b911530a6b3303c5e8953ca101f0075b9e93b2982558",
    "46870": "7cab65fba058e5e23df52d2fabefdccc041676f6f0b2763afa45ba120427d1e2",
    "46880": "fc5e165cf8a00e147e8cee19630632da7b3c294655bb8b1d524459f88065d29e",
    "46890": "2a9f100c9c2d6f8f3584806803748d3a95132c1c618b717bbeb5ce81884395fa",
    "46900": "c794b08ce752c19e72f6e51b532467907686f21190ac4bd28c6472f4f2ddadcb",
    "46910": "0d188fce8ab79a94635bac3e42de80d677d01a1017b6a7cab56a7df7dd1a31fe",
    "47111": "b5fa50489d99d73dbad7421400f546da27dbce9780d596e5aca390e65422360e",
    "47113": "c5bd06e67ff947da7f87f18ed1330bd72f4ddb8cc75483e4e4e171482cd3e487",
    "47130": "2d200c43ebd9face0b74d1a8501b7089b2f12fda86ab540c9786a65b2d8b1409",
    "47150": "44508df3b36177b72477c8ff78cee4a12f4b941893c801a00878a0bb52888465",
    "47170": "9b1b894874e1f59d4df1c6fc587a9562ffac8a962b52ff456e5bb544bec8e911",
    "47190": "f91d8e606666e0869b14661ae1de382fa51465b3e71578b56882c710409acde9",
    "47210": "9c92745d60f475bc3a893438b29a544488f5585b21bae557b3114836c9903a7f",
    "47230": "2ddd3d056bedb618d5a7939d47f727acac99df5d7832bfb4b38b67fbbd15bac9",
    "47250": "a7bd63cb502bb73d509e03842f767c24cbb7d544dbf1ce9f88d21ddc1b006a1b",
    "47280": "02f9dc3af188004611b13450a478663495f4be3aad6809a2cb8a84ea6567fa4a",
    "47290": "5357d677e79f7c7d9822af9e16898b3ef75b8974654da111e4f9cdc40f22e291",
    "47720": "6eddaf80c89c6ed7416fada67b2f541d3d0fda26f75138a30ec94debf64d7eb5",
    "47730": "a6008445a39267a96c7cc943e6b018f189e820fb33e05dd0afc7ada2b8c824c0",
    "47750": "83f689e88e172d7db6294e98bca7b596f9525434b7a6f54a101908b8ccf69bab",
    "47760": "f46447941ff5dd32b7915c42ba2c71ed55c8661d96d0920666f5d645fa69609e",
    "47770": "0bda5202ee4b28e3985ecf3297b0bb83a342e6598a9d76060edc084e5426196e",
    "47820": "ddf6ceb3bee34e9ccc2b9a012e12d3e3c09f3d66eabccd0c3a4173fdb4ca7607",
    "47830": "53cfb55cdc2639dca2ec3f8bd320f223fee9653b0d18700e846be656dce5461e",
    "47840": "723f63696062375548f6eda62a816a92dd95758265ebd1ede21b4d40953cbf5e",
    "47850": "b9d0629c2d640417c7abf0792d842db944f815bb645d18d7ccb98f3b0ddd5ff8",
    "47900": "8ac49115e44b922be0f1e27601763065d91bfeff0c971c182adb4e214b626651",
    "47920": "4a5480bb728a7e050074dce8d95dbf7ba31a9370aa433c0cf925425c7963a4aa",
    "47930": "42ed46cb77e8beae5c5697cf9c0a774f450c4cb494ca46ffc48e9316c3f79fae",
    "47940": "fb7f3bf895aaef8c15a43f525c90c5b82b79f46144d933cf83b9d4efd77d2b39",
    "48121": "25c74c9bb10ab10602953623f6edd7869c0da1fafb24fd32dc5f2210efa8c930",
    "48123": "997bc2e57a6d5f228bfe4c595cda522a3a30be7e6c2cace9b2d5bb884f3ca43c",
    "48125": "731f7acdbe0c24a3238e40437e0180421728590ef0cb9078ab665f03f69fbfee",
    "48127": "9eb10b5062dc8752b99611103756269a6a9c1c284072ac4b916786dac5a2b661",
    "48129": "e0929583ba2d99a565999a7f782047b6a048bd1b357cbc0870298697a9d5c7c9",
    "48170": "4707e757afd90657dfff732bdd92845d7a448689ea66297216ed721f8bc3743a",
    "48220": "2ae4380fc4ab4acd84659e84d5023abbc75cec2a9cf71326384699fb1930dfd9",
    "48240": "9fbce1dce47a0e823bfe4dcfde0d324443ed0316398b4432217e96753cc67f23",
    "48250": "4578cd3bd792b8f4cc5a63e1d3ee7d7de4d7dd739b4ebeb0f85d0ceaede88508",
    "48270": "6841ec55cd4adddad3a340e61056316b9bec990c58c05c17da8fd4c6cfafedc8",
    "48310": "728bf19f1e97efebf5db3c2e3263e856d3d9381ce936f3cd5c513e52d005b4df",
    "48330": "ad982e0aa472e5a2e3bcc65be5417a43085d64b6e91134a6592e8b52d2f1fe3a",
    "48720": "184be7018322bd98d2da1a9ef5031e3666bcf8f703167c5f0e50370c9f3db8ee",
    "48730": "5f1fc9b518a7846db69d4bbbfee056d4180547f09084dc1e4fe9860e88229b53",
    "48740": "2f02b8d5df9684c7f48817b3d1e9126ce0721802642030ec6a10282df431ab47",
    "48820": "0a43e1a78839abbe95e67c2244256a04ab92d4af2d09e9046afea8920507ce6f",
    "48840": "d13960b6c8a4701a039f309f3e9c478636d9c3a148abd596963d60e5435fa04b",
    "48850": "2fbf12f69953b8cc940ea05937df32878cad84ea2f34d08d218167f2c3b77c3e",
    "48860": "441777cade24622171527e97575994672af447e271614966bed61eae6cd06ab9",
    "48870": "3668fa55b5fa03e290af3a9815990d5619883a86da7a956ffeb8cbd54b1a0a6b",
    "48880": "05a5d56dfa4498c66824d30814649f4903547aac7e854fe74d4a982e3380d540",
    "48890": "587a9ab1e16252a24fee94fbf974f4b3ae7a1ac09752e3301b976f64bcfa9854",
    "50110": "8a3ba8fa406a200df63d671abadb017a3f5405f4cc15a54e51a30b40e980932f",
    "50130": "103c6714175c3f1d3425f4bcfb9c2d702ec110607caa8fd90fbcfa79c5f7bcd1"
}


def verify_source_snapshot(source):
    required=(*SOURCE_METADATA_FIELDS,'region','native_grid','region_weights','region_day_sha256')
    if not isinstance(source,dict) or any(key not in source for key in required):
        raise ValueError('기상 출처 스냅샷의 필수 항목이 부족합니다.')
    metadata = {key: source[key] for key in SOURCE_METADATA_FIELDS}
    if fingerprint(metadata) != SOURCE_METADATA_SHA256:
        raise ValueError('기상 출처 스냅샷이 검수 원문과 다릅니다.')
    regional = {key: source[key] for key in ('region','native_grid','region_weights','region_day_sha256')}
    if fingerprint(regional) != REGIONAL_RECEIPTS.get(source['region']):
        raise ValueError('지역 기상 격자·날짜 지문이 검수 원장과 다릅니다.')


def checked_context(context, windows, event, daily, weather_source, pm=None):
    verify_source_snapshot(context['source_version'])
    material=dict(version=1,region=context['region'],rows=context['source_rows'],source_version=context['source_version'])
    if context!=compare(material,windows,event,daily,weather_source,pm):raise ValueError('같은 시각 기상 비교·완결성·해석이 원장과 다릅니다.')
