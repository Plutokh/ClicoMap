"""Merge policy inputs and withhold values tied to a changed basis."""


def merge_inputs(previous, updates, dependents):
    """Keep independent values and dependents explicitly supplied in this edit."""
    changed = {key for key, value in updates.items() if key not in previous or previous[key] != value}
    withheld = set()
    while changed:
        for key in dependents.get(changed.pop(), ()):
            if key in previous and key not in updates and key not in withheld:
                withheld.add(key)
                changed.add(key)
    return {**{key: value for key, value in previous.items() if key not in withheld}, **updates}
