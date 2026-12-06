from itertools import permutations

from clicomap.assistant.input_dependencies import merge_inputs


PREVIOUS = {"activity": 30, "measurement": 100_000, "period": "year", "budget": 20_000_000}
DEPENDENTS = {"activity": ("measurement",), "measurement": ("period",)}


def test_equivalent_and_unrelated_updates_preserve_confirmed_inputs():
    assert merge_inputs(PREVIOUS, {"measurement": 100_000.0}, DEPENDENTS) == PREVIOUS
    assert merge_inputs(PREVIOUS, {"budget": 1}, DEPENDENTS) == {**PREVIOUS, "budget": 1}


def test_an_actual_change_removes_only_dependent_values():
    assert merge_inputs(PREVIOUS, {"activity": 20}, DEPENDENTS) == {
        "activity": 20, "budget": 20_000_000,
    }
    assert PREVIOUS["measurement"] == 100_000 and PREVIOUS["period"] == "year"


def test_explicit_same_turn_values_and_zero_are_preserved_in_any_order():
    updates = {"activity": 20, "measurement": 0, "period": "month"}
    for items in permutations(updates.items()):
        assert merge_inputs(PREVIOUS, dict(items), DEPENDENTS) == {**PREVIOUS, **updates}
    assert merge_inputs(PREVIOUS, {"activity": 20, "measurement": 100_000}, DEPENDENTS) == {
        **PREVIOUS, "activity": 20,
    }


def test_newly_entered_basis_invalidates_a_dependent_without_discarding_an_explicit_basis():
    assert merge_inputs({"period": "year"}, {"measurement": 100_000},
                        {**DEPENDENTS, "period": ("measurement",)}) == {"measurement": 100_000}
