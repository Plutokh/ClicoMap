"""Read and ground the physical inputs of a VOC material balance."""
from collections import defaultdict
from dataclasses import dataclass
import re

from clicomap.data_access.voc_paint_references import PAINT_REFERENCES

from .extraction_grounding import NEG, record
from .novice_language import InputIssue


_NUMBER = r'(?<![\d.,A-Za-z])(?P<value>-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*'
_VOLUME = r'(?<![A-Za-z])g\s*/\s*(?:L(?![A-Za-z])|ℓ|리터)'
_FRACTION_UNIT = r'(?:%|퍼센트)'
_MASS = r'(?:(?:질량|중량|wt)\s*' + _FRACTION_UNIT + r'|%\s*w/w)'
_CONTENT = re.compile(_NUMBER + rf'(?P<unit>{_VOLUME}|{_MASS})', re.I)
_QUANTITY = re.compile(_NUMBER + r'(?P<unit>kg|킬로그램|L|ℓ|리터)(?![A-Za-z]|\s*/)', re.I)
_PERCENT = re.compile(_NUMBER + rf'(?P<unit>{_FRACTION_UNIT})')
_DENSITY_UNIT = r'kg\s*/\s*(?:L|ℓ|리터|m³|m3)|g\s*/\s*(?:mL|밀리리터|cm³|cm3)'
_DENSITY = re.compile(_NUMBER + rf'(?P<unit>{_DENSITY_UNIT})(?![A-Za-z\d])',re.I)
_USE = r'사용(?:량|한|할|해|하|했)|투입(?:량|한|할|해|하)|소비량|쓰(?:는|고|면|며|기)|쓴(?:다|다고)|썼|도료|용제|페인트'
_AIR = r'(?:공기\s*중\s*|공기\s*|대기\s*중\s*|대기\s*)?(?:배출|방출)\s*(?:분율|비율|률)|(?:공기|대기)(?:\s*중)?(?:으)?로\s*(?:나오는|나가는|배출되는|방출되는)\s*비율'
_PRODUCT_NAME = r'(?:용제|도료|페인트|제품)'
_SHARED = (
    r'양쪽|둘\s*다|공통|동일(?:한)?|전후'
    rf'|두\s*(?:경우|시나리오|{_PRODUCT_NAME})\s*(?:모두|다)'
    rf'|(?:기준|기존)\s*{_PRODUCT_NAME}\s*(?:과|와|·|/)\s*(?:대안|신규|새)\s*{_PRODUCT_NAME}\s*(?:모두|둘\s*다)'
    r'|(?:기준|기존)\s*(?:과|와|·|/)\s*(?:대안|신규)(?:\s*모두)?'
)
_SHORT_AIR_EDIT = re.compile(
    r'\s*(?:(?:이번에는|이번엔|그럼|그러면)\s+)?(?:'+_SHARED+r'|기준|기존|대안|신규|교체\s*[전후])'
    r'\s*(?:쪽\s*)?(?:은|는|을|를|만)?\s*'+_NUMBER+_FRACTION_UNIT+
    r'\s*(?:(?:으?로)\s*(?:다시\s*)?(?:바꾸|바꿔|맞추|맞춰|계산|적용|수정|변경)\s*'
    r'(?:면|해|해요|해줘|해주세요|해\s*줘요?)?|라면|이면|면|이에요|예요|입니다|이요|요)?\s*[.!?？]?\s*'
)
_AIR_LABEL = r'(?:' + _AIR + r')\s*(?:은|는|을|를|이|가|만|도|[:：=])?\s*(?:(?:' + _SHARED + r')\s*)?(?:약\s*)?'
_AIR_SIDE = r'(?:기준|기존|대안|신규|교체\s*[전후])\s*(?:은|는|이|가|:)?\s*'
_AIR_WITH_SIDE = _AIR_LABEL + rf'(?:{_AIR_SIDE})?'
_AIR_BEFORE = re.compile(_AIR_WITH_SIDE + r'(?:'+_NUMBER+_FRACTION_UNIT+r'\s*(?:가|는|를)?\s*(?:아니라|말고|대신|에서|→)\s*)?$')
_AIR_PAIRED = re.compile(_AIR_WITH_SIDE + _NUMBER + _FRACTION_UNIT +
                         r'\s*(?:[,，·]|이고|이며|그리고|와|과)\s*' + _AIR_SIDE + r'$')
_CURRENT_MATERIAL = (rf'(?:지금|현재)\s*(?:(?:쓰는|사용하는|사용\s*중인)\s*(?:{_PRODUCT_NAME}|건|것)'
                     rf'|{_PRODUCT_NAME}(?=\s*(?:은|는|이|가|[:：]|\d)))')
_CANDIDATE_MATERIAL = rf'(?:검토|고려)\s*중인\s*{_PRODUCT_NAME}'
_ROLE = re.compile(
    r'(?<![가-힣A-Za-z])(?:(?P<both>'+_SHARED+r')'
    rf'|(?P<base>기준|기존|종전|{_CURRENT_MATERIAL}|(?:교체|변경)\s*전|전(?=\s*(?:사용량|함유량|함량|배출|공기)))'
    rf'|(?P<policy>대안|신규|새(?=\s*{_PRODUCT_NAME})|{_CANDIDATE_MATERIAL}|(?:교체|변경)\s*후|후(?=\s*(?:사용량|함유량|함량|배출|공기))))'
)
_MATERIAL = re.compile(r'VOC|도료|용제|페인트|도장', re.I)
_SIDE_QUANTITY = re.compile(r'(?:기준|기존|대안|신규|교체\s*[전후])\s*(?:제품|장비|기기)?\s*(?:은|는|:)?\s*$')
SIDES = ('base','policy')
DENSITY_KEYS = frozenset(f'{side}_density' for side in SIDES)
CONTENT_BASIS_KEYS = frozenset(f'{side}_content_basis' for side in SIDES)
NUMERIC_KEYS = frozenset({'quantity', 'base_quantity', 'policy_quantity', 'base_content',
                          'policy_content', 'base_airborne', 'policy_airborne'}) | DENSITY_KEYS
VOLUME_FIELD = 'voc_volume_ref'
AIR_REFERENCE_FIELD = 'voc_air_reference'
AIR_REFERENCE_CHOICE = '양쪽 도장에 방지·회수시설이 없다고 가정하고 공개 참고값 적용'
_NO_CONTROLS = re.compile(r'(?:방지|저감|포집|회수)(?:\s*[·/및과와,]\s*(?:방지|저감|포집|회수))*'
                         r'\s*(?:시설|설비|장치|공정)?\s*(?:가|이|는|도)?\s*(?:없|미설치)|무방지')
_CONTROLLED = re.compile(r'있(?:습니다|어요|다고|는)|설치(?:했|하|함|한)|(?:가동|사용)\s*(?:중|해|합)|'
                         r'도입|달(?:아|았|겠|고)|붙(?:여|였|이)|폐용제.{0,12}(?:반출|처리)|(?:활성탄|흡착기|산화장치|RTO|RCO)', re.I)


def air_release_reference(text, *, continuation=False):
    """A shared process assumption requires explicit scope and never follows a control change."""
    if not (continuation or _MATERIAL.search(text)):
        return None
    no_controls = _NO_CONTROLS.search(text)
    mentions_controls = re.search(r'방지|저감\s*(?:시설|장치)|포집|회수|활성탄|흡착기|산화장치|RTO|RCO', text, re.I)
    if continuation and (mentions_controls and _CONTROLLED.search(text) or re.search(
            r'(?:공개\s*)?참고값(?:은|을|을\s*이제)?\s*(?:빼|제외|취소|쓰지\s*마|적용하지)', text)):
        return 'off'
    if not no_controls or not re.search(_SHARED, text) or not re.search(r'가정|참고값|기준으로', text):
        return None
    if _CONTROLLED.search(text) or re.search(r'없는지|없을까|없나요|없다는 뜻|아닌|말고|취소|한쪽|대안만|기준만|에만', text):
        return None
    return 'uncontrolled_coating'


PAINT_REF_FIELDS = frozenset({'base_content_ref', 'policy_content_ref'})
GROUNDED_FIELDS = NUMERIC_KEYS | PAINT_REF_FIELDS | {VOLUME_FIELD, AIR_REFERENCE_FIELD}
VOLUME_LABELS = {'product':'희석 전 제품 부피','mixture':'희석 후 혼합액 부피',
                 'paint_test':'시험성적서와 같은 조제 상태의 부피'}
VOLUME_CHOICES = tuple(f'함유량과 사용량 모두 {VOLUME_LABELS[key]} 기준' for key in ('product', 'mixture'))
PAINT_VOLUME_CHOICE = '사용량은 각 시험성적서와 같은 조제 상태의 부피 기준'
_PAINT_VOLUME = re.compile(r'(?:시험\s*)?성적서(?:와|의)?\s*(?:같은|동일한)\s*조제\s*(?:상태|조건)(?:의)?\s*(?:부피\s*)?기준')
_RANGE_END = re.compile(r'\d\s*(?:[~∼–〜]|\bto\b)\s*$',re.I)


def _density_range(text, start, end):
    return bool(_RANGE_END.search(text[max(0,start-30):start]) or re.match(
        r'\s*(?:[~∼–〜]|이상|이하|미만|초과|또는)',text[end:]))


def _paint_name_pattern(name):
    pattern = r'\s*'.join(map(re.escape, name))
    if name[0].isascii() and name[0].isalnum():
        pattern = r'(?<![A-Za-z0-9-])' + pattern
    if name[-1].isascii() and name[-1].isalnum():
        pattern += r'(?![A-Za-z0-9-])'
    return re.compile(pattern,re.I)


_PAINT_NAMES = {key: _paint_name_pattern(row['name']) for key, row in PAINT_REFERENCES.items()}
_PRODUCT = r'희석\s*(?:전|하기\s*전)|원액|제품(?:\s*부피)?\s*기준'
_MIXTURE = r'희석\s*(?:후|한\s*(?:뒤|후))|혼합액|희석액'
_VOLUME_VALUES = re.compile(rf'(?P<product>{_PRODUCT})|(?P<mixture>{_MIXTURE})')
_VOLUME_ROLES = re.compile(r'(?P<quantity>사용량|투입량|투입\s*부피)|(?P<content>함유량|함량|(?<![A-Za-z])g\s*/\s*L)',re.I)
_VOL_QUESTION = re.compile(r'기준인지|어느\s*기준|무슨\s*기준|기준인가|기준이\s*(?:다른가|같은가|맞나)|확인해야')


def volume_reference(text, *, continuation=False):
    """Confirm only an explicit common volume basis; hold mixed or unclear bases."""
    if (test_basis := _PAINT_VOLUME.search(text)):
        if _VOL_QUESTION.search(text) or re.match(NEG, text[test_basis.end():]):
            return 'unconfirmed'
        if _VOLUME_VALUES.search(text):
            return 'mismatch'
        return 'paint_test'
    if not (continuation or _MATERIAL.search(text) or has_paint_name(text)):
        return None
    references = list(_VOLUME_VALUES.finditer(text))
    if not references:
        return None
    bases = {match.lastgroup for match in references}
    roles = list(_VOLUME_ROLES.finditer(text))
    if _VOL_QUESTION.search(text):
        return 'unconfirmed' if roles else None
    shared = ('함유량과 사용량' in text or '사용량과 함유량' in text
              or re.search(r'둘\s*다|두\s*값\s*모두|모두\s*(?:희석|원액|제품|혼합액)',text))
    short_confirmation = continuation and not roles and re.fullmatch(
        r'\s*(?:희석\s*(?:전|후)\s*)?(?:제품|원액|혼합액|희석액)(?:\s*부피)?\s*기준(?:입니다|이에요|이에요\s*계산해\s*주세요|으로\s*계산해\s*주세요)?[.!]?\s*',text)
    if (shared or short_confirmation) and len(bases)==1 and not any(re.match(NEG,text[match.end():]) for match in references):
        return next(iter(bases))
    paired = {}
    for index, role in enumerate(roles):
        end = roles[index+1].start() if index+1<len(roles) else len(text)
        stated = {match.lastgroup for match in references if role.end()<=match.start()<end}
        if stated:
            paired.setdefault(role.lastgroup,set()).update(stated)
    if paired.keys()=={'content','quantity'} and all(len(stated)==1 for stated in paired.values()):
        return next(iter(paired['content'])) if paired['content']==paired['quantity'] else 'mismatch'
    return 'unconfirmed' if roles else None


def is_unit_question(text):
    return bool(has_paint_name(text) or volume_reference(text) or _MATERIAL.search(text) and re.search(_VOLUME, text, re.I) and re.search(_MASS, text, re.I)
                and re.search(r'변환|환산|밀도|단위.{0,8}맞추', text))


def compares_materials(text, *, prior_fields=None):
    """Recognize baseline and alternative as roles in a VOC material comparison."""
    if prior_fields is not None:
        short_airborne = allows_short_air_edit(prior_fields)
        if any(metric == 'airborne' for metric, *_ in _physical_values(text, short_airborne=short_airborne)):
            return True
    if not _MATERIAL.search(text) or not re.search(r'용제|도료|페인트|함량|함유량|공기\s*배출\s*분율',text):
        return False
    roles = {match.lastgroup for match in _ROLE.finditer(text)}
    return 'both' in roles or {'base','policy'} <= roles


def has_paint_name(text):
    return any(pattern.search(text) for pattern in _PAINT_NAMES.values())


def _paint_claims(text):
    hits = sorted((match.start(), match, key) for key, pattern in _PAINT_NAMES.items()
                  for match in pattern.finditer(text) if not re.match(NEG, text[match.end():]))
    roles = list(_ROLE.finditer(text))
    paired = len(hits) == 2 and re.fullmatch(r'\s*(?:에서|대신)\s*', text[hits[0][1].end():hits[1][0]])
    for i, (start, match, key) in enumerate(hits):
        role = next((role.lastgroup for role in reversed(roles) if role.end() <= start), None)
        if paired and (role not in ('base', 'policy') or i == 1 and role == 'base'):
            role = ('base', 'policy')[i]
        if role not in ('base', 'policy'):
            yield None, key, match[0]
        else:
            yield role+'_content_ref', key, match[0]


@dataclass(frozen=True)
class Claim:
    key: str
    value: float
    unit: str
    start: int
    end: int


def allows_short_air_edit(fields):
    """Read a scoped percentage reply once the volume balance identifies both products."""
    return all(fields.get(f'{side}_content_basis', fields.get('voc_basis')) == 'volume'
               and (f'{side}_airborne' in fields or
                    (f'{side}_content' in fields and (f'{side}_quantity' in fields or 'quantity' in fields)))
               for side in SIDES)


def _physical_values(text, *, short_airborne=False):
    short_edit = _SHORT_AIR_EDIT.fullmatch(text) if short_airborne else None
    values = []
    for metric, pattern in [('content', _CONTENT), ('quantity', _QUANTITY), ('airborne', _PERCENT), ('density',_DENSITY)]:
        for match in pattern.finditer(text):
            unit = match['unit']
            left, right = text[max(0, match.start() - 40):match.start()], text[match.end():]
            if re.match(NEG, right):
                continue
            if metric == 'airborne':
                if not (short_edit or _AIR_BEFORE.search(left)
                        or _AIR_PAIRED.search(left)
                        or re.match(r'\s*(?:가|는|만)?\s*(?:공기|대기)(?:\s*중)?(?:으)?로\s*(?:나오|나가|배출|방출)', right)):
                    continue
                unit = '%'
            elif metric == 'quantity':
                if (re.match(r'\s*(?:감축|감소|저감|증가|이상|이하)', right)
                        or re.search(r'(?:최소|목표(?:량)?|감축량)\s*(?:은|는|:)?\s*$', left)):
                    continue
                if not (re.search(_USE, left) or re.search(r'^[^\d\n;.!?]{0,16}(?:' + _USE + r')', right)
                        or _SIDE_QUANTITY.search(left)):
                    continue
                unit = 'kg' if unit.lower() in ('kg', '킬로그램') else 'L'
            elif metric == 'content':
                unit = 'volume' if re.fullmatch(_VOLUME, unit, re.I) else 'mass'
            value=float(match['value'].replace(',', ''))
            if metric=='density':
                if _density_range(text,match.start(),match.end()):
                    continue
                if re.search(r'm[³3]$',unit,re.I):
                    value/=1000
                unit='kg/L'
            values.append((metric,value,unit,match.start(),match.end()))
    return sorted(values, key=lambda item: item[3])


def claims(text, values, *, continuation=False, density_target=None):
    roles = list(_ROLE.finditer(text))
    first = roles[0] if roles else None
    # An unlabelled description before an explicit new product can be the
    # baseline if it already gives both a usage and a concentration.
    implicit_base = (first is not None and first.lastgroup == 'policy' and _MATERIAL.search(text[:first.start()])
                     and {'quantity', 'content'} <= {m for m, _, _, pos, _ in values if pos < first.start()})
    paired = {}
    superseded = set()
    for a, b in zip(values, values[1:]):
        if a[0] != b[0] or a[2] != b[2] or not re.fullmatch(r'\s*(?:에서|→)\s*', text[a[4]:b[3]]):
            continue
        prior_role = next((role.lastgroup for role in reversed(roles) if role.end() <= a[3]), None)
        if continuation and (a[0] == 'quantity' or a[0] in ('content','airborne','density') and prior_role in SIDES):
            # For a scoped edit, the first number describes the value being
            # replaced. Preserve the other side of the saved scenario.
            superseded.add(a[3])
        elif a[0] in ('content', 'quantity'):
            paired.update({a[3]: 'base', b[3]: 'policy'})
    result = []
    side, role_index = ('base' if implicit_base else None), 0
    named_sides = set()
    for metric, value, unit, start, end in values:
        while role_index < len(roles) and roles[role_index].end() <= start:
            side = roles[role_index].lastgroup
            named_sides.add(side)
            role_index += 1
        if start in superseded:
            continue
        assigned = paired.get(start, side)
        if metric=='density' and assigned is None and density_target in DENSITY_KEYS:
            if re.fullmatch(r'\s*(?:밀도\s*(?:는|가|:)?\s*)?'+_DENSITY.pattern+r'\s*(?:입니다|이에요|이요|요)?[.!]?\s*',text,re.I):
                assigned=density_target.split('_')[0]
        if (metric=='quantity' and start not in paired and ('both' in named_sides or {'base','policy'}<=named_sides)
                and re.search(r'각각\s*$',text[:start])
                and re.match(r'\s*(?:씩\s*)?(?:을|를)?\s*(?:쓴|쓰|사용|투입|으로\s*(?:가정|계산))',text[end:])):
            assigned = 'both'
        keys = (('quantity',) if assigned in ('both', None) else (f'{assigned}_quantity',)) if metric == 'quantity' else (
            (f'base_{metric}', f'policy_{metric}') if assigned == 'both' else (f'{assigned}_{metric}',) if assigned else ())
        result.extend(Claim(key, value, unit, start, end) for key in keys)
    return result


def extract(text, *, continuation=False, density_target=None, short_airborne=False):
    """Apply the same side, unit and conflict rules with or without a provider."""
    from .conversation_parse import LABELS

    fields, issues, by_key = {}, [], defaultdict(set)
    basis = {key for key, pattern in [('volume', _VOLUME), ('mass', _MASS)] if re.search(pattern, text, re.I)}
    if len(basis) == 1:
        fields['voc_basis'] = next(iter(basis))
    physical = _physical_values(text, short_airborne=short_airborne)
    grounded = claims(text, physical, continuation=continuation,density_target=density_target)
    named_bases={c.key:c.unit for c in grounded if c.key in ('base_content','policy_content')}
    if len(basis)>1 and len(named_bases)<2:
        issues.append(InputIssue('함유량의 g/L와 질량%를 맞추려면 제품별 밀도(kg/L)가 필요합니다. '
                                 '질량% = 함유량(g/L) ÷ (10 × 밀도(kg/L))입니다. '
                                 '제품의 사용량이 L이고 함유량이 질량%이거나, 사용량이 kg이고 함유량이 g/L일 때 그 제품의 밀도를 알려주세요.', 'voc_basis'))
    for claim in grounded:
        by_key[claim.key].add((claim.value, claim.unit))
    if any(metric == 'airborne' and not any(c.start == start for c in grounded) for metric, _, _, start, _ in physical):
        issues.append(InputIssue('공기배출분율이 기준·대안 중 어느 쪽에 해당하는지 알려주세요. 양쪽에 같은 비율이면 그렇게 말씀해 주세요.',
                                 'base_airborne', 'policy_airborne'))
    if any(metric=='density' and not any(c.start==start for c in grounded) for metric,_,_,start,_ in physical):
        issues.append(InputIssue('밀도(kg/L)를 적용할 제품을 알려주세요. 예를 들어 대안 제품 밀도 1.2kg/L입니다.',*sorted(DENSITY_KEYS)))
    if any(_density_range(text,m.start(),m.end()) for m in _DENSITY.finditer(text)):
        issues.append(InputIssue('제품 밀도의 적용값을 하나로 알려주세요. 시험성적서에 범위만 있으면 검토에 쓸 값을 지정해 주세요.',*sorted(DENSITY_KEYS)))
    invalid = []
    for key, candidates in by_key.items():
        if len(candidates) != 1:
            issue = InputIssue(LABELS[key]+'에 서로 다른 값이 있습니다. 사용할 값과 단위를 하나로 알려주세요.', key)
            issue.voc_recheck = True
            issues.append(issue)
            continue
        value, unit = next(iter(candidates))
        if not 0 <= value <= (100 if unit in ('%', 'mass') else 1e12) or key in DENSITY_KEYS and not 0<value<=100:
            invalid.append(key)
            continue
        fields[key] = value
        if key in named_bases and len(basis)>1:
            fields[key+'_basis']=unit
        if key.endswith('quantity'):
            fields[key+'_unit'] = unit
    if invalid:
        issue = InputIssue('VOC 입력의 허용 범위를 다시 확인해 주세요. '+', '.join(LABELS[key] for key in invalid)
                           +'. 사용량·함유량은 0 이상, 분율은 0~100%, 제품 밀도는 0 초과입니다.', *invalid)
        issue.voc_recheck = True
        issues.insert(0, issue)
    unconfirmed = {key for issue in issues for key in getattr(issue,'input_keys',())}
    if any(key in unconfirmed for key in ('base_content','policy_content')):
        fields.pop('voc_basis',None)
    paints = defaultdict(set)
    for key, paint_id, _ in _paint_claims(text):
        paints[key].add(paint_id)
    for key, ids in paints.items():
        if key is None or len(ids) != 1:
            issues.append(InputIssue('시험성적서 참고값을 쓸 제품을 기준·대안별로 하나씩 알려주세요.',
                                     *(PAINT_REF_FIELDS if key is None else (key,))))
        elif key.removesuffix('_ref') not in fields:
            fields[key] = next(iter(ids))
    if (reference := volume_reference(text, continuation=continuation)) and (fields.get('voc_basis')!='mass' or reference in ('unconfirmed','mismatch')):
        fields[VOLUME_FIELD]=reference
    if release_reference := air_release_reference(text, continuation=continuation):
        fields[AIR_REFERENCE_FIELD]=release_reference
    return fields, issues


def merge_content_bases(previous, patch):
    """Keep each product's unit when the other product changes units."""
    numeric = {f'{side}_content' for side in SIDES} & patch.keys()
    if not numeric:
        return
    global_unit=patch.get('voc_basis')
    old_unit=previous.get('voc_basis')
    if not (CONTENT_BASIS_KEYS & (previous.keys() | patch.keys()) or
            global_unit and old_unit and global_unit!=old_unit and len(numeric)==1):
        return
    for side in SIDES:
        key=f'{side}_content'
        basis_key=key+'_basis'
        if basis_key in patch:
            continue
        if key in numeric and global_unit:
            patch[basis_key]=global_unit
        elif key in previous and basis_key not in previous and old_unit:
            patch[basis_key]=old_unit
    patch.pop('voc_basis',None)


def ai_patch(text, local_fields, config, *, continuation=False, density_target=None, short_airborne=False):
    from .conversation_parse import LABELS
    from .source_selection import select

    source = {}
    physical = _physical_values(text, short_airborne=short_airborne)
    short_edit = short_airborne and _SHORT_AIR_EDIT.fullmatch(text)
    for claim in claims(text, physical, continuation=continuation,density_target=density_target):
        if local_fields.get(claim.key) == claim.value:
            source.setdefault(claim.key, dict(key=claim.key, label=LABELS[claim.key], value=claim.value,
                                              quote=text if short_edit else text[claim.start:claim.end]))
    for key, paint_id, quote in _paint_claims(text):
        if local_fields.get(key) == paint_id:
            source[key] = dict(key=key, label=LABELS[key], value=paint_id, quote=quote)
    for key in (VOLUME_FIELD, AIR_REFERENCE_FIELD):
        if key in local_fields:
            source[key] = dict(key=key,label=LABELS[key],value=local_fields[key],quote=text)
    if source.keys() != GROUNDED_FIELDS & local_fields.keys():
        from .source_selection import SelectionError

        raise SelectionError('schema_mismatch')
    selected = select(text, list(source.values()),
                      '도료·용제 VOC 물질수지의 기준·대안 입력을 고르세요. '
                      '양쪽에 같은 공기배출분율을 정하면 기준과 대안의 두 ID를 함께 고릅니다. '
                      '사용량, 함유량, 제품 밀도, 공기배출분율은 각각 다른 입력입니다. '
                      '시험성적서 제품 ID는 사용자 원문에서 확인된 기준·대안 제품명입니다. '
                      '제품·혼합액 기준을 묻거나 다른 기준이 명시된 경우 대조가 필요하다는 항목을 선택하세요. '
                      '공개 참고값의 적용 또는 취소는 별도 입력 항목입니다.', config)
    values = {}
    for item in selected:
        key, value, quote = item['key'], item['value'], item['quote']
        values[key] = local_fields[key]
        unit_key = key+'_unit' if key.endswith('quantity') else 'voc_basis' if key.endswith('_content') else None
        if unit_key and unit_key in local_fields:
            values[unit_key] = local_fields[unit_key]
        if key+'_basis' in CONTENT_BASIS_KEYS and key+'_basis' in local_fields:
            values[key+'_basis'] = local_fields[key+'_basis']
        record(key, value, quote, 'accepted', 'VOC 원문의 기준·대안, 숫자와 단위를 확인함', known=True)
    return 'voc', values
