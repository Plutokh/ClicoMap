"""Read possible model inputs from a PDF and use only the rows the user confirms."""

from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
import re
from unicodedata import normalize

from .policy_dates import MONTH_RANGE

MAX_BYTES = 15 * 1024 * 1024
MAX_PAGES = 80
MAX_ROWS = 36
MAX_QUESTION = 4000
_REGION = re.compile(r'사업\s*(?:명|지역|대상)|(?:대상|시행|사업)\s*(?:지역|위치|시군구)')
_FIELD = re.compile(r'예산|사업비|설치비|운영비|유지비|보조금|지원금|자부담|시비|국비|'
                    r'사업\s*기간|평가\s*기간|시행\s*기간|시작\s*(?:일|월|연도)|착공|준공|가동일|'
                    r'규모|물량|사업\s*량|대수|대상\s*수|상한|거리|사용량|함유량|효율|가동률|배출\s*분율|포집률|감축|배출\s*계수|'
                    r'PM\s*(?:2\.5|10)|NOx|SOx|VOC|NH3',re.I)
_ACTION = re.compile(r'버스|보일러|노면\s*청소|도로\s*(?:먼지|청소)|사업장\s*가동|방지\s*시설|'
                     r'차량\s*운행\s*제한|육상\s*전력|산화\s*장치|도료|경유차|전기차|집진')
_UNIT = re.compile(r'\d[\d,.\s]*(?:[십백천만억조][영공일이삼사오육칠팔구십백천만억조\d,.\s]*원|원|억|일|개월|년|'
                   r'대|가구|개소|구간|%|(?:[kmgt]g|km|kWh|L|톤)(?![a-z]))',re.I)
_HEADER_ONLY = re.compile(r'^.{2,40}(?:\((?:백만\s*원|천\s*원|만\s*원|원|개월|대|kg)\))?\s*[:：]?$',re.I)
_TABLE_VALUE = re.compile(r'^\s*(\d[\d,]*(?:\.\d+)?)\s*(원|만\s*원|백만\s*원|천\s*원|개월|대|kg)?\s*$',re.I)
_HEADER_UNIT = re.compile(r'\((백만\s*원|천\s*원|만\s*원|원|개월|대|kg)\)\s*[:：]?\s*',re.I)
_COMMON = re.compile(r'^(?:총\s*)?(?:사업\s*(?:지역|기간|비)|대상\s*지역|시행\s*기간|평가\s*기간|예산|공공\s*지원금|시작\s*(?:월|일))')
_BLOCK = '새 질문\n확인한 사업보고서 조건\n'
_LOCATED = re.compile(r'(?P<text>[^\r\n]{3,220}) \(보고서 (?P<page>[1-9]\d{0,5})쪽\)')
_CURRENCY = r'백만\s*원|천\s*원|만\s*원|원'
_INTEGER = r'(?:\d{1,3}(?:,\d{3})+|\d+)'
_NUMBER = rf'{_INTEGER}(?:\.\d+)?'
_PERIOD = re.compile(r'(?P<year>20\d{2})\s*(?:년|\.)\s*(?P<start>0?[1-9]|1[0-2])\s*월\s*[~∼–—]\s*'
                     r'(?P<end>0?[1-9]|1[0-2])\s*월(?!\s*\d+\s*일)')
_DOTTED_PERIOD = re.compile(r'(?P<year>20\d{2})\.\s*(?P<start>0?[1-9]|1[0-2])\.\s*[~∼–—]\s*'
                            r'(?:(?P<end_year>20\d{2})\.\s*)?(?P<end>0?[1-9]|1[0-2])\.(?!\s*\d)')
_SPLIT_LABEL = re.compile(r'^(?P<label>[가-힣 ]+)\s*[:：]')
_KNOWN_LABELS = {'예산액','예산','사업량','사업비','총사업비','사업기간','시행기간','사업지역','사업대상','사업내용'}
_FINANCING = re.compile(rf'^((?:예산액|예산|사업비|총사업비):\s*{_NUMBER})\s*({_CURRENCY})\s*'
                       r'\((?=(?:국|시|군|도|구)(?:비|\s+\d))')
_MONITORING = re.compile(r'(?:사물\s*인터넷|IoT)\s*(?:\(IoT\)\s*)?(?:측정|계측|감시)\s*(?:기기|장치|설비)',re.I)
_DIRECT_CONTROL = re.compile(r'(?:여과\s*집진|전기\s*집진|흡수\s*탑|탈황|탈질|\bRTO\b|\bSCR\b)',re.I)
_HISTORY_HEADER = re.compile(rf'^(?:연도|년도)\s+(사업비|집행액|지원액)\s*\(({_CURRENCY})\)')
_HISTORY_ROW = re.compile(rf'^(20\d{{2}}|계)\s+({_NUMBER})\s*\(?(\d+\s*개소)')
_PAGE_UNIT = re.compile(rf'\(단위\s*:\s*({_CURRENCY})\)')
_FISCAL_HEAD = re.compile(r'예산액\s+전년도(?:\s*예산액)?\s+비교증감')
_FISCAL_ROW = re.compile(rf'^(.+?)\s+({_NUMBER})\s+({_NUMBER})\s+[△▲+-]?\s*{_NUMBER}$')
_SUPPORT_BASIS = re.compile(rf'^({_INTEGER})\s*원\s*[*×]\s*({_INTEGER})\s*(대|가구)\s+({_INTEGER})$')
_ANNUAL_HEADER = re.compile(r'^\s*구\s+분\s+계\s+기투자\s+소계(?P<years>(?:\s+20\d{2}){2,})\s+임기후\s*$')
_ANNUAL_AMOUNT = re.compile(rf'{_NUMBER}|-')
_FINANCE_ROLES = {'계획':'계획액','집행':'집행액'}
_INVESTMENT_TITLE = re.compile(r'^(?:[q□]\s*)?재원\s*투자\s*계획')
_INVESTMENT_YEARS = re.compile(r'^구\s*분\s+(20\d{2})년\s+(20\d{2})년$')
_AMENDMENT_COLUMNS = re.compile(r'^\(기준\s*보조율\)\s+최종\s*예산\(A\)\s+계\s+'
                                r'기정액\(C\)\s+금회\s*요구액\(D\)\s+(20\d{2})년\(E\)$')
_AMENDMENT_TOTAL = re.compile(r'^계'+(rf'\s+({_NUMBER})'*5)+r'$')
_REPORTED_COST = re.compile(rf'^(?:(?:총)?사업비|예산액):\s*{_NUMBER}\s*(?:{_CURRENCY})$')
_REPORTED_PAYMENT = re.compile(rf'보조금\s*지급\s*\(\s*{_INTEGER}\s*개소\s*,\s*{_NUMBER}\s*(?:{_CURRENCY})\s*\)')
_COST_READOUT = re.compile(r'사업\s*비\s*(?:와|랑|및|,).*?지급\s*액|지급\s*액\s*(?:과|이랑|및|,).*?사업\s*비')
_CHANGE_INPUT = re.compile(r'가정|추정|예측|재\s*계산|변경|바[꿔꾸]|적용|설계|배분|편성해')
_EFFECT_REQUEST = re.compile(r'감축|줄였|줄이|저감\s*(?:량|효과)')
_WON_PER_UNIT = {'원':1,'천원':1_000,'만원':10_000,'백만원':1_000_000}
BUDGET_LABEL = re.compile(r'^(?:총\s*)?(?:사업\s*비|예산|공공\s*지원금\s*(?:예산|한도))|·\s*세부사업\s*예산')
SUPPORT_UNIT_LABEL = re.compile(r'(?:^|·\s*)(?:대당\s*지원금|지원\s*단가)')
_COUNT_AMOUNTS = (
    ('budget_million','사업 예산',BUDGET_LABEL,1),
    ('unit_support_krw','대당 지원금',SUPPORT_UNIT_LABEL,1_000_000),
)


class ReportInputError(ValueError):
    pass


@dataclass(frozen=True)
class ReportRow:
    page: int
    text: str


def page_range(value):
    if not value.strip():
        return None
    match=re.fullmatch(r'([1-9]\d{0,5})(?:\s*[-~]\s*([1-9]\d{0,5}))?',value.strip())
    if not match:
        raise ReportInputError('PDF 쪽 번호를 57 또는 55-58과 같이 적어 주세요.')
    first,last=int(match[1]),int(match[2] or match[1])
    if not 1<=last-first+1<=MAX_PAGES:
        raise ReportInputError('시작 쪽부터 끝 쪽까지 80쪽 이내의 범위를 적어 주세요.')
    return first,last


def _clean_lines(text):
    for raw in text.splitlines():
        line=' '.join(normalize('NFKC',raw).replace('|',' ').split())
        line=re.sub(r'^(?:[m○●□◦•]\s+|[○●□◦•])','',line)
        if match:=_SPLIT_LABEL.match(line):
            label=match['label'].replace(' ','')
            if label in _KNOWN_LABELS:
                line=label+': '+line[match.end():].lstrip()
        if line:
            yield line


def _layout_rows(lines):
    """Read amounts only where the relevant table identifies the unit and column."""
    history=None
    page_unit=next((re.sub(r'\s+','',m[1]) for line in lines if (m:=_PAGE_UNIT.search(line))),None)
    fiscal=page_unit and any(_FISCAL_HEAD.search(line) for line in lines)
    fiscal_unit=None
    for line in lines:
        if match:=_HISTORY_HEADER.match(line):
            history=match[1],re.sub(r'\s+','',match[2])
            continue
        if history and (match:=_HISTORY_ROW.match(line)):
            year=f'{match[1]}년 추진현황' if match[1]!='계' else '추진현황 합계'
            yield f'{year} · {history[0]} {match[2]}{history[1]} · {match[3]}'
            continue
        if re.match(r'^(?:사업개요|향후|문제점|(?:그간\s*)?추진\s*계획|추진실적|연도|년도)',line):
            history=None
        if not fiscal:
            continue
        if (match:=_FISCAL_ROW.match(line)) and re.search(r'지원\s*사업$',match[1]):
            yield f'{match[1]} · 세부사업 예산 {match[2]}{page_unit}'
        elif (match:=_SUPPORT_BASIS.fullmatch(line)) and fiscal_unit:
            price,units,total=(int(match[i].replace(',','')) for i in (1,2,4))
            if price>0 and units>0 and price*units==total*_WON_PER_UNIT[page_unit]:
                yield f'{fiscal_unit} · 대당 지원금 {price:,}원'
                yield f'{fiscal_unit} · 예산상 사업량 {units:,}{match[3]}'
        fiscal_unit=line if re.fullmatch(r'.*(?:보일러|차량|장치)\s*지원\s*사업',line) else None


def _annual_finance_rows(text):
    """Read total plan and execution columns when the annual table identifies every column."""
    lines = normalize('NFKC',text).splitlines()
    for index,line in enumerate(lines):
        if not re.fullmatch(r'\s*(?:□\s*)?연도별\s*집행액\s*',line):
            continue
        for header_index in range(index + 1,min(index + 7,len(lines))):
            if header := _ANNUAL_HEADER.fullmatch(lines[header_index]):
                break
        else:
            continue
        unit = next((match[1].replace(' ','') for line in lines[index + 1:header_index]
                     if (match := _PAGE_UNIT.search(line))),None)
        if not unit:
            continue
        years = list(re.finditer(r'20\d{2}',header['years']))
        if len({year[0] for year in years}) != len(years):
            continue
        start = header_index + 1
        half_years = {}
        if start < len(lines) and re.fullmatch(r'(?:\s*(?:상반기|하반기))+\s*',lines[start]):
            for half in re.finditer(r'상반기|하반기',lines[start]):
                offset = half.start() - header.start('years')
                nearest = min(years,key=lambda year:abs(offset - year.start()))
                if abs(nearest.start() - offset) > 3 or nearest[0] in half_years:
                    break
                half_years[nearest[0]] = ' '+half[0]
            else:
                start += 1
            if start == header_index + 1:
                continue
        seen = set()
        for data in lines[start:start + 5]:
            cells = data.split()
            if cells in ([],['계']):
                continue
            if cells[0] == '계':
                cells = cells[1:]
            if not cells or cells[0] not in _FINANCE_ROLES or cells[0] in seen:
                break
            role = cells[0]
            amounts = cells[1:]
            if len(amounts) != len(years) + 4 or not all(_ANNUAL_AMOUNT.fullmatch(value) for value in amounts):
                break
            seen.add(role)
            for year,value in zip(years,amounts[3:-1]):
                if value != '-':
                    period = year[0]+'년'+half_years.get(year[0],'')
                    yield f'{period} 연도별 집행액 표 · {_FINANCE_ROLES[role]} {value}{unit}'


def _amendment_rows(lines):
    """Read totals if the prior, revised and incremental budget columns agree."""
    for index,line in enumerate(lines):
        if not _INVESTMENT_TITLE.match(line) or not (unit:=_PAGE_UNIT.search(line)):
            continue
        span = lines[index+1:index+5]
        if len(span)!=4 or span[2]!='(B=C+D)':
            continue
        years = _INVESTMENT_YEARS.fullmatch(span[0])
        future = _AMENDMENT_COLUMNS.fullmatch(span[1])
        values = _AMENDMENT_TOTAL.fullmatch(span[3])
        if not (years and future and values and years[1]<years[2]<future[1]):
            continue
        _,revised,baseline,amendment,_ = (Decimal(value.replace(',','')) for value in values.groups())
        if revised!=baseline+amendment:
            continue
        roles = ((years[1],'최종예산'),(years[2],'추경 반영 합계'),(years[2],'기정액'),
                 (years[2],'금회 추경 요구액'),(future[1],'계획액'))
        currency = unit[1].replace(' ','')
        for (year,role),value in zip(roles,values.groups()):
            yield f'{year}년 재원투자계획 · {role} {value}{currency}'


def _rows(text):
    lines=list(_clean_lines(text))
    yield from _annual_finance_rows(text)
    yield from _amendment_rows(lines)
    yield from _layout_rows(lines)
    for index,line in enumerate(lines):
        if not 3<=len(line)<=220:
            continue
        if financing:=_FINANCING.match(line):
            currency=re.sub(r'\s+','',financing[2])
            yield financing[1]+currency
            yield '재원 내역 · '+line[financing.end()-1:]+f' · 표기 금액 단위 {currency}'
            continue
        if line.startswith('사업내용:'):
            yield line
            continue
        if re.fullmatch(r'지원\s*내용\s*[:：]?',line):
            details = []
            for item in lines[index+1:]:
                if not item.startswith('- '):
                    break
                if _ACTION.search(item) or _MONITORING.search(item):
                    details.append(item[2:])
            if details:
                description = '사업내용: '+' · '.join(details)
                if len(description) <= 220:
                    yield description
            continue
        if _FISCAL_ROW.fullmatch(line) or _AMENDMENT_COLUMNS.fullmatch(line):
            continue
        if _COMMON.match(line) and (period:=_PERIOD.search(line) or _DOTTED_PERIOD.search(line)):
            start=(int(period['year']),int(period['start']))
            end=(int(period.groupdict().get('end_year') or period['year']),int(period['end']))
            if end>=start:
                span=f'{start[0]}년 {start[1]}월 ~ {end[0]}년 {end[1]}월'
                line=line[:period.start()]+span+line[period.end():]
        unit=_HEADER_UNIT.search(line)
        if unit and _FIELD.search(line[:unit.start()]) and (value:=_TABLE_VALUE.fullmatch(line[unit.end():])):
            yield line[:unit.start()].strip()+' '+value[1]+re.sub(r'\s+','',value[2] or unit[1])
        elif _REGION.search(line) or (_FIELD.search(line) and MONTH_RANGE.search(line)) or (
                (_FIELD.search(line) or _ACTION.search(line)) and _UNIT.search(line)):
            yield line
        elif _FIELD.search(line) and _HEADER_ONLY.fullmatch(line) and index+1 < len(lines):
            if value:=_TABLE_VALUE.fullmatch(lines[index+1]):
                unit=unit if unit and unit.end()==len(line) else None
                if value[2] or unit:
                    title=line[:unit.start()].strip() if unit else line.rstrip(' :：')
                    yield title+' '+value[1]+re.sub(r'\s+','',value[2] or unit[1])


def read_report(data, *, pages=None):
    """Return candidate input lines with their physical PDF page numbers."""
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    if not data or not data.lstrip().startswith(b'%PDF-'):
        raise ReportInputError('PDF 사업보고서 파일을 선택해 주세요.')
    if len(data)>MAX_BYTES:
        raise ReportInputError('15MB 이내의 PDF 또는 사업 조건이 있는 페이지만 올려 주세요.')
    rows=[]
    contains_text=False
    try:
        with PdfReader(BytesIO(data)) as report:
            if report.is_encrypted:
                raise ReportInputError('암호가 해제된 PDF를 올려 주세요.')
            page_count=len(report.pages)
            first,last=pages or (1,page_count)
            if page_count and (first<1 or last>page_count or first>last):
                raise ReportInputError(f'이 PDF의 쪽 번호는 1~{page_count}입니다. 읽을 범위를 다시 지정해 주세요.')
            if last-first+1>MAX_PAGES:
                raise ReportInputError('사업 조건이 있는 쪽을 80쪽 이내로 지정해 주세요.')
            for page in range(first,last+1):
                text=report.pages[page-1].extract_text(extraction_mode='layout') or ''
                contains_text=contains_text or bool(text.strip())
                for line in dict.fromkeys(_rows(text)):
                    rows.append(ReportRow(page,line))
                    if len(rows)>=MAX_ROWS:
                        return tuple(rows)
    except (PyPdfError,OSError,UnicodeError,RecursionError,IndexError,TypeError,KeyError) as error:
        raise ReportInputError('PDF를 읽을 수 없습니다. 열리는 PDF 파일인지 확인해 주세요.') from error
    if not contains_text:
        raise ReportInputError('PDF에서 읽을 수 있는 텍스트를 찾지 못했습니다. 문자 인식이 적용된 PDF를 올려 주세요.')
    if not rows:
        raise ReportInputError('계산에 쓸 지역·예산·기간·물량 등의 문장을 찾지 못했습니다. 해당 조건이 있는 페이지를 확인해 주세요.')
    return tuple(rows)


def calculation_question(question, rows):
    if not rows:
        raise ReportInputError('이 계산에 쓸 보고서 조건을 하나 이상 선택해 주세요.')
    ordered=sorted(rows,key=lambda row:not _COMMON.search(row.text))
    lines='\n'.join(f'{row.text} (보고서 {row.page}쪽)' for row in ordered)
    wording=_BLOCK+lines+'\n\n'+question.strip()
    if not question.strip() or len(wording)>MAX_QUESTION:
        raise ReportInputError('평가할 질문을 적고, 질문과 선택한 조건을 합쳐 4,000자 이내로 줄여 주세요.')
    return wording


def selected_rows(question):
    """Recover page citations from the initial selection block of a stored request."""
    if not isinstance(question,str) or not question.startswith(_BLOCK):
        return ()
    block,separator,_=question[len(_BLOCK):].partition('\n\n')
    if not separator:
        return ()
    selected=[]
    for line in block.splitlines():
        match=_LOCATED.fullmatch(line)
        if not match:
            return ()
        selected.append(ReportRow(int(match['page']),match['text']))
    return tuple(selected)


def other_support_program(row, label):
    """Return a known different programme title, leaving unnamed rows usable."""
    title,separator,_=row.text.partition(' · ')
    if (separator and label.search(row.text) and re.search(r'지원|보조',title) and '보일러' not in title):
        return title
    return None


def support_scope_issue(question):
    """Keep a different programme's money out of a boiler support-count draft."""
    from .novice_language import InputIssue

    rows=selected_rows(question)
    mismatched={}
    rejected=set()
    for key,label,pattern,_ in _COUNT_AMOUNTS:
        for row in rows:
            if program:=other_support_program(row,pattern):
                mismatched.setdefault(key,(label,f'{row.page}쪽 {program}의 {label}'))
                rejected.add(row)
    if mismatched:
        items=' · '.join(item for _,item in mismatched.values())
        labels='·'.join(label for label,_ in mismatched.values())
        issue=InputIssue(f'선택한 보고서 항목({items})은 다른 사업에 속합니다. '
                         f'보일러 지원사업의 {labels}을 선택하거나 쓸 금액을 알려주세요.',*mismatched)
        retained=[row for row in rows if row not in rejected]
        wording=question.partition('\n\n')[2]
        issue.report_question=calculation_question(wording,retained) if retained else wording
        return issue
    return None


def support_amount_candidates(question, fields):
    """Tie each support amount to one selected row before asking the provider."""
    from math import isclose
    from .extraction_grounding import money_amounts

    rows=selected_rows(question)
    if not rows:
        return ()
    candidates=[]
    for key, label, pattern, scale in _COUNT_AMOUNTS:
        matches=[row for row in rows if pattern.search(row.text)]
        if len(matches)!=1 or key not in fields:
            return ()
        row,=matches
        amounts=money_amounts(row.text)
        if len(amounts)!=1 or not isclose(amounts[0]*scale,fields[key],abs_tol=1e-6,rel_tol=0):
            return ()
        candidates.append(dict(key=key,value=fields[key],label=label,quote=f'{row.text} (보고서 {row.page}쪽)'))
    return candidates


def report_readout(question):
    """Answer a source lookup or explain which evidence a monitoring project lacks."""
    rows=selected_rows(question)
    if not rows:
        return None
    user_question=question.partition('\n\n')[2]
    costs=[row for row in rows if _REPORTED_COST.fullmatch(row.text) or _REPORTED_PAYMENT.search(row.text)]
    cost_lines='\n'.join(f'- {row.text} (보고서 {row.page}쪽)' for row in costs)
    asks_effect = bool(_EFFECT_REQUEST.search(user_question))
    if (cost_lines and _COST_READOUT.search(user_question) and not asks_effect
            and not _CHANGE_INPUT.search(user_question)):
        if not any(_REPORTED_PAYMENT.search(row.text) for row in costs):
            cost_lines+='\n- 지급 실적을 확인하려면 보조금 지급액이 적힌 행도 선택해 주세요.'
        elif not any(_REPORTED_COST.fullmatch(row.text) for row in costs):
            cost_lines+='\n- 사업비를 확인하려면 사업 개요의 금액 행도 선택해 주세요.'
        return f'선택한 보고서에서 확인한 금액입니다.\n\n{cost_lines}'
    project=[row for row in rows if row.text.startswith('사업내용:')]
    refers_to_report=(len(project)==1 and not _ACTION.search(user_question) and
                      re.search(r'(?:이|해당)\s*사업|사업\s*보고서에\s*(?:있는|적힌|나온)\s*(?:사업|정책)',user_question))
    if (not (_MONITORING.search(user_question) or refers_to_report) or not asks_effect
            or _DIRECT_CONTROL.search(user_question)):
        return None
    if any(_DIRECT_CONTROL.search(row.text) for row in project):
        return None
    if report:=next((row for row in project if _MONITORING.search(row.text)),None):
        notice = (f'보고서 {report.page}쪽에서 확인한 사업은 IoT 측정기기 부착입니다. '
                  '직접 배출 감축량을 평가하려면 같은 사업장의 개선 조치와 설치 전후 배출량 또는 농도·배출가스 유량·가동시간이 필요합니다.')
        if cost_lines and re.search(r'비용|사업비|설치비|운영비|예산|보조금|지급액',user_question):
            if re.search(r'설치비|운영비',user_question):
                notice+=' 설치비·운영비를 구분하려면 비용별 세부 내역이 필요합니다.'
            return notice+'\n\n'+cost_lines
        return notice
    return None
