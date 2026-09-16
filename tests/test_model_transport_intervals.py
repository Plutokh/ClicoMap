from copy import deepcopy

from clicomap.pipeline import model_transport_intervals as mc


def row(coverage=.97, high=.75, width=28., score=40., rmse=8.):
    return {'point':{'rmse':rmse,'mae':rmse/2},'high_point':{'bias':-10.},
        'intervals':{'95':{'overall':{'coverage':coverage,'mean_width':width,'mean_interval_score':score},
                          'high_pm':{'coverage':high},'seasons':{'winter':{'coverage':coverage}}}}}


def test_combined_model_must_protect_high_coverage_and_seasons():
    controls = {'2023':{'cutoff_control':row()},'2024':{'cutoff_control':row()}}
    candidates = {'cams_cqr':row(.95,.8,20.,30.,6.), 'cams_cqr_season_risk':row(.95,.81,20.,29.,6.)}
    folds = {'2023':deepcopy(candidates),'2024':deepcopy(candidates)}
    assert mc.choose(folds, controls)['selected'] == 'cams_cqr_season_risk'
    folds['2024']['cams_cqr_season_risk']['intervals']['95']['seasons']['winter']['coverage'] = .90
    assert mc.choose(folds, controls)['selected'] == 'cams_cqr'
    folds['2023']['cams_cqr']['intervals']['95']['high_pm']['coverage'] = .70
    assert mc.choose(folds, controls)['selected'] == 'cutoff_control'
