from clicomap.assistant.conversation import respond
from portfolio_support import resources


FIRSTRUN = ('울산 울주군입니다. 집진 설비 설치 6개월 뒤에 충분한 효과가 나타난다고 봅니다. '
            '첫 3개월 발주하고 10월부터 설치하면 어느 해에 효과가 잡히나요?')


def ask(state, question):
    source = resources()
    source['regions'].append(dict(code='31710', name='울산광역시 울주군'))
    return respond(state, question, source, today='2026-11-12')


def test_installation_completion_and_stabilization_are_distinct_from_effect_onset():
    first = ask(None, FIRSTRUN)
    draft = first['fields']['pathway_draft']
    assert first['route'] == 'pathway' and draft['region'] == '31710'
    assert draft['effect_milestones'] == dict(installation_start=dict(year=None, month=10),
                                              target_delay_months=6, ordering_months=3)
    assert '다음 해 4월' in first['messages'][-1]['content']
    assert '완료되는 월' in first['clarification']['prompt']
    assert not draft['timing'] and 'start' not in draft and 'years' not in draft

    second = ask(first, '설치부터 안정화까지 2개월 추가로 걸립니다.')
    timing = second['fields']['pathway_draft']['effect_milestones']
    assert timing['stabilization_months'] == 2 and timing['target_delay_months'] == 6
    assert '다음 해 4월' in second['messages'][-1]['content']
    assert '다음 해 6월' in second['messages'][-1]['content']
    assert '포함되나요' in second['clarification']['prompt']

    third = ask(second, '안정화 2개월은 기존 6개월에 포함됩니다. 첫 설치 완료는 2027년 11월입니다.')
    draft = third['fields']['pathway_draft']
    assert '2028년 5월' in third['messages'][-1]['content']
    assert not third['clarification'] and not third['result']
    assert draft['effect_milestones']['installation_finish'] == dict(year=2027, month=11)
    assert not draft['timing'] and 'start' not in draft


def test_installation_kickoff_cannot_set_evaluation_window():
    first = ask(None, FIRSTRUN.replace('10월부터', '2027년 10월부터'))
    draft = first['fields']['pathway_draft']
    assert draft['effect_milestones']['installation_start'] == dict(year=2027, month=10)
    assert 'start' not in draft and '2028년 4월' in first['messages'][-1]['content']

    revised = ask(first, '2027년 12월에 첫 설치 완료로 바꿔 주세요.')
    assert '2028년 6월' in revised['messages'][-1]['content']
    assert revised['fields']['pathway_draft']['effect_milestones']['ordering_months'] == 3
