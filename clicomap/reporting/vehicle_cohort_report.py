"""Portable hot-exhaust account, including inputs, assumptions and data versions."""
import csv
from html import escape
from io import StringIO

from clicomap.planning.documents import fingerprint, dumps


def freeze(result, context, versions, factor_rows):
    from copy import deepcopy
    body=deepcopy(dict(result=result,context=context,versions=versions,factors=factor_rows))
    return dict(schema_version=1,application='ClicoMap vehicle cohorts',content_hash=fingerprint(body),**body)


def checked(record):
    body={k:record[k] for k in ('result','context','versions','factors')}
    if record.get('schema_version')!=1 or record.get('application')!='ClicoMap vehicle cohorts' or fingerprint(body)!=record.get('content_hash'):
        raise ValueError('차량군 계산 기록이 변경됐습니다.')
    return record['result']


def summary(record):
    r=checked(record)
    return '\n\n'.join([record['context']['label'],
        *(f'{p} 열간 배기관 감축: {r["totals"][p]["reduction_kg"]:,.6g} kg (조건부 산출)' for p in ('NOx','PM2.5')),
        '실제 관측된 정책 효과가 아닙니다. 대기 PM2.5 농도·건강편익·전체 사회적 비용은 미산출입니다.'])


def results_csv(record):
    r=checked(record); s=StringIO(newline=''); w=csv.writer(s)
    w.writerow(['차량군','물질','기준 kg','정책 kg','감축 kg','계수 ID','출처 페이지','결과 해시'])
    for row in r['rows']:
        identity=row['id']; identity="'"+identity if identity.lstrip().startswith(('=','+','-','@')) else identity
        w.writerow([identity,row['pollutant'],row['reference_kg'],row['policy_kg'],row['reduction_kg'],
                    ', '.join(row['factor_ids']),', '.join(map(str,row['source_pages'])),record['content_hash']])
    return ('\ufeff'+s.getvalue()).encode('utf-8')


def report_html(record):
    r=checked(record)
    def e(x):return escape(str(x))
    rows=''.join('<tr>'+''.join('<td>'+e(row[k])+'</td>' for k in ('id','pollutant','reference_kg','policy_kg','reduction_kg','factor_ids','source_pages'))+'</tr>' for row in r['rows'])
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>차량군 주행·배출계수 보고서</title><style>body{{font-family:system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:20px;line-height:1.7;color:#18302d}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{border:1px solid #ccdcd6;padding:8px;overflow-wrap:anywhere}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}</style>
<h1>차량군 주행·배출계수 보고서</h1><pre>{e(summary(record))}</pre>
<h2>계산</h2><p>Σ VKT(km) × 속도구간별 EF(g/km) × 열화계수 × (1−물질별 장치 저감률) ÷ 1,000. 속도 비중은 VKT 가중치입니다.</p>
<table><tr><th>차량군</th><th>물질</th><th>기준 kg</th><th>정책 kg</th><th>감축 kg</th><th>계수 ID</th><th>PDF 쪽</th></tr>{rows}</table>
<h2>주행 근거·가정</h2><ul>{''.join('<li>'+e(x)+'</li>' for x in r['assumptions'])}</ul>
<h2>제외된 계산 범위</h2><ul>{''.join('<li>'+e(x)+'</li>' for x in r['excluded_components'])}</ul>
<h2>사용한 조건과 출처</h2><pre>{e(dumps(record['context']))}</pre><pre>{e(dumps(r['cohorts']))}</pre>
<h2>자료 버전</h2><pre>{e(dumps(record['versions']))}</pre><h2>적용 계수 원장</h2><pre>{e(dumps(record['factors']))}</pre>
<p>결과 해시 {e(record['content_hash'])}</p></html>'''
