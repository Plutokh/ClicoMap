"""Normalize target calendar expressions while retaining their stated reference."""

from dataclasses import dataclass
from datetime import date
import re


MONTH_END=r'(?:\s*말(?!고))?'
CALENDAR_DATE = re.compile(rf'(?P<year>20\d{{2}})\s*(?:년(?:\s*(?:(?P<month>\d{{1,2}})\s*월{MONTH_END}|(?P<end>말(?!고))))?|-(?P<iso>\d{{2}})(?!\d))')
_CLOCK_YEARS={'올해':0,'금년':0,'내년':1,'내후년':2,'작년':-1,'지난해':-1,'재작년':-2}
_CLOCK_MONTHS={'이번달':0,'다음달':1,'다다음달':2,'지난달':-1}
_ANCHOR_YEARS={'같은해':0,'다음해':1,'이듬해':1,'익년':1,'다다음해':2,'전년':-1,'전년도':-1}
_CLOCK_YEAR=r'내후년|올해|금년|내년|재작년|작년|지난\s*해'
_CLOCK_MONTH=r'다다음\s*달|이번\s*달|다음\s*달|지난\s*달'
_ANCHOR_YEAR=r'다다음\s*해|다음\s*해|같은\s*해|이듬해|익년|전년도?'
RELATIVE_DATE=re.compile(rf'(?<![가-힣])(?:(?P<clock_month>{_CLOCK_MONTH})|'
                         rf'(?:(?P<clock_year>{_CLOCK_YEAR})|(?P<anchor_year>{_ANCHOR_YEAR}))'
                         rf'(?:의)?\s*(?:(?P<month>\d{{1,2}})\s*월{MONTH_END}|(?P<end>말(?!고)))?)')


@dataclass(frozen=True)
class ResolvedMonth:
    month: str
    basis: dict


def calendar_month(match):
    month=match['month'] or match['iso'] or ('12' if match['end'] else None)
    return f"{match['year']}-{int(month):02d}" if month else None


def shift_month(month, offset):
    year,mon=map(int,month.split('-'))
    if not 1<=mon<=12:
        raise ValueError('기준 월은 1~12월이어야 합니다.')
    year,index=divmod(year*12+mon-1+offset,12)
    return f'{year:04d}-{index+1:02d}'


def relative_month(match, *, today=None, cutoff=None, allow_year_only=False):
    """Resolve clock references from the turn date and linked years from a named cutoff."""
    linked=match['anchor_year'] is not None
    if (linked and not cutoff) or (not linked and today is None):
        raise ValueError('상대 시점의 기준 연도와 월을 확인해 주세요.')
    if not linked:
        reference=date.fromisoformat(today.isoformat() if isinstance(today,date) else today)
    if match['clock_month']:
        offset=_CLOCK_MONTHS[re.sub(r'\s+','',match['clock_month'])]
        base=reference.strftime('%Y-%m')
        return ResolvedMonth(shift_month(base,offset),dict(kind='clock_month',base=reference.isoformat(),offset=offset))
    source='anchor_year' if linked else 'clock_year'
    names=_ANCHOR_YEARS if linked else _CLOCK_YEARS
    offset=names[re.sub(r'\s+','',match[source])]
    base=cutoff if linked else reference.isoformat()
    year=int(base[:4])+offset
    month=int(match['month']) if match['month'] else 12 if match['end'] else None
    if month is None and allow_year_only:
        resolved=f'{year:04d}'
    elif month is not None and 1<=month<=12:
        resolved=f'{year:04d}-{month:02d}'
    else:
        raise ValueError('상대 시점에서 마감 월을 1~12월로 알려주세요.')
    return ResolvedMonth(resolved,dict(kind=source,base=base,offset=offset))


def month_formula(basis, target):
    kind=basis['kind']
    if kind=='confirmed_month':
        return f'확인한 적용 월 {target}'
    if kind=='shared_year':
        year=basis['base']
        if target[:4]!=year:
            raise ValueError('적용 월의 연도가 질문에서 확인한 연도와 다릅니다.')
        return f'질문의 {year}년을 적용 → {target}' if len(target)==7 else f'질문의 {year}년을 월별 조건에 적용'
    base,offset=basis['base'],basis['offset']
    sign='+' if offset>=0 else '−'
    if kind=='offset' or kind=='clock_month':
        expected=shift_month(base[:7],offset)
        formula=f'{base[:7]} {sign} {abs(offset)}개월 = {target}'
    else:
        year=int(base[:4])+offset
        expected=f'{year:04d}'+target[4:]
        formula=f'{base[:4]}년 {sign} {abs(offset)}년 = {year}년'
        if len(target)==7:formula+=f', {int(target[5:])}월 → {target}'
    if expected!=target:
        raise ValueError('기준 날짜와 월 이동량이 저장한 마감과 다릅니다.')
    return formula


def deadline_formula(change):
    basis=change.get('calendar')
    return month_formula(basis,change['to']) if basis else None
