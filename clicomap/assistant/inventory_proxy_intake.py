"""A separate opt-in; general scenario consent never enables missing pollutant factors."""
import re

CONFIRM='CAPSS 연료 대용 시나리오 포함'
TEXT={'inventory_proxy_basis'}
LABELS={'inventory_proxy_basis':'공동 물질의 연료 대용 시나리오 확인'}
CONFIRMED='common_fuel_no_control_v1'


def extract(text):
    if text==CONFIRM:return dict(inventory_proxy_basis=CONFIRMED,calendar_mode='execution_v1')
    if re.search(r'(?:CAPSS|캡스|연료\s*대용|기본\s*계수).{0,20}(?:사용하지\s*(?:마|말)|쓰지\s*(?:마|말)|제외해|빼줘|취소|철회|거부)',text,re.I):
        return dict(inventory_proxy_basis='declined')
    return {}


def validate(fields):
    if 'inventory_proxy_basis' in fields and fields['inventory_proxy_basis'] not in (CONFIRMED,'declined'):
        raise ValueError('공동 물질 대용 시나리오의 확인 상태가 다릅니다.')


def offer(fields,resources):
    if fields.get('inventory_proxy_basis')==CONFIRMED or fields.get('evidence_preference')=='observed_only':return None
    if fields.get('quantity_mode')=='support_count_v1' or fields.get('execution_focus')=='vehicle':return None
    if fields.get('execution_mode')=='fixed' and fields.get('boiler_quantity')==0:return None
    if not fields.get('region') or not any(fields.get(k) is not None for k in ('years','period_months','calendar_end')):return None
    species={s for s,k in [('SOx','sox'),('VOC','voc'),('NH3','nh3')] if k+'_minimum_tonnes' in fields}
    if fields.get('portfolio_goal') in ('SOx','VOC','NH3'):species.add(fields['portfolio_goal'])
    if not species or not resources.get('inventory_fuel_proxy'):return None
    if fields.get('inventory_proxy_basis')=='declined':
        return dict(prompt='CAPSS 공통 연료계수 대용 시나리오를 제외한다는 조건을 유지했습니다. 원래 '+', '.join(sorted(species))+' 목표를 평가하려면 해당 보일러의 전후 질량 계수·연료량·가동 및 방지설비 자료가 더 필요합니다. 미평가 효과를0으로 두거나 목표를 해제하지 않았습니다.',choices=[],reason='대용 시나리오 거절은 일반 확인·예산 변경으로 해제하지 않습니다.')
    return dict(prompt='요청한 '+', '.join(sorted(species))+'의 보일러 교체 전후 현장 계수는 미확보입니다. 별도 보조 시나리오로 CAPSS편람의 가정용 LNG기본계수(SOx·VOC·NH3)를 전후 똑같이 적용할 수 있습니다. 같은 인벤토리 가스 부피 기준과 세 물질의 추가 방지처리효율0을 가정하고, 같은 열서비스의 연료량 변화만 계산합니다. 실제 장치 성능·NH3 slip·현재 적격·대기농도·법적 준수의 확인 결과가 아닙니다. 이 가정의 보조 시나리오를 포함할까요?',
        choices=[CONFIRM],reason='일반 대용값 사용 동의와 세 물질의 전후 공통 계수 가정은 별도로 확인합니다.')
