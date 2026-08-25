from nonebot.adapters.onebot.v11 import Message, MessageSegment

import pytest

from plugins.ai_moderation import (
    extract_target_user_id,
    format_duration,
    parse_manual_mute_duration,
)


def test_extract_target_user_id() -> None:
    message = Message([MessageSegment.text("!mute "), MessageSegment.at(12345)])

    assert extract_target_user_id(message) == 12345


def test_extract_target_user_id_rejects_missing_or_multiple_targets() -> None:
    assert extract_target_user_id(Message("!mute 12345")) is None
    message = Message(
        [MessageSegment.text("!mute "), MessageSegment.at(1), MessageSegment.at(2)]
    )

    assert extract_target_user_id(message) is None


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("!mute 30", 1_800),
        ("!mute 90s", 90),
        ("!mute 2h", 7_200),
        ("!mute 1d", 86_400),
        ("!mute 30分钟", 1_800),
        ("!mute 2小时", 7_200),
    ],
)
def test_parse_manual_mute_duration(text: str, seconds: int) -> None:
    assert parse_manual_mute_duration(text) == seconds


@pytest.mark.parametrize(
    "text", ["!mute", "!mute zero", "!mute 0", "!mute 31d", "!mute 1h extra"]
)
def test_parse_manual_mute_duration_rejects_invalid_values(text: str) -> None:
    assert parse_manual_mute_duration(text) is None


def test_format_duration() -> None:
    assert format_duration(90) == "90 秒"
    assert format_duration(1_800) == "30 分钟"
    assert format_duration(7_200) == "2 小时"
    assert format_duration(86_400) == "1 天"
