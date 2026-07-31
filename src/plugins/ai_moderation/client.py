from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx
from nonebot.adapters.onebot.v11 import Message

from .config import Config
from .models import ModerationDecision


class ModerationError(RuntimeError):
    pass


class ModerationClient:
    def __init__(self, config: Config) -> None:
        self.config = config
        self._semaphore = asyncio.Semaphore(config.ai_moderation_max_concurrency)

    async def review(self, message: Message) -> ModerationDecision:
        content = build_model_content(message)
        payload = {
            "model": self.config.ai_moderation_model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": self.config.ai_moderation_system_prompt},
                {"role": "user", "content": content},
            ],
        }
        if self.config.ai_moderation_json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json"}
        if self.config.ai_moderation_api_key:
            headers["Authorization"] = f"Bearer {self.config.ai_moderation_api_key}"

        try:
            async with self._semaphore:
                async with httpx.AsyncClient(
                    timeout=self.config.ai_moderation_timeout
                ) as client:
                    response = await client.post(
                        f"{self.config.ai_moderation_api_base}/chat/completions",
                        headers=headers,
                        json=payload,
                    )
            response.raise_for_status()
            body = response.json()
            raw = body["choices"][0]["message"]["content"]
            return ModerationDecision.model_validate(parse_json_object(raw))
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise ModerationError(f"AI moderation request failed: {exc}") from exc


def build_model_content(message: Message) -> str | list[dict[str, Any]]:
    text_parts: list[str] = []
    image_urls: list[str] = []
    for segment in message:
        data = segment.data
        if segment.type == "text":
            text_parts.append(str(data.get("text", "")))
        elif segment.type == "image":
            url = data.get("url")
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                image_urls.append(url)
            text_parts.append("[图片]")
        elif segment.type == "at":
            text_parts.append(f"[提及 {data.get('qq', '未知用户')}]")
        elif segment.type == "face":
            text_parts.append(f"[表情 {data.get('id', '')}]")
        elif segment.type == "reply":
            text_parts.append("[回复消息]")
        else:
            text_parts.append(f"[{segment.type}消息]")

    text = "".join(text_parts).strip()[:8000] or "[无文本消息]"
    prompt = f"请审核以下QQ群消息：\n{text}"
    if not image_urls:
        return prompt

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    content.extend(
        {"type": "image_url", "image_url": {"url": url}} for url in image_urls[:4]
    )
    return content


def parse_json_object(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if not match:
            raise ValueError("model did not return a JSON object") from None
        value = json.loads(match.group(0))
    if not isinstance(value, dict):
        raise ValueError("model response is not a JSON object")
    return value
