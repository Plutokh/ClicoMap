"""A bounded research response curve; kept separate from production policy estimates."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import numpy as np


@dataclass(frozen=True)
class RegionalResponseCurve:
    bundle: dict

    @classmethod
    def load(cls, path: str | Path) -> 'RegionalResponseCurve':
        return cls(json.loads(Path(path).read_text(encoding='utf-8')))

    def __post_init__(self):
        b=self.bundle
        if b.get('schema_version')!='regional_response_curve_research_v1':
            raise ValueError('Unsupported response bundle schema')
        rates=np.asarray(b['construction_reductions'],dtype=float)
        values=np.asarray(b['delta_ug_m3'],dtype=float)
        ids=b['receptor_ids']
        if (rates.ndim!=1 or len(rates)<2 or rates[0]!=0 or
            not np.isfinite(rates).all() or not (np.diff(rates)>0).all() or
            rates[-1]>1 or len(set(ids))!=len(ids) or not ids or
            len(b['receptor_names'])!=len(ids) or
            values.shape!=(len(ids),len(rates)) or not np.isfinite(values).all() or
            not np.allclose(values[:,0],0,rtol=0,atol=1e-12)):
            raise ValueError('Invalid reduction knots, receptor keys or response matrix')
        if b.get('production_enabled') is not False:
            raise ValueError('This adapter only accepts research bundles')
        if b.get('validation',{}).get('interpolation_targets_passed') is not True:
            raise ValueError('Interpolation check has not passed')
        errors=b['validation']['max_abs_error_by_receptor_ug_m3']
        if set(errors)!=set(ids) or any(not np.isfinite(e) or e<0 for e in errors.values()):
            raise ValueError('Invalid held-out errors for the receptor set')
        coverage=b['coverage_fraction_by_receptor']
        if set(coverage)!=set(ids) or any(not np.isfinite(c) or not .9999<=c<=1 for c in coverage.values()):
            raise ValueError('Missing or insufficient receptor coverage')

    def compare(self, reference: float, alternative: float, *,
                source_region_id: str='44', source_sector: str='Industry',
                pollutant_mode: str='source_model_sector_bundle',
                period: str='source_model_representative_four_months') -> dict:
        """G(alternative)-G(reference), never G(alternative-reference).

        Fractions are relative to the source model inventory, not current CAPSS
        tonnes or a control efficiency for an individual facility.
        """
        b=self.bundle
        actual=(source_region_id,source_sector,pollutant_mode,period)
        expected=tuple(b[k] for k in ['source_region_id','source_sector','pollutant_mode','period'])
        if actual!=expected:raise ValueError('Region, sector, species or period outside this bundle')
        rates=np.asarray(b['construction_reductions'],dtype=float)
        pair=np.asarray([reference,alternative],dtype=float)
        if not np.isfinite(pair).all() or np.any(pair<rates[0]) or np.any(pair>rates[-1]):
            raise ValueError('Reduction outside the supported interval; extrapolation is disabled')
        curves=np.asarray(b['delta_ug_m3'],dtype=float)
        base=np.asarray([np.interp(reference,rates,y) for y in curves])
        alt=np.asarray([np.interp(alternative,rates,y) for y in curves])
        difference=alt-base
        errors=b['validation']['max_abs_error_by_receptor_ug_m3']
        rows=[]
        for i,rid in enumerate(b['receptor_ids']):
            check_error=float(errors[rid])
            guard=max(b['decision_difference_ug_m3'],2*check_error)
            rows.append(dict(receptor_id=rid,receptor_name=b['receptor_names'][i],
                covered_area_fraction=float(b['coverage_fraction_by_receptor'][rid]),
                spatial_aggregation='covered_boundary_area_weighted_mean',
                delta_ug_m3=float(difference[i]),
                reference_delta_from_inventory_ug_m3=float(base[i]),
                alternative_delta_from_inventory_ug_m3=float(alt[i]),
                max_heldout_interpolation_error_ug_m3=check_error,
                decision_difference_guard_ug_m3=guard,
                difference_exceeds_design_guard=bool(abs(difference[i])>=guard)))
        return dict(bundle_id=b['bundle_id'],source_region_id=source_region_id,
            source_sector=source_sector,pollutant_mode=pollutant_mode,period=period,
            reference_reduction=reference,alternative_reduction=alternative,
            concentration_unit='ug_m3',sign='alternative_minus_reference',
            results=rows,production_enabled=False,causal_effect_validated=False,
            validation_reference='same public LassoCMAQ emulator, held-out reduction scenarios',
            confidence_interval=None,conditions=b['conditions'])
