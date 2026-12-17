"""Conversational edits of a cross-sector allocation and read-only questions."""
from copy import deepcopy
from decimal import Decimal
import re

from clicomap.planning.joint_targets import validate, unpack
from clicomap.reporting.joint_targets import build
from clicomap.reporting.catalog_allocation import kg, selected, example_options
from clicomap.planning.program_references import AMP, DIESEL, LOCAL_FACTORS, SHOP_UNITS, SHREDDING, HOUSING, FERTILIZER
from .novice_language import negative_budget_issue
from .conversation_state import archive_result, retain_turn
from .extraction_grounding import ALIASES, money_amounts
from .region_intake import resolve
from .joint_targets_intake import extract

ALL = re.compile(r'(?:전체|모든|여러|다양한|전\s*분야|다른|다분야|가능한\s*모든)\s*(?:분야의?\s*)?(?:정책|사업(?!비|장)|대안|후보)|정책\s*전체|전\s*정책|(?:후보|분야)를?\s*넓')
AIM = re.compile(r'최적|추천|배분|우선순위|제일|가장|최대|어떤|뭐가|무엇|뭘|골라|효율|효과적|얼마나\s*줄|뭐\s*할|어디에|어떻게\s*쓰|나눠|정책을?\s*제안')
MONEY = re.compile(r'예산|사업비|지원금|[0-9만천억]\s*원|\d\s*억')
SPECIES = {key:re.compile(r'(?<![A-Za-z])(?:'+pattern+r')(?![A-Za-z0-9])',re.I)
           for key,pattern in ALIASES.items()}
PROGRAMS = {
    DIESEL[0]:r'(?:노후\s*경유차\s*)?조기\s*폐차',
    DIESEL[1]:r'(?:경유차\s*)?매연\s*저감\s*장치|DPF',
    SHOP_UNITS[0]:r'(?:음식점\s*)?조리\s*매연(?:\s*집진)?|직화구이(?:\s*음식점)?|음식점',
    SHOP_UNITS[1]:r'세탁소?(?:\s*용제\s*회수)?|회수\s*건조기',
    SHOP_UNITS[2]:r'(?:주유소\s*)?유증기\s*회수|주유소',
    AMP:r'(?:선박\s*)?육상\s*전(?:력|원)(?:공급설비)?|\bAMP',
    SHREDDING:r'(?:영농\s*(?:부산물|잔재물)\s*)?파쇄',
    HOUSING:r'(?:주택\s*)?(?:난방|에너지)\s*효율\s*개선|주택\s*단열|창호\s*개선',
    FERTILIZER:r'(?:마늘\s*)?깊이\s*거름\s*주기|심층\s*시비',
    LOCAL_FACTORS[0]:r'(?:가스\s*열펌프|GHP)(?:\s*저감장치)?',
    LOCAL_FACTORS[1]:r'(?:항만\s*)?야드\s*트랙터(?:\s*전동화)?',
}
NAMES = {
    **PROGRAMS,
    '경유버스 저감장치':r'(?:경유)?버스(?:\s*저감장치)?',
    'LNG 보일러':r'(?:LNG\s*)?보일러', '굴착기 엔진교체':r'굴[착삭]기(?:\s*엔진교체)?',
    '전기 지게차':r'(?:전기\s*)?지게차','산업 여과집진':r'(?:산업\s*)?여과집진(?:기)?',
    '청소차 임차':r'(?:청소차\s*)?임차', '청소차 추가운행':r'(?:청소차\s*)?추가\s*(?:운행|배차)',
    '산업 흡수':r'(?:산업\s*)?흡수시설','산업 여과·흡착':r'여과·흡착','산업 원심력집진':r'원심력집진',
    '산업 전기집진':r'전기집진','산업 촉매반응(RCO·SCR 집계)':r'촉매반응|SCR','산업 세정':r'세정시설',
}
GROUPS = {'산업':r'산업(?:시설|시설물|\s*방지시설)?|공장|집진기',
          '청소차':r'도로\s*(?:먼지|청소)|청소차'}
COUNT = r'(\d+|한|두|세|네|다섯)'
QUANTITY = r'(?:개소|대|일|곳|건|구간|척|선석|가구)'


def _count(value):
    return int(value) if value.isdigit() else ('','한','두','세','네','다섯').index(value)


def _names(text, local):
    names = {**NAMES, **{k:re.escape(k) for k in local}}
    found = {k for k,v in names.items() if re.search(v,text,re.I)}
    for group,pattern in GROUPS.items():
        if re.search(pattern,text) and not any(k.startswith(group) for k in found):
            found.update(k for k in NAMES if k.startswith(group))
    return sorted(found)


def _intent(text, previous):
    if negative_budget_issue(text) or re.search(r'[-−]\s*\d+\s*(?:억|만|원)',text):
        return False
    if previous.get('route') and not re.match(r'^새\s*(질문|대화)',text):
        if previous.get('route')=='portfolio' and ALL.search(text):
            return bool(re.search(r'재계산|다시|최적|포함|확대|배분|넓혀|조합',text))
        if not (ALL.search(text) and MONEY.search(text) and AIM.search(text)):
            return False
    if re.search(r'첫해|둘째|연차별|월별|기간별|계절별|매년|분기별|공사비|수명|운영비|실제\s*결산|'
                 r'회의|순서|산정식|측정소|지역별|기기\s*보조|병원|요양시설|폐용제|비중|계정별|전체\s*사업비|총\s*사업비',text):
        return False
    if re.search(r'단위\s*비용|소규모\s*상가|사업장\s*수|단가|관측|내일|예측|건강|농도|노출|원/kg|지원\s*신청|'
                 r'국비|구비|시비|도비|군비|지방비|재원|이월|전용|목적\s*보조|편성|배정된|전액|두\s*후보',text,re.I):
        return False
    if ALL.search(text) and (AIM.search(text) or MONEY.search(text) or re.search(r'검토|같이\s*비교',text)):
        return True
    if (MONEY.search(text) and re.search(r'추천|최적|배분|제안',text)
            and re.search(r'제외|빼고|말고',text) and _names(text,())):
        return True
    programs = set(_names(text,())) & PROGRAMS.keys()
    if programs and MONEY.search(text) and re.search(r'최적|배분|조합|추천|단독\s*비교',text) and not re.search(
            r'용제량|판매량|회수율|함유량|노즐|사용량|배출분율|원육|항차|연료량|부하율|절감액|조리량|분담|전환비',text):
        return True
    if (MONEY.search(text) and not _names(text,()) and re.search(r'정책|사업',text)
            and re.search(r'추천|최적|배분',text)
            and re.search(r'암모니아|NH[3₃]|휘발성\s*유기화합물|VOCs?',text,re.I)
            and not re.search(r'농장|축산|분뇨|비료|도료|용제|인쇄|공정|도장|연간|매년',text)):
        return True
    # Keep the detailed fleet intake for activity, relative dates and existing
    # support mandates. Its first option can extend the confirmed scope.
    if re.search(r'공공\s*지원금|장기|내년|향후|지난|올해|연간|지원\s*조합|음수|마이너스|-\s*\d',text):
        return False
    if not (MONEY.search(text) and (AIM.search(text) or re.search(r'(정책|사업)\s*조합.*비교',text))):
        return False
    from .policy_explanations import classify
    if classify(text):
        return False
    if re.search(r'대당|설치비|차량\s*(?:운행|통행)|가동조정|사망|지원\s*가구|몇\s*대|민간|kg\s*이상|월부터|시작일',text,re.I):
        return False
    named = _names(text,())
    if named or re.search(r'항만|공사장|축산|도료|세탁|트럭|운행제한|암모니아|조기폐차|전기차|소각|선박|육상전력|차량|난방|공정|저감장치|가정용',text):
        return (sum(bool(re.search(v,text,re.I)) for v in (*NAMES.values(),*GROUPS.values()))>=3
                and all(x not in text for x in ('공사장','항만','선박','가동','운영비','차량')))
    if (SPECIES['NOx'].search(text) or SPECIES['PM2.5'].search(text)) and not re.search(
            r'배분|최적|분야|나눠|골라|어디에|후보|우선순위|(?:사업|정책)(?:을|을\s*좀)?\s*추천|투자',text):
        return False
    return bool(re.search(r'정책|사업|미세먼지|대기질|조합|배분|최적화|저감|줄이|줄여|줄일|뭐\s*할|어디에|어떻게\s*쓰|뭘\s*할',text))


def _evidence_question(text, result):
    """Answer questions about the whole inventory, including non-mass endpoints."""
    from clicomap.data_access.allocation_catalog import paths

    if not re.search(r'왜|필요|가능|어때|어떤|포함|빠졌|어디|얼마|도\s*(?:봐|넣)|비교|은\?|는\?',text):
        return None
    reviews = {r['정책 경로']:r for r in result['document']['work']['review']}
    selected_paths = []
    for p in paths():
        aliases = [p['name'],*p['aliases']]
        if p['id']=='shore_power':
            aliases.append('육상전력')
        if any(len(a)>1 and a.lower() in text.lower() for a in aliases) or (
                '항만' in text and '항만' in p['sector'] and '육상전' not in text):
            selected_paths.append(reviews[p['name']])
    if not selected_paths:
        return None
    lines = [f"- {r['정책 경로']} · {r['산정 후보 또는 보류 사유']}\n  - 현장 자료 · {r['현장 확인 항목']}"
             for r in selected_paths]
    return '\n'.join(lines)+'\n\n직접 감축 사업은 단위 비용, 가능 수량, 물질별 순감축량을 알려주시면 기존 조합에 추가할 수 있어요.'


def _recall(state, text, names):
    result = state.get('result')
    if not result or re.search(r'\d+\s*(?:년|원|억|만|대|일|곳|kg|%|개|톤)|바꿔|재계산|추가해|최대화|최소화|전체\s*정책',text,re.I):
        return None
    w = result['document']['work']
    plan,single = w['plans']
    if (not names or names==[AMP] and '왜' in text) and (detail:=_evidence_question(text,result)):
        return detail
    if names and re.search(r'공개자료|출처|근거|가정|어떻게\s*계산|물량은',text):
        details = [f"- {k} · {r['cost']:,}원/{r['unit']} · 상한 {r['capacity']}{r['unit']}\n"
                   f"  - 근거 · {r['source']}\n  - 가정 · {r['assumption']}"
                   for k,r in w['rows'].items() if k in names]
        if details:
            return '\n'.join(details)
    if re.search(r'(?:다른|나머지|가능한|어떤|비교할|더\s*많은)\s*(?:후보|사업|정책|대안)|후보\s*목록',text):
        s = plan['primary']
        available = [f"- {k} · {r['cost']:,}원/{r['unit']} · {s} {kg(r['effects'][s])}kg/{r['unit']}"
                     for k,r in w['rows'].items() if k in plan['eligible']]
        return '현재 조건에서 비교 가능한 단위당 비용과 보수적인 순감축량입니다.\n\n'+(
            '\n'.join(available) or '현재 목표에 필요한 계수를 모두 확인한 사업이 없습니다.')
    if re.search(r'kg당|비용\s*효과|단위\s*감축|가성비',text,re.I):
        s=plan['primary']
        rates = sorted((w['rows'][k]['cost']/w['rows'][k]['effects'][s],k)
                       for k in plan['eligible'] if w['rows'][k]['effects'][s]>0)
        return f'{s} 1kg당 단위 비용입니다. 물량 상한과 잔액 때문에 실제 배분 순서는 달라질 수 있습니다.\n\n'+(
            '\n'.join(f'- {k} · {v:,.0f}원/kg' for v,k in rates) or '양의 감축 근거가 없습니다.')
    if re.search(r'왜|이유|빠졌|선택\s*근거|탈락|선정\s*근거|단가|얼마씩|어디에\s*얼마|얼마씩|배분\s*내역',text):
        rows = result['tables']['후보별 선택 근거']
        rows = [r for r in rows if r['사업'] in names] if names else rows
        return '\n'.join(f"- {r['사업']} · {r['검토 결과']} · {r['단가(원)']:,}원/{r['단위']}" for r in rows)
    if re.search(r'단일|하나만|한\s*가지|한\s*개\s*사업',text) and re.search(r'비교|차이|어때|얼마|하면|한다면',text):
        return '\n'.join(f"- {p['label']} · {selected(p,w['rows']) or '집행 없음'} · {p['cost']:,}원 · "
                         f"{p['primary']} {kg(p['totals'][p['primary']])}kg" if p['feasible']
                         else '- '+p['label']+' · 충족안 없음' for p in (plan,single))
    if re.search(r'잔액|남은\s*돈|얼마\s*남|얼마나\s*남',text) and plan['feasible']:
        return f"총 {state['fields']['budget']:,}원에서 {plan['cost']:,}원을 배정해 {plan['remaining']:,}원이 남습니다."
    if (re.search(r'다른\s*물질|공동\s*배출|함께\s*줄|얼마나\s*줄|감축량은|배출량은',text) or
            any(p.search(text) for p in SPECIES.values()) and re.search(r'은\?|는\?',text)) and plan['feasible']:
        species = [s for s,p in SPECIES.items() if p.search(text)] or list(SPECIES)
        return '현재 선택한 물량의 직접 순감축 추정입니다.\n\n'+'\n'.join(
            f"- {r['물질']} · "+(r['계수 확인 필요']+' 계수 필요' if r['순감축 하단(kg)'] is None else
                                    f"{kg(r['순감축 하단(kg)'])}~{kg(r['순감축 상단(kg)'])}kg")
            for r in result['tables']['공동 배출'] if r['물질'] in species)
    if re.search(r'계산식|어떻게\s*계산|가정|출처',text):
        rule = ('목표를 지키면서 지출을 최소화했습니다.' if state['fields'].get('least_cost')
                else '같은 감축량에서는 지출이 적은 조합을 고릅니다.')
        return '단위당 감축 하단에 정수 물량을 곱해 합산했습니다. '+rule+'\n\n'+'\n'.join(
            f"- {k} · {r['source']} · {r['assumption']}" for k,r in w['rows'].items() if plan.get('quantities',{}).get(k))
    return None


def _limits(text, fields, local, opening):
    names = _names(text,local)
    if re.search(r'상한\s*해제|물량\s*제한\s*해제',text):
        for name in names:
            fields.get('caps',{}).pop(name,None)
            fields.pop('floor:'+name,None)
    if ALL.search(text):
        fields.pop('only',None)
    if re.search(r'제외\s*해제|다시\s*포함',text):
        fields['exclude'] = sorted(set(fields.get('exclude',[]))-set(names))
    elif re.search(r'제외|빼고|빼줘|말고|빼\s',text) and not re.search(r'(?:PM\s*[\d.]+|NOx|SOx|미세먼지)\s*말고',text,re.I):
        if not names:
            raise ValueError('제외할 사업 이름을 알려주세요.')
        fields['exclude'] = sorted(set(fields.get('exclude',[])) | set(names))
        for name in names:
            fields.pop('floor:'+name,None)
    elif names and (opening and not ALL.search(text) and not re.search(r'(?:최대|최소|상한)\s*\d+\s*'+QUANTITY,text)
                    or re.search(r'만\s*(?:으로|최적|비교|검토|선택|고려|보자|해줘)',text)):
        fields['only'] = names
    elif names and re.search(r'추가해',text):
        fields['exclude'] = sorted(set(fields.get('exclude',[]))-set(names))
        if fields.get('only'):
            fields['only'] = sorted(set(fields['only'])|set(names))
    for match in re.finditer(r'(최소|최대)?\s*'+COUNT+r'\s*(?:개|가지|종류|종)\s*(?:의\s*)?(?:정책|사업|이상|이하|만|조합)',text):
        key = 'min_count' if match[1]=='최소' or '이상' in match[0] else 'max_count'
        fields[key] = _count(match[2])
        if not match[1] and not re.search('이상|이하',match[0]):
            fields['min_count'] = fields[key]
    for match in re.finditer(r'(?:정책|사업)(?:은|을|을\s*합쳐)?\s*(최소|최대)\s*'+COUNT+r'\s*(?:개|가지|종)',text):
        fields['min_count' if match[1]=='최소' else 'max_count'] = _count(match[2])
    if re.search(r'단일\s*(?:정책|사업)만|한\s*(?:사업|정책)만',text):
        fields['max_count']=1
        fields.pop('min_count',None)
    if re.search(r'개수\s*제한\s*해제|개수\s*제한\s*없이|조합도\s*허용',text):
        fields.pop('min_count',None)
        fields.pop('max_count',None)
    if fields.get('min_count',0)>fields.get('max_count',96):
        raise ValueError('최소 실행안 수가 최대 실행안 수보다 큽니다.')
    units = {**NAMES,**{k:re.escape(k) for k in local},'industry_cap':r'산업\s*(?:방지)?시설','site_cap':r'사업장'}
    for k,pattern in units.items():
        match = re.search(r'(?:'+pattern+r')(?:은|는|를|을|은요|만)?\s*(최소|최대|상한|필수)?\s*'+COUNT+r'\s*('+QUANTITY+r')\s*(까지|만|부터|이상|이하)?',text,re.I)
        if not match:
            continue
        qty = _count(match[2])
        floor = match[1] in ('최소','필수') or match[4] in ('부터','이상')
        if k in ('industry_cap','site_cap'):
            if floor:
                raise ValueError('시설 전체 하한은 구체적인 사업 이름과 최소 물량으로 알려주세요.')
            fields[k] = qty
            continue
        unit = (local[k]['unit'] if k in local else '일' if k.startswith('청소차') else
                '곳' if k.startswith('산업') or k in SHOP_UNITS or k==FERTILIZER else '가구' if k==HOUSING else
                '선석' if k==AMP else '건' if k==SHREDDING else '대')
        if match[3].replace('개소','곳')!=unit:
            raise ValueError(f'{k} 물량은 {unit} 단위로 알려주세요.')
        if floor or not match[1] and match[4] not in ('까지','이하'):
            fields['floor:'+k] = qty
        if not floor:
            fields.setdefault('caps',{})[k] = qty
    if re.search(r'필수|반드시\s*포함|꼭\s*포함',text) and len(names)==1:
        fields.setdefault('floor:'+names[0],1)


def _objective(text, fields):
    focus = []
    for s,pattern in SPECIES.items():
        match = pattern.search(text)
        if not match:
            continue
        after = text[match.end():]
        if re.match(r'\s*(?:목표|하한|최소량|조건)(?:을|은)?\s*(?:해제|삭제|제거|없애)',after):
            fields.pop('target:'+s,None)
            continue
        number = re.match(r'\s*(?:을|를|은|는)?\s*(?:감축량|목표|하한)?\s*(?:최소|적어도|최소한)?\s*([\d,.]+)\s*(kg|톤|t)(?![A-Za-z])',after,re.I)
        if number:
            value = float(number[1].replace(',',''))*(1 if number[2].lower()=='kg' else 1000)
            if re.match(r'\s*(?:미만|초과|이하)',after[number.end():]):
                raise ValueError('최소 감축 기준은 물질별로 몇 kg 이상인지 알려주세요.')
            fields['target:'+s] = value
        elif not re.match(r'\s*(?:말고|대신|제외)',after):
            focus.append(s)
    if re.search(r'최소\s*비용|비용\s*최소|최소\s*예산|최저\s*비용|가장\s*적은',text):
        fields['least_cost'] = True
    elif re.search(r'최대화|가장\s*많이|최대\s*감축',text):
        fields.pop('least_cost',None)
    if re.search(r'(\d+(?:\.\d+)?)\s*(?:kg|톤|t\b)',text,re.I) and not unpack(fields)[1]:
        raise ValueError('감축 기준은 물질 다음에 적어 주세요. 예를 들어 “NOx 최소 100kg”처럼 입력할 수 있어요.')
    if len(focus)>1:
        fields.pop('decision',None)
    elif focus:
        fields['decision'] = 'max:'+focus[0]
    elif 'decision' not in fields and (targets:=unpack(fields)[1]):
        fields['decision'] = 'max:'+next(iter(targets))


def _reference_inputs(fields,text):
    """Keep site effects and programme caps separate from totals and budget edits."""
    combined = re.search(r'(?:노후\s*경유차|조기폐차[·와과/ ]+DPF)\s*(?:합계|전체|합쳐서|합쳐|총)\s*(?:최대|상한)?\s*(\d+)\s*대',text,re.I)
    if combined:
        fields['diesel_cap'] = int(combined[1])
        text = text.replace(combined[0],' ')
    area = re.search(r'마늘\s*(?:재배)?\s*(?:면적)?(?:은|는|을|를)?\s*(\d+(?:\.\d+)?)\s*(?:ha|㏊|헥타르)',text,re.I)
    if area:
        if not 0<float(area[1])<=1.6:
            raise ValueError('시범 1곳의 마늘 재배면적은 0 초과 1.6ha 이하로 알려주세요.')
        fields['garlic_ha'] = float(area[1])
        text = text.replace(area[0],' ')
    burn = re.search(r'소각\s*대체(?:율|비율|분)(?:은|는|을|를)?\s*(\d+(?:\.\d+)?)\s*%',text)
    if burn:
        if float(burn[1])>100:
            raise ValueError('소각 대체율은 0~100%로 알려주세요.')
        fields['burn_share'] = float(burn[1])
        text = text.replace(burn[0],' ')
    if re.search(r'대당',text):
        names = set(_names(text,())) & set(LOCAL_FACTORS)
        if not names and len(fields.get('only',[]))==1:
            names = set(fields['only']) & set(LOCAL_FACTORS)
        coef = re.search(r'대당\s*(?:기간\s*)?('+'|'.join(ALIASES.values())+r')\s*(?:감축량)?\s*(\d+(?:\.\d+)?)\s*kg(?![/A-Za-z])',text,re.I)
        s = next((s for s,p in SPECIES.items() if coef and p.fullmatch(coef[1])),None)
        if len(names)!=1 or not s or re.search(r'연간|매년|년당|최소|이상|이하|목표',text):
            raise ValueError('현장 입력은 한 사업씩 “GHP 대당 기간 NOx 15kg”처럼 평가기간 전체의 대당 감축량으로 알려주세요.')
        fields.setdefault('unit_kg',{}).setdefault(names.pop(),{})[s] = float(coef[2])
        fields.setdefault('decision','max:'+s)
        text = text.replace(coef[0],' ')
    return text


def _edit(fields,text,regions,opening):
    if negative_budget_issue(text) or re.search(r'[-−]\s*\d+\s*(?:억|만|원)',text):
        raise ValueError('예산은 음수가 될 수 없습니다. 0원 이상의 금액을 알려주세요.')
    old = deepcopy(fields)
    local = unpack(fields)[0]
    if ':' in text and re.search(r'단위\s*비용|단가',text):
        items = extract(text,local,opening=True,base={},reviews={})
        if not items or any(not key.startswith('candidate:') for key in items):
            raise ValueError('사업 이름 뒤에 단위 비용·최대 물량·물질별 단위 감축량을 알려주세요.')
        fields.update({k:v['value'] for k,v in items.items()})
        return
    if re.search(r'총\s*사업비|전체\s*사업비|시비|구비|국비|재원|전용|지자체\s*부담|민간\s*부담|운영비\s*포함',text):
        raise ValueError('자동 비교의 비용 범위는 공공지원금 또는 지원금과 직접 발주액입니다. 총비용은 운영비와 재원 분담 자료가 필요합니다.')
    if re.search(r'농도|건강|사망|노출|편익|취약계층|편중|최소\s*지출액|최소\s*집행|예산.*전부\s*(?:써|쓰)',text):
        raise ValueError('이 조합은 직접 배출량과 지출 한도를 비교합니다. 농도·건강 효과나 의무 집행액은 별도 조건 검토가 필요해요.')
    if re.search(r'공공\s*지원금|보조금만|지원금만',text):
        fields['scope']='public'
    if re.search(r'직접\s*발주|구매도|구매까지|발주도',text):
        fields['scope']='allocation'
    region, problem = resolve(text,regions)
    if problem:
        raise ValueError(str(problem))
    if region:
        fields.update(region=region,region_name=next(r['name'] for r in regions if r['code']==region))
    if fields.get('only')==[SHREDDING] and re.fullmatch(r'\s*\d+(?:\.\d+)?\s*%\s*',text):
        text = '소각 대체율 '+text
    if (fields.get('only')==[FERTILIZER] or fields.get('decision')=='max:NH3') and re.fullmatch(r'\s*\d+(?:\.\d+)?\s*(?:ha|㏊|헥타르)\s*',text,re.I):
        text = '마늘 면적 '+text
    if len(fields.get('only',[]))==1 and fields['only'][0] in LOCAL_FACTORS and 'decision' in fields:
        focus = fields['decision'].split(':')[1]
        if re.fullmatch(r'\s*\d+(?:\.\d+)?\s*kg\s*',text,re.I) and focus not in fields.get('unit_kg',{}).get(fields['only'][0],{}):
            text = '대당 기간 '+focus+' '+text
    if old.get('region') and fields['region']!=old['region']:
        for key in ('burn_share','garlic_ha','diesel_cap','unit_kg'):
            fields.pop(key,None)
    if re.search(r'\d+\s*년',text):
        fields.pop('unit_kg',None)
    text = _reference_inputs(fields,text)
    if re.search(r'대당|단위\s*비용|단가|원씩|연간\s*예산|매년|첫해|둘째|개월|년\s*[0-9]+\s*월|연차별|월별|하루|이틀|일간|주간',text):
        raise ValueError('여기서는 전체 기간의 한도와 사업별 물량을 비교합니다. 연차별 집행은 “새 질문”으로 기간별 계획을 시작해 주세요.')
    amounts = money_amounts(re.sub(r'억(?=이고|인데|이면|에|이야|이내|짜리|만큼)', '억원', text))
    if '%' in text:
        delta = re.search(r'예산[을만은이\s]*(\d{1,6}(?:\.\d+)?)\s*%\s*(?:만\s*)?(늘|줄|증액|감액|올|낮)',text)
        if not delta or amounts or 'budget' not in fields or text.count('%')!=1:
            raise ValueError('기존 예산에서 바꿀 비율과 방향을 알려주세요. 예를 들어 “예산 10% 증액”으로 조정할 수 있어요.')
        sign = -1 if delta[2] in ('줄','감액','낮') else 1
        fields['budget'] = round(fields['budget']*(1+sign*Decimal(delta[1])/100))
    if len(amounts)>1:
        if (len(amounts)!=2 or not re.search(r'비교|각각|두\s*(?:경우|예산|안)|차이',text)
                or re.search(r'미만|이상|초과|부터|사이|최소|나눠|합계|합쳐|증액|감액|늘려|줄여|연도별|차액',text)
                or not re.search(r'(?:원|억)\s*(?:과|와|하고|,|대|vs|또는|일 때와|일 때랑)',text,re.I)):
            raise ValueError('두 예산을 비교하려면 “예산 1억원과 9,500만원 비교”처럼 적어주세요. 한도를 바꾸려면 최종 금액 하나를 알려주세요.')
        if not 0<=amounts[1]<=1_000_000:
            raise ValueError('비교 예산은 0원부터 1조원 사이에서 입력해 주세요.')
        fields['other_budget'] = round(amounts[1]*1_000_000)
    elif amounts or '%' in text:
        fields.pop('other_budget',None)
    if amounts:
        if not 0<=amounts[0]<=1_000_000:
            raise ValueError('예산 한도는 0원부터 1조원 사이에서 입력해 주세요.')
        amount = round(amounts[0]*1_000_000)
        if re.search(r'(?:원|억)\s*(?:만큼|만|더|을|을\s*더)?\s*(?:늘|올려|추가|증액|감액|줄|깎)',text) and not opening:
            if 'budget' not in fields:
                raise ValueError('변경한 뒤의 예산 한도를 알려주세요.')
            amount = fields['budget'] + (-amount if re.search('감액|줄|깎아',text) else amount)
        fields['budget'] = amount
        fields['budget_relation'] = 'lt' if '미만' in text else 'le'
    years = re.findall(r'(?<![\d.])(\d{1,2})\s*년(?!도)',text)
    if re.search(r'\d+\.\d+\s*년|(?<!\d)\d{3}\s*년|\d+\s*개월',text):
        raise ValueError('공통 평가 기간은 1~50년의 정수 연도로 알려주세요.')
    calendar = re.findall(r'(20\d\d)년',text)
    if len(calendar)>1:
        raise ValueError('시작 연도와 공통 평가 연수를 알려주세요.')
    if calendar:
        fields['start']=calendar[0]+'-01-01'
    if len(years)>1:
        raise ValueError('공통 평가 기간을 연 단위로 하나만 알려주세요.')
    if years:
        fields['years'] = int(years[0])
    if (old.get('unit_kg') and 'unit_kg' not in fields and
            all(old.get(k)==fields.get(k) for k in ('years','region','start'))):
        fields['unit_kg'] = old['unit_kg']
    if local and any(k in fields and fields[k]!=old[k] for k in ('years','region','scope') if k in old):
        raise ValueError('사용자 사업의 기간·지역·비용 범위가 달라집니다. 새 질문에서 변경한 단가와 기간 감축량을 함께 입력해 주세요.')
    _limits(text,fields,local,opening)
    _objective(text,fields)


def _missing(fields):
    for key,prompt,choices in [
        ('region','어느 시도·시군구의 사업인가요?',[]),
        ('years','전체 평가 기간은 몇 년인가요?',['1년','2년','3년']),
        ('budget','전체 기간에 사용할 예산 한도는 얼마인가요?',[]),
        ('decision','어떤 물질을 가장 많이 줄일까요? 물질마다 감축 계수가 달라 따로 계산합니다.',
         ['직접 PM10 최대화','직접 PM2.5 최대화','NOx 최대화'])]:
        if key not in fields:
            if key=='decision':
                examples,goals = example_options(fields)
                if examples:
                    prompt += '\n\n'+examples
                    choices = goals
            return dict(prompt=prompt,choices=choices,reason='입력한 나머지 조건은 그대로 유지합니다.')
    if (fields.get('only')==[SHREDDING] and fields['decision']=='max:TSP' and fields['region']=='41820'
            and 'burn_share' not in fields and fields['scope']=='allocation'):
        return dict(prompt='가평의 파쇄 물량 중 실제 소각을 대체하는 비율이 얼마인가요? “소각 대체율 30%”처럼 알려주세요.',
                    choices=[],reason='군 자료는 총먼지 기준 소각 회피 잠재량만 제공합니다.')
    if (fields['decision']=='max:NH3' and fields['region'] not in ('45130','52130') and not fields.get('garlic_ha')
            and (fields.get('only')==[FERTILIZER] or not fields.get('only') and not unpack(fields)[0])
            and FERTILIZER not in fields.get('exclude',[]) and fields['budget']>=15_000_000):
        return dict(prompt='깊이거름주기를 시행할 마늘 재배면적은 몇 ha인가요? 시범사업 1곳 기준 1.6ha까지 비교합니다.',
                    choices=[],reason='마늘의 암모니아 감축계수를 양파에 적용하지 않습니다.')
    for name in LOCAL_FACTORS:
        if fields.get('only')!=[name] or name==LOCAL_FACTORS[1] and not fields['region'].startswith('26'):
            continue
        for s in [fields['decision'].split(':')[1],*unpack(fields)[1]]:
            if s not in fields.get('unit_kg',{}).get(name,{}):
                return dict(prompt=f"{name}의 대당 {s} 감축량을 평가기간 전체 기준으로 알려주세요. “대당 기간 {s} 15kg”처럼 입력할 수 있어요.",
                            choices=[],reason='공고 단가와 계획 물량을 유지합니다. 예시 숫자는 계산에 쓰지 않습니다.')
    if fields.get('least_cost') and not unpack(fields)[1]:
        return dict(prompt='최소비용으로 달성할 물질과 감축량을 알려주세요.',choices=[],reason='예산 한도 안에서 목표 달성 비용을 비교합니다.')
    return None


def try_respond(previous, text, regions):
    active = bool(previous.get('fields',{}).get('catalog_mode'))
    if active and re.search(r'^새\s*(?:질문|대화)|내일|관측|예측|기상|첨부|보고서|다른\s*질문',text):
        return None
    if not active and not _intent(text, previous):
        return None
    from .conversation import new_state
    snapshot = deepcopy(previous or new_state())
    fields = deepcopy(snapshot['fields']) if active else dict(catalog_mode=True,scope='allocation')
    if active:
        names = _names(text,unpack(fields)[0])
        if body:=_recall(snapshot,text,names):
            return retain_turn(snapshot,text,body)
    elif previous.get('route')=='portfolio' and not re.match(r'^새\s*(질문|대화)',text):
        from .conversation_parse import SPECIES_KEYS
        prior = previous['fields']
        if prior.get('budget_scope') in ('total_project_cost','local_only'):
            return retain_turn(snapshot,text,'총사업비·시비 한도는 직접 발주액과 범위가 다릅니다. 새 질문에서 합산 공공예산을 알려주세요.')
        fields['scope']='public'
        for pollutant,key in SPECIES_KEYS.items():
            if (value:=prior.get(key+'_minimum_tonnes')) is not None:
                fields['target:'+pollutant]=value*1000
        if prior.get('mix_mode')=='single':
            fields['max_count']=1
        if prior.get('objective')=='min_cost':
            fields['least_cost']=True
        for key in ('region','region_name','years','start'):
            if key in prior:
                fields[key] = int(prior[key]) if key=='years' else prior[key]
        if 'budget_million' in prior:
            fields['budget'] = round(prior['budget_million']*1e6)
        if (goal:=prior.get('portfolio_goal') or prior.get('primary_pollutant')) in SPECIES:
            fields['decision'] = 'max:'+goal
            if prior.get('minimum_tonnes') is not None:
                fields['target:'+goal]=prior['minimum_tonnes']*1000
        for key,name in [('bus','경유버스 저감장치'),('boiler','LNG 보일러')]:
            if (value:=prior.get(key+'_capacity')) is not None:
                fields.setdefault('caps',{})[name] = int(value)
            if (value:=prior.get(key+'_quantity')) is not None:
                fields.setdefault('caps',{})[name] = int(value)
                fields['floor:'+name] = int(value)
        for key in ('daily_km','speed_kmh','annual_gas_m3','lead_days','reference_efficiency','vehicle_month'):
            if key in prior:
                fields[key] = prior[key]
        if 'region' in fields and 'region_name' not in fields:
            fields['region_name'] = next((r['name'] for r in regions if r['code']==fields['region']),fields['region'])
    question = ((snapshot['question']+'\n' if active else '')+text)[-4000:]
    try:
        before = deepcopy(fields)
        _edit(fields,text,regions,not active)
        if active and fields==before and snapshot.get('result'):
            return retain_turn(snapshot,text,'기존 계산을 유지했습니다. 예산·평가 기간·감축 물질·사업별 물량 중 바꿀 조건이나 확인할 내용을 알려주세요.')
        validate(fields)
        prompt = _missing(fields)
        result = None if prompt else build(fields,question)
    except ValueError as exc:
        return retain_turn(snapshot,text,str(exc))
    body = prompt['prompt'] if prompt else result['summary']
    if active and result and snapshot.get('result'):
        prior_plan = snapshot['result']['document']['work']['plans'][0]
        plan = result['document']['work']['plans'][0]
        if (prior_plan['feasible'] and plan['feasible'] and prior_plan['primary']==plan['primary']
                and all(before.get(k)==fields.get(k) for k in ('years','start','region','scope'))):
            s = plan['primary']
            diff = plan['totals'][s]-prior_plan['totals'][s]
            body += f"\n\n직전 대비 · 배정 {plan['cost']-prior_plan['cost']:+,}원 · {s} {diff:+,.2f}kg"
    archive_result(snapshot)
    state = new_state()
    state.update(route='joint_targets',fields=fields,question=question,revision=snapshot['revision']+1,
                 history=snapshot['history'],clarification=prompt,result=result,
                 extraction=dict(message=text,interpreter='local',applied_fields=deepcopy(fields)),
                 messages=[*snapshot['messages'][-38:],dict(role='user',content=text),
                           dict(role='assistant',content=body)])
    return state
