import pytest
import units


def test_every_registry_entry_matches_its_named_function():
    for (src, dst), _ in units.REGISTRY.items():
        named = getattr(units, f"{src}_to_{dst}")
        assert units.convert(src, dst, 2.5) == pytest.approx(named(2.5))


def test_round_trip():
    assert units.convert("kpa", "psi", units.convert("psi", "kpa", 30)) == pytest.approx(30)
