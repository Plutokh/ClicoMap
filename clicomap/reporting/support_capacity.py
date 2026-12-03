"""Support-count presentation and exports from one replayable financial record."""
import csv
from html import escape
import io,json
from urllib.parse import urlsplit


def number(value):return format(value,',')


def summary(doc):
    text='입력한 재원과 대당 지원금 '+number(doc['rate']['value_krw'])+'원으로 '+number(doc['conditional_quantity_upper'])+'가구분의 지원금을 편성할 수 있습니다. 상한 물량의 지원금은 '+number(doc['public_support_at_upper_krw'])+'원입니다. '
    r=doc['request'];p=doc['requested_plan']
    if notice:=doc.get('local_program_notice'):
        unit = '대당 최대 ' if notice.get('rate_is_cap') else '대당 '
        quantity = '최대 단가 기준 편성 가능 물량은 ' if notice.get('rate_is_cap') else '이 조건의 지원 상한은 '
        announced_label = '해당 모집 물량' if notice.get('scope') else '전체 보급물량'
        announced = notice.get('announced_units')
        if announced is not None:
            scale = f'{announced_label} {announced:,}대를'
        elif 'budget_krw' in notice:
            scale = f"공표 예산 {notice['budget_krw']:,}원을"
        else:
            scale = '입력하신 공공지원 예산을'
        text=(f"{notice['region_name']} {r['program_year']}년 공고의 {unit}{doc['rate']['value_krw']:,}원과 "
              f"{scale} 적용했습니다. {quantity}"
              f"{doc['conditional_quantity_upper']:,}대, 해당 지원금은 {doc['public_support_at_upper_krw']:,}원입니다. ")
        if notice.get('scope'):
            text += notice['scope']+'. '
        if snapshot:=notice.get('dated_remaining'):
            text+=f"{snapshot['as_of']} 기준 공표된 잔여물량은 {snapshot['units']:,}대였습니다. "
        if prior := notice.get('prior_support'):
            text += f"공개 실적은 {prior['year']}년 {prior['households']:,}가구, 가구당 {prior['unit_krw']:,}원입니다. "
    if r['eligible_quantity_cap'] is not None:text+='사용자가 밝힌 적격 상한 '+number(r['eligible_quantity_cap'])+'가구를 함께 적용했습니다. '
    if r['applicant_quantity'] is not None:text+='신청 '+number(r['applicant_quantity'])+'가구를 적격·실제 수혜 가구 수로 자동 간주하지 않았습니다. '
    if p['quantity'] is not None:
        text+='당초 계획 '+number(p['quantity'])+'가구는 그대로 유지하며 필요 지원금은 '+number(p['required_support_krw'])+'원입니다. '
        gap=max((row['gap_krw'] for row in p['fund_gaps']),default=0)
        if gap:text+='재원 한도의 부족액은 최대 '+number(gap)+'원이며 한도별 내역을 따로 표시했습니다. '
    if notice and notice.get('prior_support'):
        return text+f"{r['program_year']}년 실제 수혜와 현재 잔여 재원은 별도 확인이 필요합니다."
    if outcome := doc.get('reported_support_outcome'):
        return text+f"{r['program_year']}년 시 공개 지원 실적은 {outcome['units']:,}대입니다. 실제 지급액과 현재 잔여 재원은 별도 확인이 필요합니다."
    return text+'현재 신청 가능한 사업·잔여 재원·실제 수혜 가구 수는 확인 전입니다. 전체 설치비나 감축량의 계산은 아닙니다.'


def allocation_rows(doc):
    gaps={x['id']:x['gap_krw'] for x in doc['requested_plan']['fund_gaps']}
    rows=[]
    for row in doc['fund_ledger']:
        label={'budget_krw':'공공지원 합계 한도','boiler_fund_krw':'보일러 전용 한도',
               'notice_implied_ceiling':'공고 물량 × 지원금 (산정 한도)',
               'notice_budget_krw':'해당 연도 공고 예산'}[row['id']]
        item=dict(재원=label,한도_원=row['ceiling_krw'],상한물량_지원금_원=row['used_support_at_upper_krw'],잔액_원=row['remainder_krw'])
        if gaps:item.update(당초계획_필요지원금_원=doc['requested_plan']['required_support_krw'],당초계획_부족액_원=gaps[row['id']])
        rows.append(item)
    return rows


def application_rows(doc):
    r=doc['request'];known=lambda value:'미제공' if value is None else value
    notice=doc.get('local_program_notice')
    capped=notice and notice.get('rate_is_cap')
    rows=[dict(항목='최대 단가 기준 편성 가능 가구 수' if capped else '예산만 본 지원 상한',
               값=doc['budget_only_quantity_upper'],구분='참고 지원단가로 계산한 가구분'),
        dict(항목='신청 가구 수',값=known(r['applicant_quantity']),구분='사용자 신고 · 적격 상한으로 자동 대입하지 않음'),
        dict(항목='지원 적격 상한',값=known(r['eligible_quantity_cap']),구분='사용자 선언 · 현장 검증 전'),
        dict(항목='당초 지원 계획',값=known(r['requested_quantity']),구분='입력 계획 보존 · 예산상 상한으로 덮어쓰지 않음'),
        dict(항목='실제 수혜 확정 가구',값='현재 확인 전',구분='사업 공고·적격 심사·시공·집행 자료 필요')]
    if notice:
        if 'announced_units' in notice:
            rows.insert(1,dict(항목='공고 보급물량(대)',값=notice['announced_units'],구분=notice.get('scope','공고에 명시된 전체 물량')))
        if snapshot:=notice.get('dated_remaining'):
            rows.insert(2,dict(항목='당시 잔여물량(대)',값=snapshot['units'],구분=f"{snapshot['as_of']} 공표 기준"))
        if prior := notice.get('prior_support'):
            rows[-1]['항목'] = f"{r['program_year']}년 실제 수혜 가구"
            rows.append(dict(항목=f"{prior['year']}년 공표 지원 가구", 값=prior['households'], 구분=prior['basis']))
    if outcome := doc.get('reported_support_outcome'):
        rows[-1] = dict(항목=f"{r['program_year']}년 공표 지원 대수",값=outcome['units'],구분=outcome['basis'])
    return rows


def _rate_source(doc):
    if notice:=doc.get('local_program_notice'):
        label = ' · 대당 최대액' if notice.get('rate_is_cap') else ''
        return notice, f"{doc['request']['program_year']}년 {notice['region_name']} 공식 공고{label}"
    basis='2025공개표를 신규 설계에 전용' if doc['request']['unit_support_basis']=='reference_2025_design' else '사용자 신규 설계 가정'
    return doc['source_snapshot']['catalog']['sources'][0], basis


def present_review(review):
    from .municipal_brief import validate
    validate(review);result=review['result'];doc=result['document'];r=doc['request']
    source,basis=_rate_source(doc)
    return dict(region=r['region_name'],headline=summary(doc),quantity=doc['conditional_quantity_upper'],support_krw=doc['public_support_at_upper_krw'],unit_krw=doc['rate']['value_krw'],
        remainder_krw=min(row['remainder_krw'] for row in doc['fund_ledger']),allocations=allocation_rows(doc),applications=application_rows(doc),
        source=source,rate_basis=basis,quantity_label=result['metrics'][0]['label'],
        requested_plan=doc['requested_plan'],conditions=result['limitations'],record_id=result['seal'][:12])


def _render(result,packet,history=None,trace=None):
    doc=result['document'];r=doc['request'];esc=lambda value:escape(str(value),quote=True)
    def table(rows):
        if not rows:return '<p>설정한 항목 없음</p>'
        keys=list(rows[0]);cell=lambda value:'미입력·확인 전' if value is None else value
        return '<div class="scroll"><table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(cell(row.get(k)))+'</td>' for k in keys)+'</tr>' for row in rows)+'</table></div>'
    section=lambda title,body:'<section><h2>'+esc(title)+'</h2>'+body+'</section>'
    body=section('예산상 지원 물량과 재원',table(allocation_rows(doc)))+section('신청·적격·당초 계획',table(application_rows(doc)))
    body+=section('계산에 사용한 조건',table(result['inputs']))
    body+=section('실제 자료·가정·확인할 자료','<ul>'+''.join('<li>'+esc(s)+'</li>' for s in result['limitations'])+'</ul>')
    source,_=_rate_source(doc)
    if urlsplit(source['url']).scheme in ('http','https'):
        stamp='<p>SHA256 '+esc(source['sha256'])+'</p>' if source.get('sha256') else '<p>공고 게시일 '+esc(source['published'])+'</p>'
        availability='현재 접수·잔여 물량은 별도로 확인합니다.' if doc.get('local_program_notice') else '현재 신청 가능성이나 사용자 지정 단가를 검증한 원문이라는 뜻은 아닙니다.'
        supplement = ''.join('<p><a href="'+esc(source[key])+'">'+label+'</a></p>'
                             for key,label in (('budget_url','예산 공표 원문'),('window_url','접수기간 공고'))
                             if key in source and urlsplit(source[key]).scheme in ('http','https'))
        body+=section('참고 공개 사업의 원문','<a href="'+esc(source['url'])+'">'+esc(source['title'])+'</a>'+supplement+stamp+'<p>'+availability+'</p>')
    if outcome := doc.get('reported_support_outcome'):
        body+=section('지원 실적의 원문','<a href="'+esc(outcome['url'])+'">'+esc(outcome['title'])+'</a>')
    if trace:body+=section('원문 해석과 계산 전달',table(trace['rows']))
    if history:body+='<details><summary>지역의 과거 관측 · 지원 물량과 별도 참고</summary>'+table([dict(월=m['month'],PM25_ug_m3=m['pm25'],유효일=m['valid_days'],달력일=m['expected_days']) for m in history['monthly']])+'<p>'+esc(history['reason'])+'</p></details>'
    payload=json.dumps(packet,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>지원 물량 사전 검토</title><style>body{max-width:1200px;margin:30px auto;padding:0 22px;background:#f3f6f8;color:#182f3c;font:14px/1.7 system-ui}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}section{background:white;border:1px solid #d6e0e6;border-top:3px solid #247eaa;padding:18px;min-width:0}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:12px}td,th{text-align:left;padding:7px;border-bottom:1px solid #d6e0e6}pre{white-space:pre-wrap;overflow-wrap:anywhere}@media(max-width:780px){.grid{grid-template-columns:1fr}}@media print{.grid{display:block}section{break-inside:avoid}}</style><h1>'+esc(r['region_name'])+' · 예산으로 지원할 수 있는 물량</h1><p>'+esc(result['summary'])+'</p><main class="grid">'+body+'</main><details><summary>재현 가능한 계산 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    buf=io.StringIO(newline='');writer=csv.writer(buf);writer.writerow(['구분','항목','값','단위','근거'])
    def safe(value):
        if value is None:value='미입력·확인 전'
        return json.dumps({'text':value},ensure_ascii=False) if isinstance(value,str) else value
    def emit(row):writer.writerow([safe(v) for v in row])
    for metric in result['metrics']:emit(['지원 물량',metric['label'],metric['value'],metric['unit'],metric['basis']])
    for row in allocation_rows(doc):
        for key,value in row.items():
            if key!='재원':emit(['재원',row['재원']+' '+key,value,'원','사용자 재원과 명시 지원단가 · 실제 집행 전'])
    for row in application_rows(doc):emit(['신청·적격·계획',row['항목'],row['값'],'대' if row['항목'].endswith('(대)') else '가구',row['구분']])
    for item in result['inputs']:emit(['입력',item['label'],item['value'],item['unit'],item['basis']])
    content=buf.getvalue().encode('utf-8-sig')
    if trace:
        from clicomap.assistant.interpretation import append_csv
        content=append_csv(content,trace)
    return dict(html=html,csv=content,json=payload)


def exports_result(result):
    from clicomap.assistant.conversation_models import validate_result
    validate_result(result);return _render(result,result)


def exports_review(review):
    from .municipal_brief import validate
    validate(review);return _render(review['result'],review,review['observations'],review.get('interpretation'))
