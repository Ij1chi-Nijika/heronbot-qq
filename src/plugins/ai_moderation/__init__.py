from __future__ import annotations

from pathlib import Path

from nonebot import get_driver, get_plugin_config, logger, on_message
from nonebot.adapters.onebot.v11 import Bot, GroupMessageEvent, Message, MessageSegment
from nonebot.plugin import PluginMetadata
from nonebot.rule import Rule

from .client import ModerationClient, ModerationError
from .config import Config, mute_duration_for, parse_mute_ladder
from .store import ViolationStore


__plugin_meta__ = PluginMetadata(
    name="AI 消息审查",
    description="审核白名单群消息，自动撤回、警告并阶梯禁言",
    usage="通过环境变量配置群白名单和 OpenAI 兼容接口",
    config=Config,
)

config = get_plugin_config(Config)
mute_ladder = parse_mute_ladder(config.ai_moderation_mute_ladder)
client = ModerationClient(config)
store = ViolationStore(
    config.ai_moderation_db_path, config.ai_moderation_violation_window_days
)
WARNING_IMAGE_PATH = Path(__file__).resolve().parents[3] / "res" / "maodie.jpg"


async def is_moderated_group(event: GroupMessageEvent) -> bool:
    return (
        event.group_id in config.ai_moderation_group_whitelist
        and event.user_id not in config.ai_moderation_exempt_users
        and event.user_id != event.self_id
        and await store.is_enabled(event.group_id)
    )


CONTROL_COMMANDS = {"!start", "!stop", "!status", "!deldata", "!help"}

HELP_MESSAGE = (
    "[Heron] Heron指令帮助：\n"
    "!help - 查看指令帮助\n"
    "!status - 查询当前群的检测状态（管理员）\n"
    "!start - 开启当前群的消息检测（管理员）\n"
    "!stop - 关闭当前群的消息检测（管理员）\n"
    "!deldata <QQ号> - 删除指定 QQ 在当前群的全部标记（管理员）"
)


async def is_control_command(event: GroupMessageEvent) -> bool:
    command_text = event.get_plaintext().strip().lower()
    return command_text in CONTROL_COMMANDS or command_text.startswith("!deldata ")


control = on_message(
    rule=Rule(is_control_command),
    priority=0,
    block=True,
)


moderator = on_message(
    rule=Rule(is_moderated_group),
    priority=1,
    block=False,
)


@get_driver().on_startup
async def initialize_store() -> None:
    await store.initialize()
    if not config.ai_moderation_group_whitelist:
        logger.warning("AI moderation is disabled: group whitelist is empty")
    if not config.ai_moderation_api_key:
        logger.warning("AI moderation API key is empty")


@control.handle()
async def handle_control_command(bot: Bot, event: GroupMessageEvent) -> None:
    command_text = event.get_plaintext().strip().lower()
    if command_text == "!help":
        await bot.send_group_msg(
            group_id=event.group_id,
            message=HELP_MESSAGE,
        )
        return

    if event.user_id not in config.ai_moderation_admin_users:
        await bot.send_group_msg(
            group_id=event.group_id,
            message="[Heron] 权限不足.",
        )
        return

    command, *arguments = command_text.split()
    in_whitelist = event.group_id in config.ai_moderation_group_whitelist
    if command == "!deldata":
        if len(arguments) != 1 or not arguments[0].isdigit():
            await bot.send_group_msg(
                group_id=event.group_id,
                message="[Heron] 指令格式错误，请使用：!deldata <QQ号>",
            )
            return

        user_id = int(arguments[0])
        deleted_count = await store.delete_user_violations(event.group_id, user_id)
        await bot.send_group_msg(
            group_id=event.group_id,
            message=(
                f"[Heron] 已删除 QQ {user_id} 在当前群的 {deleted_count} 条标记记录。"
                if deleted_count
                else f"[Heron] QQ {user_id} 在当前群没有标记记录。"
            ),
        )
        return

    if command == "!status":
        if not in_whitelist:
            status = "[Heron] 本群未启用."
        else:
            status = "已开启" if await store.is_enabled(event.group_id) else "已关闭"
        await bot.send_group_msg(
            group_id=event.group_id,
            message=f"[Heron] 检测进程：{status}.",
        )
        return

    if not in_whitelist:
        await bot.send_group_msg(
            group_id=event.group_id,
            message="[Heron] 当前群未加入审核白名单，无法使用该Bot.",
        )
        return

    enabled = command == "!start"
    await store.set_enabled(event.group_id, enabled)
    await bot.send_group_msg(
        group_id=event.group_id,
        message="[Heron] 检测进程已开启." if enabled else "[Heron] 检测进程已关闭.",
    )


@moderator.handle()
async def review_group_message(bot: Bot, event: GroupMessageEvent) -> None:
    try:
        decision = await client.review(event.get_message())
    except ModerationError:
        # Fail open: an unavailable AI service must not delete legitimate messages.
        logger.exception(
            "Failed to moderate message %s in group %s", event.message_id, event.group_id
        )
        return

    if not decision.violated:
        return

    try:
        await bot.delete_msg(message_id=event.message_id)
    except Exception:
        logger.exception("Failed to delete violating message %s", event.message_id)

    count = await store.add(
        group_id=event.group_id,
        user_id=event.user_id,
        category=decision.category[:50],
        reason=decision.reason[:200],
        message_id=event.message_id,
    )
    mute_duration = mute_duration_for(count, mute_ladder)
    mute_failed = False
    if mute_duration is not None:
        try:
            await bot.set_group_ban(
                group_id=event.group_id,
                user_id=event.user_id,
                duration=mute_duration,
            )
        except Exception:
            logger.exception("Failed to mute user %s", event.user_id)
            mute_failed = True

    warning_message = build_warning_message(
        user_id=event.user_id,
        count=count,
        mute_duration=mute_duration,
        mute_failed=mute_failed,
    )
    await bot.send_group_msg(
        group_id=event.group_id,
        message=warning_message,
    )


def build_warning_message(
    *, user_id: int, count: int, mute_duration: int | None, mute_failed: bool = False
) -> Message:
    mute_minutes = 0 if mute_duration is None else (mute_duration + 59) // 60
    text = (
        " 您的消息因命中安全策略已被撤回，若误判请联系管理员。\n"
        f"本次禁言时长：{mute_minutes}分钟（当前第 {count} 次标记）\n"
        "请注意：多次标记将导致禁言时间递增，严重者永久封禁，请勿尝试绕过检测或"
        "重新尝试发送撤回消息"
    )
    if mute_failed:
        text += "\n禁言执行失败，请管理员检查机器人权限。"

    message = Message([MessageSegment.at(user_id), MessageSegment.text(text)])
    if WARNING_IMAGE_PATH.is_file():
        message += MessageSegment.image(WARNING_IMAGE_PATH)
    else:
        logger.error("Warning image does not exist: %s", WARNING_IMAGE_PATH)
    return message
