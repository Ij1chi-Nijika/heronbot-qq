from plugins.ai_moderation import build_warning_message


def test_build_warning_message_with_image() -> None:
    message = build_warning_message(user_id=12345, count=3, mute_duration=61)

    assert [segment.type for segment in message] == ["at", "text", "image"]
    assert message[0].data["qq"] == "12345"
    assert "本次禁言时长：2分钟（当前第 3 次标记）" in message[1].data["text"]
    assert "maodie.jpg" in message[2].data["file"]


def test_warning_without_mute_shows_zero_minutes() -> None:
    message = build_warning_message(user_id=12345, count=1, mute_duration=None)

    assert "本次禁言时长：0分钟（当前第 1 次标记）" in message[1].data["text"]
