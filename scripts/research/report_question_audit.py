"""Readable, escaped audit report, including remaining clarification cases."""
from hashlib import sha256
from html import escape
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2];DIRECTORY=ROOT/'data/question_audit/2026-11-05'


def read(name):return json.loads((DIRECTORY/name).read_text(encoding='utf-8'))
def esc(value):return escape(str(value),quote=True)
def table(rows):
    keys=list(rows[0]);return '<table><thead><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(row[k])+'</td>' for k in keys)+'</tr>' for row in rows)+'</tbody></table>'


def main():
    destination=DIRECTORY/'review.html'
    if destination.exists():raise FileExistsError('Preserve prior report')
    before,after,accuracy=[read(name) for name in ('before.json','after-final.json','accuracy.json')]
    if len({d['protocol_sha256'] for d in (before,after,accuracy)})!=1:raise ValueError('Question/metric protocol differs')
    body='<h1>정책 대화와 학습 밖 관측 비교</h1><p>2026-11-05 · 로컬 해석·입력·수치 원장 검토. 실제 LLM의 응답 정확도나 정책 인과효과의 검증 비율이 아닙니다.</p>'
    body+=table([{'단계':label,'기대 동작 충족 흐름':f"{d['passed_flows']}/{d['flows']}",'발화':f"{d['passed_turns']}/{d['turns']}",'결과가 나온 발화':d['has_result']} for label,d in [('보강 전',before),('보강 후',after)]])
    body+='<p>최종110개 발화 중57개는 수치 결과를 제공했고, 나머지는 재확인·범위 안내 등입니다. 재확인 응답을 계산 완료로 세지 않았습니다. 비용은 코호트별 독립 산술로 확인하고 수치 기록·다운로드를 재대조했습니다.</p>'
    body+='<h2>남은 재확인1건</h2><p>P08 마지막 발화는 기존 버스 장치가 있는 상태에서 효과 지연을 바꾸는 요청입니다. 기존 자산과 신규 자산의 적용 범위가 달라 재확인했습니다. 등록 기대값은 계산 결과였지만, 이 확인을 없애 통과시키지 않았습니다. 과거 계수를 소급 변경하지 않으며, 신규 자산에만 다른 반응식을 쓰는 기능은 추가 확장이 필요합니다.</p>'
    body+='<h2>수정한 흐름</h2><ul><li>기간별 예측 정확도 질문을 단일 날짜 전망과 구분하고, 같은 지역·일의7가지 방법과 실제 관측을 연결했습니다.</li><li>지역만 바꾸거나 지역을 뒤늦게 답해도 비교 기간을 보존합니다.</li><li>기준일/대상일이라는 짧은 날짜 답변을 이어받습니다. 보정 기간·보유 기간 밖 요청은 자르거나 과거 날짜로 대신 답하지 않습니다.</li><li>“6개월 동안 천천히 효과”를 평가 연수나 지수 반응 시간상수로 임의 해석하지 않습니다. 정책별 지연이라는 명시적 설명을 받으면 원래2년 평가 기간을 유지해 계산합니다.</li></ul>'
    body+='<h2>학습 밖 예측 오차</h2><p>서울25구, 유효 예측·관측16,274개 지역·일, 669개 날짜. 로컬 학습·선택은2024년6월까지, 구간 보정은2024년7~12월이며 출력부 학습은2018~2023년입니다. 이미 관찰한 평가 기간의 후향 재검토로, 사전학습 자료 중복과 실시간 공개 시각은 확인하지 못했습니다. 2026년5~10월 기존 중심은 전일 농도 대용값입니다.</p>'
    rows=[]
    for x in accuracy['scores']:
        if x['subset']!='all':continue
        tail=next(t for t in accuracy['scores'] if (t['period'],t['model'],t['subset'])==(x['period'],x['model'],'35'))
        rows.append({'기간':x['period'],'방법':x['label'],'평균절대오차':f"{x['mae']:.3f}",'전체 포함률':f"{x['coverage']:.1%}",'35초과 범위 포함':f"{tail['hits']}/{tail['n']}",'구간점수':f"{x['interval_score']:.3f}"})
    body+=table(rows)
    body+='<p class="critical">2026년5~10월35µg/m³ 초과25개 지역·일은 모두5월2일 한 사건이며, 이번7가지 방법 모두 범위 포함0/25였습니다. 전체 포함률94~95%만으로 고농도 예측을 잘한다고 결론 낼 수 없습니다. 평균오차가 낮은 가스 추가 비선형 회귀도 이 급상승을 놓쳤습니다. 기본 모델은 교체하지 않았습니다.</p>'
    body+='<h2>전체 질문 흐름30개·발화110개</h2>'
    for flow in after['cases']:
        body+='<details><summary>'+esc(flow['id']+' · '+flow['category']+' · '+('등록 기대 충족' if flow['passed'] else '재확인/검토 필요'))+'</summary>'
        for index,turn in enumerate(flow['turns'],1):
            body+='<h3>'+str(index)+'. '+esc(turn['text'])+'</h3><p>'+esc(turn.get('answer',''))+'</p><small>경로 '+esc(turn.get('route'))+' / 결과 '+esc(turn.get('kind'))+'</small>'
            if turn['errors']:body+='<p class="critical">'+esc(' / '.join(turn['errors']))+'</p>'
        body+='</details>'
    body+='<h2>원장과 한계</h2><p>관측 농도 예측의 오차와 정책 감축량·농도 반응·건강편익의 정확도는 다릅니다. 실제 정책 인과효과는 이번 점수로 인증하지 않습니다. 전체 테스트·실제 LLM API 호출·재학습·기본 모델 교체는 수행하지 않았습니다.</p><ul>'
    for name in ('protocol.json','before.json','after-first.json','after-final.json','accuracy.json','accuracy.csv','regional_accuracy.csv','over35_dates.csv'):
        body+='<li><a href="'+esc(name)+'">'+esc(name)+'</a></li>'
    body+='</ul>'
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>정책 질문·학습 밖 관측 검토</title><style>body{max-width:1280px;margin:36px auto;padding:0 24px;font:15px/1.7 system-ui;color:#163d40;background:#f8fbfa}table{border-collapse:collapse;width:100%;margin:20px 0;background:white}td,th{border:1px solid #d4e1de;padding:8px;text-align:left}th{background:#e6f0ec}details{margin:12px 0;border:1px solid #cfdfda;padding:16px;border-radius:8px;background:white}summary{cursor:pointer;font-weight:650}.critical{padding:12px;background:#fff0d8;color:#764800}small{color:#4c6965}</style>'+body+'</html>'
    destination.write_text(html,encoding='utf-8')
    files={p.name:sha256(p.read_bytes()).hexdigest() for p in DIRECTORY.iterdir() if p.is_file() and p.name!='artifacts.json'}
    (DIRECTORY/'artifacts.json').write_text(json.dumps(dict(version='question_audit_artifacts_v1',files=files,
        report_producer_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),accuracy_producer_sha256=sha256((ROOT/'scripts/research/analyze_question_accuracy.py').read_bytes()).hexdigest()),indent=2)+'\n',encoding='utf-8')
    print(str(destination))


if __name__=='__main__':main()
