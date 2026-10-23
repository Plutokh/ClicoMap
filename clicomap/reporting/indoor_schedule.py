"""Portable indoor scenario evidence, with signed changes and missing costs."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps,fingerprint

SOURCE_TITLES={'residential_2022.xml':'국내 주택 기밀성과 청정기 현장 연구 (Toxics,2022)',
    'kca_aircleaner_2023.pdf':'한국소비자원 공기청정기 품질비교 원문 (2023,13쪽)',
    'kca_2023_aircleaner.html':'한국소비자원 공식 배포 페이지 (2023)',
    'epa_indoor_model.pdf':'기존 보존 EPA 실내 입자 수지 방법 자료'}


def display(x):
    return '미산출' if x is None else f'{x:,.6g}' if type(x) in (int,float) else str(x)


def summary(doc):
    x=doc['result']
    occupied=('체류시간이 없어 체류 평균·노출 차이는 미산출입니다.' if not x['occupied_hours'] else
        f"체류 {display(x['occupied_hours'])}시간의 평균은 기준 {display(x['base_occupied_mean_ug_m3'])}, 대안 {display(x['policy_occupied_mean_ug_m3'])}µg/m³입니다.")
    cost=('전력 또는 요금이 없어 에너지비 차이는 미산출입니다.' if x['energy_cost_saving_krw'] is None else
        f"입력 전력·요금 시나리오의 에너지비 차이(기준−대안)는 {display(x['energy_cost_saving_krw'])}원입니다.")
    return (f"{display(x['hours'])}시간의 구간별 수지 계산에서 평균 PM2.5는 기준 {display(x['base_mean_ug_m3'])}, "
        f"대안 {display(x['policy_mean_ug_m3'])}µg/m³입니다. {occupied} {cost} "
        '실측 정책효과·건강편익·실제 설치비·전체 순편익은 미확정입니다.')


def result_rows(doc):
    x=doc['result']
    return [dict(항목=label,값=display(x[k]),단위=unit,구분=status) for k,label,unit,status in [
        ('base_mean_ug_m3','기준 기간평균','µg/m³','입력 조건의 해석해'),
        ('policy_mean_ug_m3','대안 기간평균','µg/m³','입력 조건의 해석해'),
        ('mean_reduction_ug_m3','기간평균 감소 (기준−대안)','µg/m³','음수는 악화'),
        ('base_end_ug_m3','기준 종료농도','µg/m³','구간간 상태 연속'),
        ('policy_end_ug_m3','대안 종료농도','µg/m³','구간간 상태 연속'),
        ('base_occupied_mean_ug_m3','기준 체류시간 평균','µg/m³','체류구간 적분/체류시간'),
        ('policy_occupied_mean_ug_m3','대안 체류시간 평균','µg/m³','체류구간 적분/체류시간'),
        ('occupied_exposure_reduction_ug_h_m3','체류 농도×시간 감소','µg·h/m³','개인 흡입량·건강효과와 다름'),
        ('base_occupied_peak_ug_m3','기준 체류구간 최대농도','µg/m³','상수계수 구간의 양 끝 최댓값'),
        ('policy_occupied_peak_ug_m3','대안 체류구간 최대농도','µg/m³','상수계수 구간의 양 끝 최댓값'),
        ('base_kwh','기준 전력량','kWh','모든 구간의 전체 W 필요'),
        ('policy_kwh','대안 전력량','kWh','모든 구간의 전체 W 필요'),
        ('energy_cost_saving_krw','에너지비 차이 (기준−대안)','원','입력 전력·단가 시나리오'),
        ('actual_installation_paid_krw','실제 설치 지급액','원','미확보'),
        ('actual_incremental_om_paid_krw','실제 증분운영 지급액','원','미확보'),
        ('regional_pm25_reduction_kg','지역 PM2.5 배출 감축','kg','여과 포집량으로 대체하지 않음'),
        ('health_benefit_krw','건강편익','원','기간·노출·역학함수 미연결'),
        ('full_net_benefit_krw','전체 순편익','원','미산출')]]


def _table(rows):
    if not rows:return ''
    keys=list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(display(r.get(k)))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table></div>'


def reference_tables(records):
    return dict(houses=[{'실험공간':x['city']+' '+x['id'],'실험면적 m²':x['experimental_area_m2'],
        '실험체적 m³':x['experimental_volume_m3'],'준공연도':x['built_year'],'표 ACH50 1/h':x['reported_table_ach50_h'],
        '다른 본문 ACH50 1/h':x['alternate_reported_ach50_h'],'자연 외기교환율':'미확보'} for x in records['houses']],
        cadr=[{'시험단계':x['level'],'챔버CADR m³/min':x['cadr_m3_min'],'환산 m³/h':x['cadr_m3_h'],
            '시험 범위':x['particle_scope'],'기종·소비전력':'미확보'} for x in records['chamber_cadr']],
        costs=[{'과거 모델':x['model'],'시험 표준사용면적 m²':x['test_standard_area_m2'],
            '2023-04 시험구입가 원':x['test_purchase_price_krw'],'2023-05 필터 연비용 원':x['reported_annual_filter_cost_krw'],
            '표준운전 연전기비 원':x['reported_annual_energy_cost_krw'],'권장 교체 개월':x['recommended_filter_interval_months'],
            '당시 단종 표시':'예' if x['discontinued_as_reported_2023'] else '아니오',
            '당시 품질 태그':' · '.join(x['historical_quality_flags']) or '이 표의 별도 태그 없음'} for x in records['historical_costs']])


def html_report(doc):
    refs=reference_tables(doc['reference_snapshot'])
    intervals=[{'구간':x['label'],'시작 h':x['start_h'],'종료 h':x['end_h'],'체류':x['occupied'],
        '기준 평균 µg/m³':x['base_mean_ug_m3'],'대안 평균 µg/m³':x['policy_mean_ug_m3'],
        '기준 종료 µg/m³':x['base_end_ug_m3'],'대안 종료 µg/m³':x['policy_end_ug_m3']} for x in doc['rows']]
    p=['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
       '<title>실내 정화 운전 일정 비교</title><style>body{font:16px/1.6 system-ui;max-width:1100px;margin:32px auto;padding:0 24px;color:#173a49}.note{background:#fff1d9;padding:16px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #ccd9df;padding:9px;text-align:left;vertical-align:top}th{background:#edf4f6}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#12617d}</style>',
       '<h1>실내 정화 운전 일정 비교</h1><p>질문: '+escape(doc['request']['question'])+'</p>',
       '<p class="note">구간별 사용자 관측 주장·대용값·가정에 따른 완전혼합 수지 계산입니다. 실제 현장의 정책 인과효과·건강효과가 아닙니다. 음의 감소량은 악화로 보존합니다.</p>',
       '<h2>요약</h2><p>'+escape(summary(doc))+'</p>',_table(result_rows(doc)),
       '<h2>시간순 기준·대안 계산</h2>',_table(intervals),
       '<h2>모델과 사용자 입력</h2><p>'+escape(doc['method'])+'</p><p>'+escape(doc['curve_note'])+'</p>',
       '<pre>'+escape(dumps(doc['request']))+'</pre>',
       '<h2>국내 참고 자료 · 자동 현장 입력 아님</h2><p>아래 실험공간·챔버 시험·과거 가격은 서로 일치하는 사업의 관측·비용 원장이 아닙니다. 표준사용면적을CADR로 자동 환산하거나 반올림된 에너지비에서 정확한W를 만들지 않습니다.</p>',
       _table(refs['houses']),_table(refs['cadr']),_table(refs['costs']),
       '<h2>미확보·전용 한계</h2><ul>']
    p.extend('<li>'+escape(x)+'</li>' for x in doc['limitations'])
    p.append('</ul><h2>출처와 보존 해시</h2>')
    for s in doc['source_snapshot']['sources']:
        url=s.get('url','')
        if urlsplit(url).scheme in ('http','https'):
            p.append('<p><a href="'+escape(url,quote=True)+'">'+escape(SOURCE_TITLES.get(s['id'],s['id']))+'</a><br>SHA256 '+escape(s['sha256'])+'</p>')
    p.append('<p>입력·근거·결과 지문: '+fingerprint(doc)+'</p><details><summary>전체 기록과 버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(p)


def csv_report(doc):
    stream=io.StringIO(newline='');w=csv.writer(stream,lineterminator='\n')
    w.writerow(['section','index','value_json']);w.writerow(['document',0,dumps(doc)])
    for i,row in enumerate(result_rows(doc)):w.writerow(['metric',i,dumps(row)])
    for i,row in enumerate(doc['rows']):w.writerow(['segment',i,dumps(row)])
    return '\ufeff'+stream.getvalue()
