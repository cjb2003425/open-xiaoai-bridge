"""使用本地字符 n-gram 模型为语音文本提供意图候选。"""

from collections import Counter
from functools import cache
import json
import math
from pathlib import Path
import re

from core.utils.logger import logger

_MODEL = Path(__file__).resolve().parent.parent / "assets" / "weather_intent_weights.json"
_MIN_WEATHER_SCORE = 0.75


@cache
def _weights() -> dict | None:
    try:
        model = json.loads(_MODEL.read_text(encoding="utf-8"))
        if isinstance(model.get("bias"), (int, float)) and isinstance(model.get("weights"), dict):
            return model
    except (OSError, ValueError, AttributeError):
        pass
    logger.warning("本地天气分类器权重无法读取", module="IntentRouter")
    return None


def weather_score(text: str) -> float:
    model = _weights()
    if model is None:
        return 0.0
    text = re.sub(r"[\W_]+", "", text.lower())
    counts = Counter(text[i:i + n] for n in (1, 2, 3) for i in range(len(text) - n + 1))
    weighted = model["weights"]
    norm_sq = 0.0
    product = 0.0
    for token, count in counts.items():
        if token in weighted:
            idf, coefficient = weighted[token]
            value = count * idf
            norm_sq += value * value
            product += value * coefficient
    if not norm_sq:
        return 0.0
    logit = model["bias"] + product / math.sqrt(norm_sq)
    return 1 / (1 + math.exp(-logit))


def classify(text: str) -> str | None:
    return "weather.query" if weather_score(text) >= _MIN_WEATHER_SCORE else None
