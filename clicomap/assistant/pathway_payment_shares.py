"""Read stated percentages and explicitly assigned residual shares."""

from decimal import Decimal
import re

from .pathway_existing_grants import _accounts

NUMBER_START = r'(?<![A-Za-z0-9.+−-])'
PERCENT = re.compile(rf'{NUMBER_START}(?P<number>[+−-]?\s*\d+(?:\.\d{{1,8}})?)\s*(?:%|퍼센트)')
_UNIT = re.compile(r'%|퍼센트')
UNREGISTERED_ACCOUNT = re.compile(r'(?:아직\s*)?(?:미등록|등록\s*(?:이\s*)?(?:되지\s*않은|안\s*된))')
_REMAINDER = re.compile(r'(?<![가-힣])(?:나머지(?:\s*몫)?|남은\s*(?:몫|비율|분담분)|잔여\s*(?:분|몫|비율))'
                        r'(?:으로|로|은|는|이|가|을|를)?(?![가-힣]|\s*(?:조건|항목|비용|예산|기간|정책|입력|설정))')
_PAIR_SEPARATOR = re.compile(r'[,，、;]|\.(?=\s+[가-힣])|\s+(?:그리고|및)\s+')
_REMAINDER_AMBIGUITY = re.compile(r'말고|대신|않|제외|반반|절반|일부|나눠|가능한\s*한|모자라면|부족하면'
                                  r'|(?:계정|재원|회계|[국시도군구]비)\s*(?:과|와|및|랑|하고|외(?:에)?)(?=\s*[가-힣])')
_AMBIGUOUS = re.compile(r'대략|약\s*\d|이상|이하|미만|초과|이내|정도|또는|혹은'
                        r'|나머지\s*(?:기간|정책|사업|후보|비용|예산|지역)'
                        r'|\d\s*(?:%|퍼센트)?\s*[~∼–-]\s*\d+(?:\.\d+)?\s*(?:%|퍼센트)|(?:%|퍼센트)\s*(?:[pP]\b|포인트)')


def has_split(text):
    values = list(PERCENT.finditer(text))
    return has_remainder(text) or len(values)>1 or any(
        Decimal(match['number'].strip().replace(' ', '').replace('−','-'))!=100 for match in values)


def has_remainder(text):
    return bool(_REMAINDER.search(text))


def has_unit(text):
    return bool(_UNIT.search(text))


def invalid_syntax(text):
    values=list(PERCENT.finditer(text))
    return has_unit(text) and (len(values)!=len(_UNIT.findall(text)) or _AMBIGUOUS.search(text)
                              or any(match['number'].strip()[0] in '+−-' for match in values))


def _literal_pairs(text,plan):
    values = list(PERCENT.finditer(text))
    if not values or len(values)!=len(_UNIT.findall(text)) or _AMBIGUOUS.search(text):
        raise ValueError('계정 이름과 확정한 비율을 함께 적어 주세요.')
    amounts = [match['number'].strip() for match in values]
    if any(value[0] in '+−-' or not 0<=Decimal(value)<=100 for value in amounts):
        raise ValueError('분담률은 부호 없이 0%부터 100%까지 적어 주세요.')

    def oriented(before):
        found = {}
        for index,(match,amount) in enumerate(zip(values,amounts,strict=True)):
            if before:
                start = values[index-1].end() if index else 0
                end = match.end()
                account_words = text[start:match.start()]
            else:
                start = match.start()
                end = values[index+1].start() if index+1<len(values) else len(text)
                account_words = text[match.end():end]
            accounts,_ = _accounts(account_words,plan)
            if UNREGISTERED_ACCOUNT.search(account_words) or len(accounts)!=1 or accounts[0]['id'] in found:
                return {}
            found[accounts[0]['id']] = (Decimal(amount),text[start:end].strip(' ,，'))
        unbound = text[values[-1].end():] if before else text[:values[0].start()]
        accounts,_ = _accounts(unbound,plan)
        return {} if accounts else found

    before,after = oriented(True),oriented(False)
    if before and after or not (before or after):
        raise ValueError('각 비율이 어느 계정 몫인지 확인할 수 없어요. 등록된 계정 하나와 비율 하나를 짝지어 알려주세요.')
    return before or after


def parse(text,plan):
    """Return account → (percent or residual instruction, raw quote)."""
    markers=list(_REMAINDER.finditer(text))
    if not markers:
        return _literal_pairs(text,plan)
    if len(markers)!=1 or _AMBIGUOUS.search(text) or invalid_syntax(text):
        raise ValueError('남은 비율을 맡을 계정 하나와 다른 계정의 확정 비율을 알려주세요.')

    parts=[part.strip() for part in _PAIR_SEPARATOR.split(text) if part.strip()]
    index=next(i for i,part in enumerate(parts) if has_remainder(part))
    marked=parts[index]
    marker=_REMAINDER.search(marked)
    variants=[parts]
    # The remainder and a literal can share a sentence without a comma.
    literals=list(PERCENT.finditer(marked))
    if literals:
        bounds={marker.start(),marker.end()}
        if before:=[match for match in literals if match.end()<=marker.start()]:
            bound=before[-1].end()
            connector=re.match(r'(?:이고|이며|하고|이면서|고|로|은|는)?\s*',marked[bound:])
            bounds.add(bound+connector.end())
        if after:=[match for match in literals if marker.end()<=match.start()]:
            bounds.add(after[0].start())
        variants.extend([*parts[:index],marked[:bound].strip(),marked[bound:].strip(),*parts[index+1:]]
                        for bound in sorted(bounds) if 0<bound<len(marked) and marked[:bound].strip() and marked[bound:].strip())

    options={}
    for alternative in variants:
        try: pairs=_partition_pairs(alternative,plan)
        except ValueError:continue
        identity=tuple(sorted((fid,value) for fid,(value,_) in pairs.items()))
        options.setdefault(identity,pairs)
    if len(options)!=1:
        raise ValueError('남은 비율을 맡을 계정 하나와 다른 계정의 확정 비율을 알려주세요.')
    return next(iter(options.values()))


def _partition_pairs(parts,plan):
    pairs={}
    for part in parts:
        if has_remainder(part):
            amounts=list(PERCENT.finditer(part))
            accounts,_=_accounts(part,plan)
            if len(accounts)!=1 or len(amounts)>1 or UNREGISTERED_ACCOUNT.search(part) or _REMAINDER_AMBIGUITY.search(part):
                raise ValueError
            if amounts:
                amount=Decimal(amounts[0]['number'].strip())
                if not 0<=amount<=100:raise ValueError
            else:
                amount=None
            values={accounts[0]['id']:(amount,part)}
        elif has_unit(part):
            values=_literal_pairs(part,plan)
        elif not pairs and not _accounts(part,plan)[1]:
            continue
        else:
            raise ValueError
        if pairs.keys() & values.keys():
            raise ValueError
        pairs.update(values)
    return pairs


def recover_pairs(text,plan):
    """Retain independently quoted pairs when a separate account is unrecognized."""
    known={}
    duplicates=set()
    for fragment in _PAIR_SEPARATOR.split(text):
        if has_remainder(fragment):continue
        try:values=_literal_pairs(fragment,plan)
        except ValueError:continue
        for fid,pair in values.items():
            if fid in known:duplicates.add(fid)
            known[fid]=pair
    return {fid:pair for fid,pair in known.items() if fid not in duplicates}


def pct(share):
    return f'{Decimal(str(share))*100:.8f}'.rstrip('0').rstrip('.')+'%'
