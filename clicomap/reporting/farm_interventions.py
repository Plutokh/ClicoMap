"""Observed context differences and gated activity assumptions, kept separate."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps, fingerprint


def display(x):
    return '미산출' if x is None else f'{x:,.6g}' if type(x) in (int,float) else str(x)


def summary(doc):
    r = doc['result']; c = doc['selected_case']
    transfer = ('활동량 전용을 요청하지 않아 대상 기간 질량은 미산출입니다.' if r['transfer_state']=='not_requested' else
                '대상 조건이 관측 범위와 맞지 않거나 입력이 부족해 전용 질량은 미산출입니다.' if r['transfer_state']=='outside_support' else
                f"명시한 두수·시간을 전용한 가정 질량 차이(비교−처리)는 {display(r['difference_transfer_kg'])}kg입니다.")
    return (f"{c['label']}: NH3 공표 평균은 비교 {display(c['control_mean'])}, 처리 {display(c['treatment_mean'])}{c['original_unit']}입니다. "
            f"원문 공표 감소율은 {display(c['published_reduction_pct'])}%, 표시 평균으로 계산한 감소율은 "
            f"{display(r['ratio_of_displayed_means_reduction_pct'])}%입니다. 음수는 증가입니다. {transfer} "
            '일반 정책 인과효과·전체 공정 감축·실제 설치/운영비·건강편익은 미산출입니다.')


def result_rows(doc):
    r = doc['result']; unit = r['original_unit']
    specs = [('control_reported_mean','비교 돈방 원문 평균',unit,'선택한 실증 조건 보고값'),
             ('treatment_reported_mean','처리 돈방 원문 평균',unit,'선택한 실증 조건 보고값'),
             ('difference_original_unit','표시 평균의 차이 (비교−처리)',unit,'원문 평균의 산술 차이'),
             ('published_reduction_pct','원문 공표 감소율','%','반올림·집계 정의 차이를 보존'),
             ('ratio_of_displayed_means_reduction_pct','표시 평균으로 계산한 감소율','%','원문 공표 감소율과 별도'),
             ('difference_g_head_h','시간당 두당 평균 차이','g/두/h','일 단위는24로 나눈 단위환산'),
             ('control_transfer_kg','전용 가정의 비교 질량','kg','전용 범위 충족과 명시한 두수·시간 필요'),
             ('treatment_transfer_kg','전용 가정의 처리 질량','kg','대상 실제 관측값 아님'),
             ('difference_transfer_kg','전용 질량 차이 (비교−처리)','kg','음수는 증가;인과효과와 다름'),
             ('causal_policy_reduction_kg','일반 정책 인과 감축량','kg','미확보'),
             ('whole_chain_nh3_reduction_kg','전체 공정 NH3 감축','kg','ATAD·외부 저장·살포 등 미확보'),
             ('actual_installation_paid_krw','같은 사업 실제 설치 지급액','원','미확보'),
             ('actual_incremental_om_paid_krw','같은 사업 실제 증분운영 지급액','원','미확보'),
             ('secondary_pm25_reduction_kg','2차 PM2.5 감축','kg','대기화학 미연결'),
             ('health_benefit_krw','건강편익','원','미산출'),('full_net_benefit_krw','전체 순편익','원','미산출')]
    return [dict(항목=label,값=display(r[k]),단위=u,구분=status) for k,label,u,status in specs]


def context_rows(cases):
    return [dict(관측조건=c['label'],원문단위=c['original_unit'],비교평균=c['control_mean'],처리평균=c['treatment_mean'],
                 **{'공표 감소율 %':c['published_reduction_pct'],
                    '표시 평균 감소율 %':(1-c['treatment_mean']/c['control_mean'])*100},
                 비교n=c['control_n'],처리n=c['treatment_n'],표본단위=c['sample_unit']) for c in cases]


def _table(rows):
    if not rows:
        return ''
    keys = list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(display(r.get(k)))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table></div>'


def html_report(doc):
    p = ['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
         '<title>액비순환 실증 조건 검토</title><style>body{font:16px/1.6 system-ui;max-width:1100px;margin:32px auto;padding:0 24px;color:#173a49}.note{background:#fff1d9;padding:16px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #ccd9df;padding:9px;text-align:left;vertical-align:top}th{background:#edf4f6}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>',
         '<h1>액비순환 실증 조건 검토</h1><p>질문: '+escape(doc['request']['question'])+'</p>',
         '<p class="note">같은 시설의 처리·비교 돈방1개씩을 관측한 조건별 기술통계입니다. 다른 계절·시설에 하나의 감축률을 적용하지 않습니다. 전용 질량은 명시한 활동량 가정이며 실제 정책효과가 아닙니다.</p>',
         '<h2>요약</h2><p>'+escape(summary(doc))+'</p>',_table(result_rows(doc)),
         '<h2>전용 가능 범위·미확보</h2><ul>']
    p += ['<li>'+escape(x)+'</li>' for x in doc['issues']] or ['<li>전용을 요청하지 않았거나 최소 입력 범위를 충족했습니다. 외적 타당성 검증을 뜻하지 않습니다.</li>']
    p += ['</ul><h2>실제 관측 조건 비교</h2>',_table(context_rows(doc['context_comparison_snapshot'])),
          '<h2>선택한 원문 조건·표본·수치</h2><pre>'+escape(dumps(doc['selected_case']))+'</pre>',
          '<h2>사용자 입력과 계산 방식</h2><p>'+escape(doc['method'])+'</p><pre>'+escape(dumps(doc['request']))+'</pre>',
          '<h2>한계</h2><ul>']
    p += ['<li>'+escape(x)+'</li>' for x in doc['limitations']]+['</ul><h2>출처와 보존 해시</h2>']
    for s in doc['source_snapshot']['sources']:
        for label,url in [(s['title'],s['canonical_url']),('수집한 공개 배포 사본',s['url'])]:
            if urlsplit(url).scheme in ('http','https'):
                p.append('<p><a href="'+escape(url,quote=True)+'">'+escape(label)+'</a></p>')
        p.append('<p>SHA256 '+escape(s['sha256'])+'</p>')
    p += ['<p>계산 기록 지문: '+fingerprint(doc)+'</p><details><summary>전체 기록과 버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>']
    return ''.join(p)


def csv_report(doc):
    stream = io.StringIO(newline=''); w = csv.writer(stream,lineterminator='\n')
    w.writerow(['section','index','value_json']); w.writerow(['document',0,dumps(doc)])
    for n,row in enumerate(result_rows(doc)):
        w.writerow(['metric',n,dumps(row)])
    for n,row in enumerate(context_rows(doc['context_comparison_snapshot'])):
        w.writerow(['source_context',n,dumps(row)])
    return '\ufeff'+stream.getvalue()
