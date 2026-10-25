"""Portable hot-exhaust account, including inputs, assumptions and data versions."""
import csv
from html import escape
from io import StringIO

from clicomap.planning.documents import fingerprint, dumps
from clicomap.data_access.regional_roads import UNIT_LABELS


def freeze(result, context, versions, factor_rows, *, requested_targets=None,historical_context=None,answer_scope_source=None):
    from copy import deepcopy
    body=deepcopy(dict(result=result,context=context,versions=versions,factors=factor_rows))
    if requested_targets is not None:
        from clicomap.planning.cohort_question import answer_scope,validate_source
        validate_source(answer_scope_source)
        if historical_context is not None:
            from clicomap.planning.question_history import checked as checked_history
            body['historical_context']=deepcopy(checked_history(historical_context))
        body['answer_scope_source']=deepcopy(answer_scope_source)
        body['answer_scope']=answer_scope(body['result'],body['context'],requested_targets,body.get('historical_context'))
        if 'overview' in answer_scope_source:
            from clicomap.planning.cohort_overview import build,validate_source as validate_overview_source
            validate_overview_source(answer_scope_source['overview'])
            body['answer_overview']=build(body['result'],body['context'],body['answer_scope'],body.get('historical_context'))
    elif historical_context is not None or answer_scope_source is not None:
        raise ValueError('차량군 질문의 요청 항목과 관측·작성 근거를 함께 지정하세요.')
    return dict(schema_version=1,application='ClicoMap vehicle cohorts',content_hash=fingerprint(body),**body)


def checked(record):
    body={k:record[k] for k in ('result','context','versions','factors')}
    for key in ('answer_scope','answer_scope_source','historical_context','answer_overview'):
        if key in record:body[key]=record[key]
    if record.get('schema_version')!=1 or record.get('application')!='ClicoMap vehicle cohorts' or fingerprint(body)!=record.get('content_hash'):
        raise ValueError('차량군 계산 기록이 변경됐습니다.')
    result=record['result']
    extended=any(k in record for k in ('answer_scope','answer_scope_source','historical_context','answer_overview'))
    if extended:
        from clicomap.planning.cohort_question import answer_scope,validate_source
        validate_source(record.get('answer_scope_source'))
        if not isinstance(record.get('answer_scope'),dict):raise ValueError('차량군 질문의 답변 범위가 없습니다.')
        history=record.get('historical_context')
        if history is not None:
            from clicomap.planning.question_history import checked as checked_history
            checked_history(history)
        if record['answer_scope']!=answer_scope(result,record['context'],record['answer_scope'].get('requested_targets'),history):
            raise ValueError('차량군 질문의 답변 범위와 계산·관측 원장이 다릅니다.')
        if 'overview' in record['answer_scope_source'] or 'answer_overview' in record:
            from clicomap.planning.cohort_overview import build,validate_source as validate_overview_source
            validate_overview_source(record['answer_scope_source'].get('overview'))
            if record.get('answer_overview')!=build(result,record['context'],record['answer_scope'],history):
                raise ValueError('차량군 짧은 답변과 상세 원장이 다릅니다.')
    if extended or any(c.get('speed_profile_provenance') or c.get('activity_reference_provenance') for c in result['cohorts']):
        from clicomap.planning.traffic_speed import validate_cohort_profile,aggregation_sensitivity
        from clicomap.planning.vehicle_cohorts import evaluate_cohorts
        from clicomap.planning.vehicle_activity import validate_reference
        for c in result['cohorts']:validate_cohort_profile(c)
        for c in result['cohorts']:validate_reference(c,result['inventory_year'])
        replay=evaluate_cohorts(result['cohorts'],record['factors'],inventory_year=result['inventory_year'],assumptions_confirmed=True)
        if {k:v for k,v in result.items() if k!='speed_aggregation_sensitivity'}!=replay:
            raise ValueError('공개 속도 차량군 기록과 배출량 재계산이 다릅니다.')
        if any(c.get('speed_profile_provenance') for c in result['cohorts']) and result.get('speed_aggregation_sensitivity')!=aggregation_sensitivity(result,record['factors']):
            raise ValueError('속도 집계 방식 민감도와 적용 계수가 다릅니다.')
    return record['result']


def summary(record):
    r=checked(record)
    if 'answer_overview' in record:
        from .cohort_overview import summary as brief_summary
        return brief_summary(record)
    if 'answer_scope' in record:
        from .cohort_question import summary_lines
        return '\n\n'.join([record['context']['label'],*summary_lines(record),
            '실제 관측된 정책 효과가 아닙니다. 미확보 항목을0으로 계산하지 않습니다.'])
    return '\n\n'.join([record['context']['label'],
        *(['도로 관측 기반 조건부 환산입니다. 선택 지점·방향·시간구간만 평가하며, 연료·연식별 실제 VKT나 시군구 전체 배출량이 아닙니다.']
          if any(c.get('road_observation_provenance') for c in r['cohorts']) else []),
        *(['TOPIS 공개 시간대 속도를 조건부 전용했습니다. 실제 차량군 속도·VKT 분포가 아니며 가중치·기간 전용 가정을 보고서에 보존했습니다.']
          if any(c.get('speed_profile_provenance') for c in r['cohorts']) else []),
        *(['기준 VKT는2025년 시도 측정치 요약에 별도 대수·기간을 적용한 대용 계산입니다. 2024년까지의 가중 추정치와 방법이 다르며 원문 연간 총량·연식별 현장 관측이 아닙니다.']
          if any(c.get('activity_reference_provenance') for c in r['cohorts']) else []),
        *(f'{p} 열간 배기관 감축: {r["totals"][p]["reduction_kg"]:,.6g} kg (조건부 산출)' for p in ('NOx','PM2.5')),
        '실제 관측된 정책 효과가 아닙니다. 대기 PM2.5 농도·건강편익·전체 사회적 비용은 미산출입니다.'])


def results_csv(record):
    r=checked(record); s=StringIO(newline=''); w=csv.writer(s)
    observed=any(c.get('road_observation_provenance') for c in r['cohorts'])
    speed_profile=any(c.get('speed_profile_provenance') for c in r['cohorts'])
    activity_profile=any(c.get('activity_reference_provenance') for c in r['cohorts'])
    question='answer_scope' in record
    from .cohort_question import csv_columns,csv_rows
    w.writerow(['차량군','물질','기준 kg','정책 kg','감축 kg','계수 ID','출처 페이지','결과 해시']+
               (['주행자료 구분','교통량 원문 ID','속도 원문 ID'] if observed else [])+
               (['시간대속도 구분','VKT 가중치 구분','기간 전용 가정','속도 출처 SHA256'] if speed_profile else [])+
               (['주행거리 근거','통계방법 단절연도','원문 연간총량 제공'] if activity_profile else [])+
               (csv_columns() if question else []))
    for row in r['rows']:
        identity=row['id']; identity="'"+identity if identity.lstrip().startswith(('=','+','-','@')) else identity
        provenance=next((c.get('road_observation_provenance') for c in r['cohorts'] if c['id']==row['id']),None)
        extra=([provenance['status'],provenance['volume_observation']['id'],provenance['speed_observation']['id']]
               if observed and provenance else ['직접입력/시도평균 대용','',''] if observed else [])
        extra=["'"+x if isinstance(x,str) and x.lstrip().startswith(('=','+','-','@')) else x for x in extra]
        if speed_profile:
            profile=next((c.get('speed_profile_provenance') for c in r['cohorts'] if c['id']==row['id']),None)
            extra+=([profile['status'],profile['inputs']['weight_basis'],str(profile['period_transfer_assumed']),
                ', '.join(sorted({v['source_sha256'] for v in profile['material']['rows']}))] if profile else ['직접 입력','','',''])
        if activity_profile:
            p=next((c.get('activity_reference_provenance') for c in r['cohorts'] if c['id']==row['id']),None)
            extra+=([p['status'],2025,False] if p else ['기존 주행 조건','',''])
        w.writerow([identity,row['pollutant'],row['reference_kg'],row['policy_kg'],row['reduction_kg'],
                    ', '.join(row['factor_ids']),', '.join(map(str,row['source_pages'])),record['content_hash']]+extra+
                   (['계산','','','','','',''] if question else []))
    if question:
        blanks=['']*(3*observed+4*speed_profile+3*activity_profile)
        for row in csv_rows(record):
            row=["'"+x if isinstance(x,str) and x.lstrip().startswith(('=','+','-','@')) else x for x in row]
            w.writerow(['','','','','','','',record['content_hash']]+blanks+row)
    return ('\ufeff'+s.getvalue()).encode('utf-8')


def report_html(record):
    r=checked(record)
    from .traffic_speed import profile_fragment
    from .vehicle_activity import fragment as activity_fragment
    from .cohort_question import fragment as question_fragment
    if 'answer_overview' in record:
        from .cohort_overview import fragment as question_fragment
    def e(x):return escape(str(x))
    rows=''.join('<tr>'+''.join('<td>'+e(row[k])+'</td>' for k in ('id','pollutant','reference_kg','policy_kg','reduction_kg','factor_ids','source_pages'))+'</tr>' for row in r['rows'])
    observations=[]
    for c in r['cohorts']:
        p=c.get('road_observation_provenance')
        if not p: continue
        v,s=p['volume_observation'],p['speed_observation']
        distance_info=''
        if p.get('distance_reference'):
            d=p['distance_reference']
            distance_info=f"<p>거리 근거: 공식 링크 {e(d['link_id'])}, {e(d['length_km'])} km, 원문 SHA-256 {e(d['source_sha256'])}. 공간 후보.</p><p>{e(p['distance_assumption'])}</p>"
        observations.append(f'''<h2>관측값·대용값·가정 구분</h2>
<p>원문 관측 통과량: {e(v[p['category']])} {e(UNIT_LABELS.get(v['unit'],v['unit']))} · {e(v['location'])} · {e(v['direction'])} · {e(v['window'])} · {e(v['period'])}.</p>
<p>원문 관측 도로 속도: {e(s['speed_kmh'])} km/h · {e(s['location'])} · {e(s['direction'])} · {e(s['window'])} · {e(s['period'])}.</p>
<p>속도 적용: {e(p['speed_usage'])}. 지점·가로축·시간·차량군 결합 미검증.</p>
<p>환산 가정: 대표 구간거리 {e(p['distance_km'])} km × 차량군 배분비 {e(p['fleet_fraction'])} × 관측 시간구간 반복 {e(p['repetitions'])}회.</p>
{distance_info}
<p>조건부 기준 VKT: {e(p['reference_total_vkt_km'])} 차량·km. {e(p['scope'])}.</p>
<p>전용 근거/가정: {e(p['transfer_note'])}</p>
<p>교통량 원문 {e(v['source_file'])}, 행 {e(v['source_row'])}, PDF 쪽 {e(v['source_page'])}, SHA-256 {e(v['source_sha256'])}.</p>
<p>속도 원문 {e(s['source_file'])}, 행 {e(s['source_row'])}, PDF 쪽 {e(s['source_page'])}, SHA-256 {e(s['source_sha256'])}.</p>''')
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>차량군 주행·배출계수 보고서</title><style>body{{font-family:system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:20px;line-height:1.7;color:#18302d}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{border:1px solid #ccdcd6;padding:8px;overflow-wrap:anywhere}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}</style>
<h1>차량군 주행·배출계수 보고서</h1><pre>{e(summary(record))}</pre>{question_fragment(record)}
<h2>계산</h2><p>Σ VKT(km) × 속도구간별 EF(g/km) × 열화계수 × (1−물질별 장치 저감률) ÷ 1,000. 속도 비중은 VKT 가중치입니다.</p>
<table><tr><th>차량군</th><th>물질</th><th>기준 kg</th><th>정책 kg</th><th>감축 kg</th><th>계수 ID</th><th>PDF 쪽</th></tr>{rows}</table>
{''.join(observations)}{profile_fragment(r)}{activity_fragment(r)}
<h2>주행 근거·가정</h2><ul>{''.join('<li>'+e(x)+'</li>' for x in r['assumptions'])}</ul>
<h2>제외된 계산 범위</h2><ul>{''.join('<li>'+e(x)+'</li>' for x in r['excluded_components'])}</ul>
<h2>사용한 조건과 출처</h2><pre>{e(dumps(record['context']))}</pre><pre>{e(dumps(r['cohorts']))}</pre>
<h2>자료 버전</h2><pre>{e(dumps(record['versions']))}</pre><h2>적용 계수 원장</h2><pre>{e(dumps(record['factors']))}</pre>
<p>결과 해시 {e(record['content_hash'])}</p></html>'''
