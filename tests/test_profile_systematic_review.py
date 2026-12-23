"""The systematic-review profile carries the Non-English exclusion and lints clean."""

from pathlib import Path

from paper_radar.config import lint, load_config

PROFILE = Path(__file__).resolve().parent.parent / "profiles" / "systematic-review.toml"


def test_non_english_exclusion_is_declared():
    config = load_config(PROFILE)
    matches = [c for c in config.screening.exclude if c.id == "non_english"]
    assert len(matches) == 1
    assert matches[0].label == "Non-English"
    assert matches[0].text == "The article is published in a language other than English"


def test_profile_lints_clean():
    assert lint(load_config(PROFILE)) == []
