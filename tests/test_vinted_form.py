from vinted_publisher.vinted_form import (
    category_queries,
    clean_size,
    condition_pattern,
    preflight_errors,
    resolve_colors,
    resolve_options,
    score_category,
    size_candidates,
)

PALETTE = ["Nero", "Bianco", "Grigio", "Blu", "Azzurro", "Blu marino", "Beige", "Panna", "Bordeaux", "Rosso", "Multicolore"]


def test_condition_mapping():
    assert condition_pattern("Ottime condizioni").match("Ottime")
    assert condition_pattern("Nuovo con cartellino").match("Nuovo con cartellino")
    assert condition_pattern("Nuovo senza cartellino").match("Nuovo senza cartellino")
    assert not condition_pattern("Nuovo senza cartellino").match("Nuovo con cartellino")
    assert condition_pattern("Buone condizioni").match("Buone")
    assert condition_pattern("Discrete condizioni").match("Discrete")
    assert condition_pattern("") is None


def test_colors():
    assert resolve_colors("celeste", PALETTE) == ["Azzurro"]
    assert resolve_colors("Blu navy e bianco", PALETTE) == ["Blu marino", "Bianco"]
    assert resolve_colors("crema", PALETTE) == ["Panna"]
    assert resolve_colors("bordò", PALETTE) == ["Bordeaux"]
    assert resolve_colors("NERO", PALETTE) == ["Nero"]
    assert resolve_colors("verde petrolio scuro", ["Nero"]) == []


def test_materials():
    assert resolve_options("100% cotone", ["Cotone", "Lana", "Poliestere"]) == ["Cotone"]
    assert resolve_options("cotone, poliestere", ["Cotone", "Lana", "Poliestere"]) == ["Cotone", "Poliestere"]


def test_sizes():
    assert clean_size("Taglia L") == "L"
    assert size_candidates("M / IT 42 / EU 38")[:2] == ["M / IT 42 / EU 38", "M"]
    assert "43" in size_candidates("EU 43")
    assert size_candidates("") == []


def test_category_scoring_prefers_gender_and_leaf():
    path = ["Uomo", "Abbigliamento", "Magliette", "T-shirt"]
    men = score_category("Uomo > Abbigliamento > Magliette e t-shirt > T-shirt", path, "Uomo")
    women = score_category("Donna > Abbigliamento > Magliette e top > T-shirt", path, "Uomo")
    other = score_category("Uomo > Scarpe > Sneakers", path, "Uomo")
    assert men > women and men > other
    assert category_queries(path, "T-shirt Stone Island")[0] == "T-shirt"


def test_preflight():
    ok = preflight_errors(title="T-shirt Stone Island", description="Bella maglia", category_path=["Uomo"],
                          condition="Ottime condizioni", price=85, photo_count=5)
    assert ok == []
    bad = preflight_errors(title="", description="", category_path=[], condition="", price=0, photo_count=0)
    assert len(bad) == 6
