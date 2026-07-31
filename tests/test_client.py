from nonebot.adapters.onebot.v11 import Message, MessageSegment

from plugins.ai_moderation.client import build_model_content, parse_json_object


def test_parse_json_from_plain_or_fenced_response() -> None:
    expected = {"violated": False, "category": "正常", "reason": "无", "confidence": 1}
    assert parse_json_object('{"violated": false, "category": "正常", "reason": "无", "confidence": 1}') == expected
    assert parse_json_object('```json\n{"violated": false, "category": "正常", "reason": "无", "confidence": 1}\n```') == expected


def test_build_multimodal_content() -> None:
    message = Message(
        [
            MessageSegment.text("hello"),
            MessageSegment("image", {"url": "https://example.com/a.jpg"}),
        ]
    )

    content = build_model_content(message)

    assert isinstance(content, list)
    assert content[0]["type"] == "text"
    assert content[1]["image_url"]["url"] == "https://example.com/a.jpg"
