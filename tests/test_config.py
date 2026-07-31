import pytest

from plugins.ai_moderation.config import mute_duration_for, parse_mute_ladder


def test_parse_and_apply_mute_ladder() -> None:
    ladder = parse_mute_ladder("8:3600, 3:60,5:600")

    assert ladder == [(3, 60), (5, 600), (8, 3600)]
    assert mute_duration_for(2, ladder) is None
    assert mute_duration_for(3, ladder) == 60
    assert mute_duration_for(6, ladder) == 600
    assert mute_duration_for(10, ladder) == 3600


@pytest.mark.parametrize("value", ["", "abc", "3:0", "3:60,3:600"])
def test_invalid_mute_ladder(value: str) -> None:
    with pytest.raises(ValueError):
        parse_mute_ladder(value)
