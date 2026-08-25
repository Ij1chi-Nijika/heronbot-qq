from datetime import datetime, timedelta, timezone

import pytest

from plugins.ai_moderation.store import ViolationStore


@pytest.mark.asyncio
async def test_count_only_in_window(tmp_path) -> None:
    store = ViolationStore(tmp_path / "moderation.db", window_days=7)
    await store.initialize()
    now = datetime.now(timezone.utc)

    old_count = await store.add(
        group_id=1,
        user_id=2,
        category="test",
        reason="test",
        message_id=10,
        now=now - timedelta(days=8),
    )
    current_count = await store.add(
        group_id=1,
        user_id=2,
        category="test",
        reason="test",
        message_id=11,
        now=now,
    )

    assert old_count == 1
    assert current_count == 1


@pytest.mark.asyncio
async def test_group_enabled_state_is_persistent(tmp_path) -> None:
    db_path = tmp_path / "moderation.db"
    store = ViolationStore(db_path, window_days=7)
    await store.initialize()

    assert await store.is_enabled(100) is True
    await store.set_enabled(100, False)
    assert await store.is_enabled(100) is False

    reloaded_store = ViolationStore(db_path, window_days=7)
    await reloaded_store.initialize()
    assert await reloaded_store.is_enabled(100) is False


@pytest.mark.asyncio
async def test_delete_user_violations_only_affects_target_in_group(tmp_path) -> None:
    store = ViolationStore(tmp_path / "moderation.db", window_days=7)
    await store.initialize()

    records = ((1, 2, 10), (1, 2, 11), (1, 3, 12), (2, 2, 13))
    for group_id, user_id, message_id in records:
        await store.add(
            group_id=group_id,
            user_id=user_id,
            category="test",
            reason="test",
            message_id=message_id,
        )

    assert await store.delete_user_violations(1, 2) == 2
    assert await store.delete_user_violations(1, 2) == 0
    assert await store.delete_user_violations(1, 3) == 1
    assert await store.delete_user_violations(2, 2) == 1


@pytest.mark.asyncio
async def test_blocked_users_are_persistent_and_scoped_by_group(tmp_path) -> None:
    db_path = tmp_path / "moderation.db"
    store = ViolationStore(db_path, window_days=7)
    await store.initialize()

    assert await store.block_user(1, 2) is True
    assert await store.block_user(1, 2) is False
    assert await store.is_blocked(1, 2) is True
    assert await store.is_blocked(2, 2) is False

    reloaded_store = ViolationStore(db_path, window_days=7)
    await reloaded_store.initialize()
    assert await reloaded_store.is_blocked(1, 2) is True
    assert await reloaded_store.unblock_user(1, 2) is True
    assert await reloaded_store.unblock_user(1, 2) is False
    assert await reloaded_store.is_blocked(1, 2) is False
