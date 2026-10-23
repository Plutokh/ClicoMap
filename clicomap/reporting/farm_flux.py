"""Portable signed flux results with explicit incomplete-period coverage."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps, fingerprint


def display(x):
    return '미산출' if x is None else f'{x:,.6g}' if type(x) in (int, float) else str(x)


def summary(doc):
    r = doc['result']
    if doc['request']['mode'] == 'public':
        o = doc['reference_snapshot']
        rate = ('필수 측정값이 빠져 순배출속도는 미산출입니다.' if r['kg_h'] is None else
                f"순배출속도는 {display(r['kg_h'])}kg/h입니다.")
        period = ('기간 질량은 미산출입니다.' if r['period_mass_kg'] is None else
                  f"명시한 전용 시간의 가정 질량은 {display(r['period_mass_kg'])}kg입니다.")
        return (f"장성 {o['group_label']} {o['date']}의 회차 평균으로 재계산한 {doc['request']['pollutant']} 결과입니다. "
                f"{rate} {period} "
                '정확한 측정시간·시간별 원시 관측이 없으므로 실제 기간 총배출로 간주하지 않습니다. NH3 온도·압력 기준은 명시한 재계산 가정입니다.')
    cost = ('입력 비용이 부족해 비용 차이는 미산출입니다.' if r['scenario_cost_saving_krw'] is None else
            f"입력 비용 차이(기준−대안)는 {display(r['scenario_cost_saving_krw'])}원입니다.")
    return (f"{display(r['hours'])}시간의 {doc['request']['pollutant']} 순배출은 기준 {display(r['base_mass_kg'])}, "
            f"대안 {display(r['policy_mass_kg'])}kg입니다. 차이(기준−대안)는 {display(r['difference_kg'])}kg입니다. "
            f'{cost} 관측 주장·대용·가정에 따른 수지이며 정책 인과효과·건강편익·실제 전체비용은 미확정입니다.')


def result_rows(doc):
    r = doc['result']
    specs = ([('kg_h', '회차 평균의 순배출속도', 'kg/h', '공개 회차 평균+기준상태 가정'),
              ('g_head_h', '두당 순배출속도', 'g/두/h', '당일 보고 두수 사용'),
              ('period_mass_kg', '명시한 시간 전용 질량', 'kg', '시간 입력 시에만 가상 기간 적분'),
              ('published_annualized_ef_kg_head_year', '원문 공표 연환산 계수', 'kg/두/년', '실제 연간 총배출 아님'),
              ('diagnostic_annualized_ef_kg_head_year', '재계산 연환산 감사값', 'kg/두/년', '공표값을 대체하지 않음')]
             if doc['request']['mode'] == 'public' else
             [('base_mass_kg', '기준 전체기간 순배출', 'kg', '모든 구간 입력이 있을 때만 산출'),
              ('policy_mass_kg', '대안 전체기간 순배출', 'kg', '모든 구간 입력이 있을 때만 산출'),
              ('difference_kg', '순배출 차이 (기준−대안)', 'kg', '음수는 증가; 정책 인과효과 아님'),
              ('base_covered_hours', '기준 산출 가능 시간', 'h', '전체시간 대비 자료 충족 범위'),
              ('policy_covered_hours', '대안 산출 가능 시간', 'h', '전체시간 대비 자료 충족 범위'),
              ('base_known_subtotal_kg', '기준 자료 있는 구간만 소계', 'kg', '불완전하면 전체기간으로 비교 금지'),
              ('policy_known_subtotal_kg', '대안 자료 있는 구간만 소계', 'kg', '불완전하면 전체기간으로 비교 금지'),
              ('scenario_cost_saving_krw', '입력 비용 차이 (기준−대안)', '원', '입력 시나리오, 실제 지급 검증 아님')])
    specs += [('actual_installation_paid_krw', '같은 사업 실제 설치 지급액', '원', '미확보'),
              ('actual_incremental_om_paid_krw', '같은 사업 실제 증분운영 지급액', '원', '미확보'),
              ('causal_policy_reduction_kg', '정책 인과 감축량', 'kg', '수지 차이와 구분'),
              ('secondary_pm25_reduction_kg', '2차 PM2.5 감축', 'kg', '대기화학 미연결'),
              ('health_benefit_krw', '건강편익', '원', '노출·역학 미연결'),
              ('full_net_benefit_krw', '전체 순편익', '원', '미산출')]
    return [dict(항목=label, 값=display(r[k]), 단위=unit, 구분=status) for k, label, unit, status in specs]


def _table(rows):
    if not rows:
        return ''
    keys = list(rows[0])
    return '<div class="scroll"><table><tr>' + ''.join('<th>'+escape(k)+'</th>' for k in keys) + '</tr>' + ''.join(
        '<tr>' + ''.join('<td>'+escape(display(r.get(k)))+'</td>' for k in keys) + '</tr>' for r in rows) + '</table></div>'


def html_report(doc):
    intervals = ([{'관측ID':x['observation_id'], '순배출 kg/h':x['kg_h'],
                   '배기−외기 농도':x['net_concentration'], '미확보 항목':x['missing']} for x in doc['rows']]
                 if doc['request']['mode']=='public' else
                 [{'구간':x['label'], '시간 h':x['hours'], '기준 kg/h':x['base_kg_h'], '대안 kg/h':x['policy_kg_h'],
                   '기준 kg':x['base_mass_kg'], '대안 kg':x['policy_mass_kg'], '차이 kg':x['difference_kg'],
                   '기준 미확보':x['base_missing'], '대안 미확보':x['policy_missing'], '근거 구분':x['evidence']} for x in doc['rows']])
    p = ['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
         '<title>돈사 관측·조건별 배출 수지</title><style>body{font:16px/1.6 system-ui;max-width:1100px;margin:32px auto;padding:0 24px;color:#173a49}.note{background:#fff1d9;padding:16px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #ccd9df;padding:9px;text-align:left;vertical-align:top}th{background:#edf4f6}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>',
         '<h1>돈사 관측·조건별 배출 수지</h1><p>질문: '+escape(doc['request']['question'])+'</p>',
         '<p class="note">공개 회차 평균의 재계산 또는 사용자가 명시한 관측 주장·대용값·가정에 따른 수지입니다. 농도 감소를 정책 질량 감축으로 자동 치환하지 않습니다.</p>',
         '<h2>요약</h2><p>'+escape(summary(doc))+'</p>', _table(result_rows(doc)),
         '<h2>구간별 계산</h2>', _table(intervals), '<h2>입력과 기준</h2><p>'+escape(doc['method'])+'</p>',
         '<pre>'+escape(dumps(doc['request']))+'</pre>']
    if doc['reference_snapshot']:
        p += ['<h2>선택한 공개 측정회차 · 원문 공표값 보존</h2>', '<pre>'+escape(dumps(doc['reference_snapshot']))+'</pre>']
    p += ['<h2>다른 국내 실험 · 같은 사업으로 결합하지 않은 근거</h2>',
          '<pre>'+escape(dumps(doc['research_snapshot']))+'</pre>']
    p += ['<h2>미확보·전용 한계</h2><ul>'] + ['<li>'+escape(x)+'</li>' for x in doc['limitations']] + ['</ul><h2>출처와 보존 해시</h2>']
    for s in doc['source_snapshot']['sources']:
        url = s.get('url', '')
        if urlsplit(url).scheme in ('http', 'https'):
            p.append('<p><a href="'+escape(url, quote=True)+'">'+escape(s['title'])+'</a><br>SHA256 '+escape(s['sha256'])+'</p>')
    p += ['<p>계산 기록 지문: '+fingerprint(doc)+'</p><details><summary>전체 기록과 버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>']
    return ''.join(p)


def csv_report(doc):
    stream = io.StringIO(newline=''); w = csv.writer(stream, lineterminator='\n')
    w.writerow(['section', 'index', 'value_json']); w.writerow(['document', 0, dumps(doc)])
    for i, row in enumerate(result_rows(doc)):
        w.writerow(['metric', i, dumps(row)])
    for i, row in enumerate(doc['rows']):
        w.writerow(['interval', i, dumps(row)])
    return '\ufeff' + stream.getvalue()
