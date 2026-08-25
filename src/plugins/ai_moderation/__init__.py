from __future__ import annotations

import re
from pathlib import Path

from nonebot import get_driver, get_plugin_config, logger, on_message, on_notice, on_request
from nonebot.adapters.onebot.v11 import (
    Bot,
    GroupIncreaseNoticeEvent,
    GroupMessageEvent,
    GroupRequestEvent,
    Message,
    MessageSegment,
)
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
        event.sender.role not in {"owner", "admin"}
        and event.group_id in config.ai_moderation_group_whitelist
        and event.user_id not in config.ai_moderation_exempt_users
        and event.user_id != event.self_id
        and await store.is_enabled(event.group_id)
    )


CONTROL_COMMANDS = {
    "!start",
    "!stop",
    "!status",
    "!deldata",
    "!help",
    "!mute",
    "!ban",
    "!block",
    "!unblock",
}

HELP_MESSAGE = (
    "Heron Helper：\n"
    ">------------------------------<\n"
    "!help - 查看指令帮助\n"
    "!status - 查询当前群的检测状态（管理员）\n"
    "!start - 开启当前群的消息检测（管理员）\n"
    "!stop - 关闭当前群的消息检测（管理员）\n"
    "!deldata <QQ号> - 删除指定 QQ 在当前群的全部标记（管理员）\n"
    "!mute @某人 <时长> - 手动禁言，如 30、90s、2h、1d（管理员）\n"
    "!ban @某人 - 将成员踢出群（管理员）\n"
    "!block @某人 - 加入黑名单并踢出群（管理员）\n"
    "!unblock <QQ号> - 移出黑名单（管理员）\n"
    ">------------------------------<\n"
    "Powered by HeronStudio.Std"
)


async def is_control_command(event: GroupMessageEvent) -> bool:
    command_text = event.get_plaintext().strip().lower()
    if not command_text:
        return False
    return command_text.split(maxsplit=1)[0] in CONTROL_COMMANDS


async def is_blocked_join_request(event: GroupRequestEvent) -> bool:
    return (
        event.group_id in config.ai_moderation_group_whitelist
        and await store.is_blocked(event.group_id, event.user_id)
    )


async def is_blocked_group_increase(event: GroupIncreaseNoticeEvent) -> bool:
    return (
        event.group_id in config.ai_moderation_group_whitelist
        and await store.is_blocked(event.group_id, event.user_id)
    )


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

blocked_request = on_request(
    rule=Rule(is_blocked_join_request),
    priority=0,
    block=True,
)

blocked_increase = on_notice(
    rule=Rule(is_blocked_group_increase),
    priority=0,
    block=True,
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
        pass
        # await bot.send_group_msg(
        #     group_id=event.group_id,
        #     message="[Heron] 权限不足.",
        # )
        return

    command, *arguments = command_text.split()
    in_whitelist = event.group_id in config.ai_moderation_group_whitelist

    if command in {"!mute", "!ban", "!block", "!unblock"}:
        if not in_whitelist:
            await bot.send_group_msg(
                group_id=event.group_id,
                message="[Heron] 当前群未加入审核白名单，无法使用该Bot.",
            )
            return
        target_user_id = extract_target_user_id(event.get_message())
        if target_user_id is None:
            await bot.send_group_msg(
                group_id=event.group_id,
                message=f"[Heron] 指令格式错误，请使用：{command} @某人",
            )
            return
        mute_duration = None
        if command == "!mute":
            mute_duration = parse_manual_mute_duration(command_text)
            if mute_duration is None:
                await bot.send_group_msg(
                    group_id=event.group_id,
                    message=(
                        "[Heron] 指令格式错误，请使用：!mute @某人 <时长>"
                    ),
                )
                return
        await handle_manual_moderation_command(
            bot=bot,
            event=event,
            command=command,
            target_user_id=target_user_id,
            mute_duration=mute_duration,
        )
        return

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
            status = "[Heron] 本群未在使用名单之内"
        else:
            status = "Toggled" if await store.is_enabled(event.group_id) else "Disabled"
        await bot.send_group_msg(
            group_id=event.group_id,
            message=(
                f"Status: \n当前检测进程状态：{status}\n"
                f"当前使用模型: {config.ai_moderation_model}\n"
            ),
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


def extract_target_user_id(message: Message) -> int | None:
    targets: list[int] = []
    for segment in message:
        if segment.type != "at":
            continue
        qq = str(segment.data.get("qq", ""))
        if qq.isdigit():
            targets.append(int(qq))
    return targets[0] if len(targets) == 1 else None


def parse_manual_mute_duration(command_text: str) -> int | None:
    parts = command_text.split()
    if len(parts) != 2 or parts[0] != "!mute":
        return None
    match = re.fullmatch(r"(\d+)(s|m|h|d|秒|分钟|小时|天)?", parts[1])
    if match is None:
        return None
    value = int(match.group(1))
    unit = match.group(2) or "m"
    multiplier = {
        "s": 1,
        "秒": 1,
        "m": 60,
        "分钟": 60,
        "h": 3_600,
        "小时": 3_600,
        "d": 86_400,
        "天": 86_400,
    }[unit]
    duration = value * multiplier
    return duration if 1 <= duration <= 2_592_000 else None


def format_duration(duration: int) -> str:
    if duration % 86_400 == 0:
        return f"{duration // 86_400} 天"
    if duration % 3_600 == 0:
        return f"{duration // 3_600} 小时"
    if duration % 60 == 0:
        return f"{duration // 60} 分钟"
    return f"{duration} 秒"


async def handle_manual_moderation_command(
    *,
    bot: Bot,
    event: GroupMessageEvent,
    command: str,
    target_user_id: int,
    mute_duration: int | None = None,
) -> None:
    if target_user_id == event.self_id:
        await bot.send_group_msg(
            group_id=event.group_id,
            message="[Heron] 不能对机器人自身执行此操作。",
        )
        return

    if command == "!mute":
        if mute_duration is None:
            raise ValueError("mute_duration is required for !mute")
        try:
            await bot.set_group_ban(
                group_id=event.group_id,
                user_id=target_user_id,
                duration=mute_duration,
            )
        except Exception:
            logger.exception("Failed to manually mute user %s", target_user_id)
            message = "[Heron] 禁言失败，请检查机器人权限和目标成员身份。"
        else:
            message = (
                f"[Heron] 已禁言 QQ {target_user_id} {format_duration(mute_duration)}。"
            )
    elif command == "!ban":
        try:
            await bot.set_group_kick(
                group_id=event.group_id,
                user_id=target_user_id,
                reject_add_request=False,
            )
        except Exception:
            logger.exception("Failed to kick user %s", target_user_id)
            message = "[Heron] 踢出失败，请检查机器人权限和目标成员身份。"
        else:
            message = f"[Heron] 已将 QQ {target_user_id} 踢出当前群。"
    elif command == "!block":
        await store.block_user(event.group_id, target_user_id)
        try:
            await bot.set_group_kick(
                group_id=event.group_id,
                user_id=target_user_id,
                reject_add_request=True,
            )
        except Exception:
            logger.exception("Failed to kick blocked user %s", target_user_id)
            message = (
                f"[Heron] 已将 QQ {target_user_id} 加入黑名单，但踢出失败；"
                "后续入群仍会被拦截。"
            )
        else:
            message = f"[Heron] 已将 QQ {target_user_id} 加入黑名单并踢出当前群。"
    else:
        removed = await store.unblock_user(event.group_id, target_user_id)
        message = (
            f"[Heron] 已将 QQ {target_user_id} 移出黑名单。"
            if removed
            else f"[Heron] QQ {target_user_id} 不在当前群黑名单中。"
        )

    await bot.send_group_msg(group_id=event.group_id, message=message)


@blocked_request.handle()
async def reject_blocked_join(bot: Bot, event: GroupRequestEvent) -> None:
    try:
        await bot.set_group_add_request(
            flag=event.flag,
            sub_type=event.sub_type,
            approve=False,
            message="试图进入本群，但是被拦截了, 原因: blocked user are not allowed to join the group",
            reason="试图进入本群，但是被拦截了, 原因: blocked user are not allowed to join the group",
        )
    except Exception:
        logger.exception(
            "Failed to reject blocked user %s joining group %s",
            event.user_id,
            event.group_id,
        )
    await bot.send_group_msg(group_id=event.group_id, message=message)

@blocked_increase.handle()
async def kick_blocked_join(bot: Bot, event: GroupIncreaseNoticeEvent) -> None:
    try:
        await bot.set_group_kick(
            group_id=event.group_id,
            user_id=event.user_id,
            reject_add_request=True,
        )
    except Exception:
        logger.exception(
            "Failed to remove blocked user %s from group %s",
            event.user_id,
            event.group_id,
        )


@moderator.handle()
async def review_group_message(bot: Bot, event: GroupMessageEvent) -> None:
    try:
        decision = await client.review(event.get_message())
    except ModerationError:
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
