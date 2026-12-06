"""Score only matched forecast cases and keep missing answers separate."""

from math import fsum


def metrics(truth, predictions, keys, *, threshold=35):
    """Score one prediction series against the same cases used by every method."""
    pairs = [(truth[key]['observed'], predictions[key]) for key in keys]
    errors = [guess-actual for actual,guess in pairs]
    high = [(actual,guess) for actual,guess in pairs if actual>threshold]
    return dict(cases=len(pairs),mae=fsum(abs(value) for value in errors)/len(errors) if errors else None,
                bias=fsum(errors)/len(errors) if errors else None,high_days=len(high),
                high_missed=sum(guess<=threshold for _,guess in high),
                ordinary_false_alarms=sum(actual<=threshold<guess for actual,guess in pairs))


def assess(truth, methods, threshold):
    """Select common case IDs after identifying which methods actually replied."""
    answered = {name:sum(values.get(key) is not None for key in truth) for name,values in methods.items()}
    available = {name:values for name,values in methods.items() if answered[name]}
    keys = ([key for key,row in truth.items() if row['observed'] is not None
             and all(values.get(key) is not None for values in available.values())] if len(available)>1 else [])
    scores = {name:metrics(truth,values,keys,threshold=threshold) for name,values in available.items()} if keys else {}
    return dict(answered=answered,common=keys,scores=scores)
