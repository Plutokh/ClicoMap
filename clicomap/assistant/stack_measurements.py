"""Units read from stack test reports and their calculation-time denominators."""

from decimal import Decimal
import re


VOLUME = r'[SN]?(?:m[3³]|㎥)'
CONCENTRATION = rf'mg\s*/\s*{VOLUME}'
FLOW = rf'{VOLUME}\s*/\s*(?:h(?:r)?|시간|min|분)'
FIELDS = {
    'concentration': ('농도', CONCENTRATION, 'mg/m³', 1_000_000),
    'flow': ('유량', FLOW, 'm³/h', 100_000_000),
    'hours': ('가동시간', r'시간|h', 'h', 8_784),
}
UNITS = {
    'concentration': ('mg/m³', 'mg/Sm³', 'mg/Nm³'),
    'flow': tuple(f'{prefix}m³/{time}' for prefix in ('', 'S', 'N') for time in ('h', 'min')),
}
RECORD_SOURCE = 'https://www.law.go.kr/LSW/flDownload.do?bylClsCd=110202&flSeq=157174939&gubun='


def normalize_unit(text):
    value = re.sub(r'\s+', '', text).lower().replace('㎥', 'm³').replace('m3', 'm³')
    if value in ('h', '시간'):
        return 'h'
    if '/' not in value:
        return None
    numerator, denominator = value.split('/', 1)
    numerator = numerator[:1].upper()+numerator[1:] if numerator in ('sm³','nm³') else numerator
    denominator = {'hr':'h', '시간':'h', '분':'min', 'sm³':'Sm³', 'nm³':'Nm³'}.get(denominator,denominator)
    unit = f'{numerator}/{denominator}'
    return unit if any(unit in units for units in UNITS.values()) else None


def field_unit(fields, key):
    quantity = key.split('_',1)[1]
    unit = fields.get(key+'_unit', FIELDS[quantity][2])
    if unit not in UNITS.get(quantity, (FIELDS[quantity][2],)):
        raise ValueError('굴뚝 수치에 적용한 측정 단위를 확인해 주세요.')
    return unit


def flow_per_hour(value, unit):
    return (float(Decimal(str(value))*60), unit.removesuffix('/min')+'/h') if unit.endswith('/min') else (value, unit)


def same_volume_basis(fields, keys):
    bases = set()
    for key in keys:
        quantity = key.split('_', 1)[1]
        if quantity in UNITS and key in fields:
            unit = field_unit(fields, key)
            bases.add(unit.split('/')[1 if quantity=='concentration' else 0])
    return len(bases) <= 1
