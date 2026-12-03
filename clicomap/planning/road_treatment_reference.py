"""Reviewed treatment reference for scenario estimates on paved urban roads."""

from copy import deepcopy


REFERENCE_ID = 'urban_cacl2_kaia_2023_v1'
PRICE_REFERENCE_ID = 'guri_cacl2_payment_2026_v1'
PRICE_REFERENCE = {
    'id': PRICE_REFERENCE_ID,
    'paid_krw': 44_842_980,
    'purchase_kg': 215_000,
    'source': {
        'title': '구리시 · 제설용 염화칼슘 215톤 물품대금 지급',
        'url': 'https://www.guri.go.kr/www/newselectContractWebView.do?ctrtAcctBookMngNo=202600310356&key=307&menuIdx=5375&thisPage=',
        'location': '물품대금지급현황 · 2026-02-06 완납급',
    },
}
COST_COLUMN = '공개 단가 적용 자재비(원)'
_REFERENCE = {
    'id': REFERENCE_ID,
    'material': '염화칼슘(CaCl₂)',
    'source': {
        'title': '국토교통부·국토교통과학기술진흥원 · 도로 미세먼지 저감기술 개발 및 실증연구',
        'url': 'https://www.codil.or.kr/filebank/original/RK/OTKCRK240204/OTKCRK240204.pdf',
        'location': '본문 193~195쪽 · 살포식 비산먼지 흡착제 운영 매뉴얼',
    },
    'dose_g_m2': 20,
    'duration_days': [1, 2],
    'basis': '국내 포장도로 실증을 현재 도로의 예비 시나리오에 전용',
}


def resolve(fields):
    """Fill the duration only when missing. Keep the original request for replay."""
    price = fields.get('treatment_price_reference')
    if price is not None and (price != PRICE_REFERENCE_ID or 'treatment_reference' not in fields
                              or 'price_krw_l' in fields or 'dose_l_m2' in fields):
        raise ValueError('구리시 염화칼슘 참고 단가는 공개 실증의 질량 기준에 적용합니다. 별도 액상 단가·살포량과 함께 쓸 수 없습니다.')
    if 'treatment_reference' not in fields:
        return fields, None
    if fields['treatment_reference'] != REFERENCE_ID or fields.get('observed_only'):
        raise ValueError('적용할 도로 약제 참고자료의 범위를 확인해 주세요.')
    reference = deepcopy(_REFERENCE)
    reference['used_for_duration'] = 'duration' not in fields
    if price:
        reference['purchase_price'] = deepcopy(PRICE_REFERENCE)
    return {'duration': reference['duration_days'][0], **fields}, reference


def material_cost(area_m2, reference):
    purchase = reference['purchase_price']
    return (area_m2 * reference['dose_g_m2'] / 1000
            * purchase['paid_krw'] / purchase['purchase_kg'])
