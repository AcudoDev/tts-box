from app.dates import model_date, set_added


def test_release_date_wins_over_added_date():
    set_added("cartesia", "sonic-3.6", 1798243200)
    assert model_date("cartesia", "sonic-3.6") == {"day": "2026-08-27", "kind": "released"}


def test_added_date_is_labelled_and_can_be_unknown():
    set_added("test-prov", "m", 1791331200)
    assert model_date("test-prov", "m") == {"day": "2026-10-07", "kind": "added"}
    set_added("test-prov", "m", None)
    assert model_date("test-prov", "m") is None
