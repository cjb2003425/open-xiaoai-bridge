"""通过 TypeSafe Jev 对候选意图分类。"""

import aiohttp

from core.utils.base import get_env
from core.utils.logger import logger

_ENDPOINT = "https://api.typesafe.ai/v1/systemone"
_TIMEOUT = aiohttp.ClientTimeout(total=2.5)
_MIN_PROBABILITY = 0.85


async def classify(text: str, criteria: dict[str, str]) -> str | None:
    key = get_env("TYPESAFE_API_KEY", "").strip()
    if not key:
        return None
    payload = {
        "model": get_env("TYPESAFE_JEV_MODEL", "jev-latest").strip() or "jev-latest",
        "state": text,
        "questions": {
            "intent": {
                "type": "choice",
                "instructions": "判断用户这句话是否明确请求一项支持的操作。"
                "否定、讨论、转述、多个操作或意图不明时，选择 other。",
                "criteria": {**criteria, "other": "普通聊天、讨论、歧义或不受支持的请求"},
            },
        },
    }
    try:
        async with aiohttp.ClientSession(timeout=_TIMEOUT) as session:
            async with session.post(
                _ENDPOINT, json=payload, headers={"Authorization": f"Bearer {key}"}, allow_redirects=False,
            ) as response:
                if response.status != 200:
                    logger.warning(f"Jev 请求失败，HTTP {response.status}", module="Jev")
                    return None
                answer = (await response.json())["answers"]["intent"]
                choice = answer["choice"]
                probability = answer["probabilities"][choice]
                if answer["type"] == "choice" and choice in criteria and type(probability) in (int, float):
                    if _MIN_PROBABILITY <= probability <= 1:
                        return choice
    except (aiohttp.ClientError, TimeoutError, ValueError, TypeError, KeyError) as exc:
        logger.debug(f"Jev 未返回可用结果，{type(exc).__name__}", module="Jev")
    return None
