from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from plugins.ai_moderation import config, is_moderated_group, store


@pytest.mark.parametrize("role", ["owner", "admin"])
async def test_group_staff_messages_are_not_moderated(role: str) -> None:
    event = SimpleNamespace(
        group_id=123,
        user_id=456,
        self_id=789,
        sender=SimpleNamespace(role=role),
    )

    assert await is_moderated_group(event) is False


async def test_group_member_messages_are_still_moderated(monkeypatch) -> None:
    event = SimpleNamespace(
        group_id=123,
        user_id=456,
        self_id=789,
        sender=SimpleNamespace(role="member"),
    )
    monkeypatch.setattr(config, "ai_moderation_group_whitelist", {123})
    monkeypatch.setattr(config, "ai_moderation_exempt_users", set())
    monkeypatch.setattr(store, "is_enabled", AsyncMock(return_value=True))

    assert await is_moderated_group(event) is True
