"""Keep a result tied to the turn that originally calculated it."""


def result_revision(state):
    return state.get('result_revision',state['revision'])


def archive_result(state):
    """Store the current calculation once and keep any suspended policy available."""
    result=state.get('result')
    revision=state.pop('result_revision',state['revision'])
    if result is None:return
    history=[entry for entry in state.get('history',[]) if entry['revision']!=revision]
    history.append(dict(revision=revision,result=result))
    pinned=state.get('forecast_policy',{}).get('result_revision')
    retained_policy=next((entry for entry in history[:-10] if entry['revision']==pinned),None)
    state['history']=[retained_policy,*history[-9:]] if retained_policy else history[-10:]
