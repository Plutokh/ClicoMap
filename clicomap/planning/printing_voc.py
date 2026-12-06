"""Compare independent printing materials and pair compatible air measurements."""

from math import isfinite

from .voc import convert_quantity, material_rows


KIND = 'printing_voc'
MATERIALS = {'ink':'잉크','cleaner':'세정제'}
SIDES = {'base':'기준','policy':'대안'}
LABELS = dict(quantity='사용량',content='VOC 함유량',density='제품 밀도',
              airborne='공기방출분율',observed='공기방출 실측량')


def label(key):
    material,side,field=key.split('_',2)
    return f'{MATERIALS[material]} {SIDES[side]} {LABELS[field]}'


def assess(fields):
    segments=[]
    detail={}
    for material,name in MATERIALS.items():
        prefix=f'{material}_'
        scenario=dict(label=name,evidence='가정',note='명시한 기준·대안 물질과 같은 평가 경계의 입력')
        detail[material]=dict(raw={},observed={})
        delta=fields.get(prefix+'delta')
        base_unit=fields.get(prefix+'base_quantity_unit')
        base=fields.get(prefix+'base_quantity')
        if delta is not None and base is not None:
            if base_unit!=fields[prefix+'delta_unit']:
                raise ValueError(f'{name} 기준 사용량과 증감량의 단위를 맞춰 주세요.')
            changed=base+delta
            if not 0<=changed<=1e12:
                raise ValueError(f'{name} 대안 사용량이 허용 범위를 벗어납니다.')
        else:
            changed=None
        for side in SIDES:
            p=prefix+side+'_'
            content=fields.get(p+'content')
            content_unit=fields.get(p+'content_unit')
            quantity=fields.get(p+'quantity')
            quantity_unit=fields.get(p+'quantity_unit')
            density=fields.get(p+'density')
            if side=='policy' and changed is not None:
                if quantity is not None and (quantity_unit!=base_unit or abs(quantity-changed)>1e-8):
                    raise ValueError(f'{name} 대안 사용량과 사용량 증감이 서로 맞는지 확인해 주세요.')
                quantity,quantity_unit=changed,base_unit
            basis='volume' if content_unit=='g/L' or content is None and quantity_unit=='L' else 'mass'
            aligned_unit='L' if basis=='volume' else 'kg'
            converted=quantity
            if quantity is not None and quantity_unit!=aligned_unit:
                converted=convert_quantity(quantity,quantity_unit,density) if density is not None else None
            retained=dict(quantity=quantity,unit=quantity_unit,density=density,content=content,content_unit=content_unit,
                          converted=converted,aligned_unit=aligned_unit,derived_delta=delta if side=='policy' and changed is not None else None,
                          baseline_quantity=base if side=='policy' and changed is not None else None)
            detail[material]['raw'][side]=retained
            detail[material]['observed'][side]=fields.get(p+'observed')
            for key,value in dict(basis=basis,quantity=converted,content=content,airborne_pct=fields.get(p+'airborne')).items():
                scenario[side+'_'+key]=value
        segments.append(scenario)
    rows=material_rows(segments)
    for material,row in zip(MATERIALS,rows,strict=True):
        details=detail[material]
        details.update(balance=row)
        obs=details['observed']
        matched=fields.get(material+'_same_observation') or fields.get('same_observation')
        details['observed_change']=obs['base']-obs['policy'] if matched and None not in obs.values() else None
        details['conflict']=[side for side in SIDES if obs[side] is not None and row[side]['contained_voc_kg'] is not None
                             and obs[side]>row[side]['contained_voc_kg']+1e-8]
    total={}
    for key in ('contained_voc_change_kg','air_voc_change_kg','observed_change'):
        values=[(None if d['conflict'] else d[key]) if key=='observed_change' else d['balance'][key] for d in detail.values()]
        total[key]=sum(values) if None not in values else None
    return dict(materials=detail,total=total)


def checked(field,value,unit=''):
    if type(value) not in (int,float) or not isfinite(value):
        raise ValueError('수치와 단위를 확인해 주세요.')
    upper=100 if field in ('density','airborne') or field=='content' and unit=='%' else 1e12
    if not (-1e12 if field=='delta' else 0)<=value<=upper or field=='density' and value<=0:
        raise ValueError('사용량·함유량은 0 이상, 분율은 0~100%, 밀도는 양수로 입력해 주세요.')
    return value
