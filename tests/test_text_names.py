"""Written names can have several spellings, but only one meaning."""


def test_folded_names():
    import pytest
    from engine.text.names import Names, fold

    assert fold("  Ｌake—/FOG_(ß).7 ") == "lake fog ss 7"
    assert Names({"a": ("Lake (Fog)", "lake_fog")}).get("Lake-Fog") == "a"
    with pytest.raises(ValueError):
        Names({"a": ("Lake (Fog)",), "lake_fog": ()})


def test_empty_alias_is_invalid():
    import pytest
    from engine.text.names import Names
    with pytest.raises(ValueError):
        Names({"ridge": ("---",)})
