"""A compact, escaped decision card shared by the app and saved HTML reports."""
from html import escape

from clicomap.planning.industrial_shutdown import result_cards
from clicomap.scenarios.industrial_shutdown import EVIDENCE, FOLLOW_UP, SOURCE_URL, CONDITION


def cards_html(calculation):
    blocks = []
    for card in result_cards(calculation):
        amount = card['reduction_tonnes']
        reduction = ('미산출' if amount is None else
                     f'{abs(amount):,.3g} t ' + ('감소' if amount > 0 else '증가' if amount < 0 else '(변화 없음)'))
        cost = '미입력 · 미산출' if card['net_cost'] is None else f'{card["net_cost"]:,.3g} 백만원'
        sources = ''.join(f'<li>{escape("기준 계획" if key == "reference" else key + "안")} · '
            f'{spec["shutdown_baseline_year"]}년 {spec["shutdown_baseline_tpy"]:,.6g} t/년 · '
            f'{escape(spec["start_date"])}~{escape(spec["end_date"])} · {escape(spec["shutdown_source"])}</li>'
            for key, spec in card['sources'])
        blocks.append(f'''<section style="border:1px solid #94a3b8;border-radius:12px;padding:18px;margin:12px 0">
<strong>{'예시 계획 · ' if card['example'] else ''}{card['plan']}안 · 전면중단 포함 계획</strong>
<div style="display:flex;gap:36px;flex-wrap:wrap;margin:12px 0">
<div>계획 전체 {escape(card['pollutant'])} 배출 변화<br><b style="font-size:1.4em">{reduction}</b></div>
<div>계획 전체 순비용<br><b style="font-size:1.4em">{cost}</b></div></div>
<p>선택 지역·평가기간의 기준 계획 대비 결과입니다. 다른 등록 대책도 포함하며 비용은 직접 입력한 금액입니다.</p>
<p><strong>전면중단 산정의 근거 수준</strong> · {escape(EVIDENCE)}</p>
<p><strong>다음 확인</strong> · {escape(FOLLOW_UP)}</p>
<details><summary>배출자료·계산식·적용 조건</summary><ul>{sources}</ul>
<p>대상 연간 배출량 × 연간 변화 가정 × 중단일수 ÷ 평가연도 일수(365/366). 기준과 대안의 차이를 비교합니다.</p>
<p>{escape(CONDITION)}</p><p><a href="{SOURCE_URL}">국내 가동중단 연구 §2.2</a>는 대상 배출원 제거 방식의 참고 근거입니다.
농도 감소율을 계수로 전용하지 않으며 PM2.5 농도 개선량은 미산출입니다.</p></details></section>''')
    return ''.join(blocks)
