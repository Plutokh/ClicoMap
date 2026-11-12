from hashlib import sha256

import pytest

from scripts.research.prepare_llm_policy_benchmark import _json, compare, prepare


def test_benchmark_blinds_answers_and_scores_only_matched_replies():
    prompt, truth = prepare()
    assert len(prompt['cases']) == len(truth['cases']) == 24
    assert all(set(row) == {'case_id', 'pm25'} and len(row['pm25']) == 96 for row in prompt['cases'])
    digest = sha256(_json(prompt)).hexdigest()
    responses = dict.fromkeys(truth['cases'])
    responses['PM-01'] = 30
    receipt = dict(model='contract test', prompt_sha256=digest, predictions=responses)
    result = compare(truth, digest, {'contract_fixture': receipt})
    assert result['matched_cases'] == 1
    assert result['results']['timestral_pm']['answered'] == 24
    assert result['results']['contract_fixture']['answered'] == 1
    with pytest.raises(ValueError, match='exact prompt'):
        compare(truth, digest, {'contract_fixture': {**receipt, 'prompt_sha256': 'other'}})
