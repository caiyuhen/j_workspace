"""
天气服务：支持 open-meteo 与 wttr.in 两个免鉴权提供方；
外网受限时按配置回退静态数据，保证页面可用。
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

# WMO 天气码 → 中文描述（open-meteo）
_WMO = {
    0: "晴", 1: "大部晴朗", 2: "局部多云", 3: "阴",
    45: "雾", 48: "雾凇", 51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 71: "小雪", 73: "中雪", 75: "大雪",
    80: "阵雨", 81: "强阵雨", 82: "暴阵雨", 95: "雷暴", 96: "雷暴伴冰雹", 99: "强雷暴冰雹",
}

# wttr.in（World Weather Online）天气码 → 中文描述
_WWO = {
    113: "晴", 116: "局部多云", 119: "阴", 122: "阴",
    143: "雾", 149: "霾", 248: "雾", 260: "冻雾",
    176: "小阵雨", 179: "阵雪", 182: "雨夹雪", 185: "冻雨",
    200: "雷阵雨", 227: "吹雪", 230: "暴雪", 263: "毛毛雨",
    266: "毛毛雨", 281: "冻毛毛雨", 284: "冻毛毛雨",
    293: "小雨", 296: "小雨", 299: "中阵雨", 302: "中雨",
    305: "强阵雨", 308: "大雨", 311: "冻雨", 314: "中雨夹雪",
    317: "中雨夹雪", 320: "中雪", 323: "小阵雪", 326: "小阵雪",
    329: "中阵雪", 332: "中阵雪", 335: "大阵雪", 338: "大雪",
    350: "冰粒", 353: "小阵雨", 356: "中阵雨", 359: "大阵雨",
    362: "小阵雨夹雪", 365: "中阵雨夹雪", 368: "小阵雪",
    371: "大阵雪", 374: "小冰粒", 377: "中冰粒",
    386: "雷阵雨", 389: "雷阵雪", 392: "强雷阵雨", 395: "强雷阵雪",
    # wttr 实测会返回标准 WWO 码表之外的烟雾/霾扩展码
    146: "霾", 149: "霾",
}

# 码表未命中时，按英文描述关键词兜底转中文（命中即返回，顺序即优先级）
_EN_DESC_CN = [
    (("smoke", "haze", "smoky"), "霾"),
    (("fog", "mist"), "雾"),
    (("thunder",), "雷暴"),
    (("snow", "sleet", "blizzard"), "雪"),
    (("rain", "drizzle", "shower"), "雨"),
    (("clear", "sunny"), "晴"),
    (("cloud", "overcast"), "多云"),
]


def _zh_weather(code: int, en_desc: str) -> str:
    hit = _WWO.get(code)
    if hit:
        return hit
    low = (en_desc or "").lower()
    for keys, zh in _EN_DESC_CN:
        if any(k in low for k in keys):
            return zh
    return en_desc or f"天气码{code}"

_FALLBACK = {
    "city": settings.weather.default_city,
    "date": date.today().isoformat(),
    "temperature": None,
    "weather": "暂无实时数据",
    "wind_speed": None,
    "humidity": None,
    "source": "fallback",
}


def get_weather() -> Dict[str, Any]:
    cfg = settings.weather
    if not cfg.fallback_on_error:
        return _fetch(cfg)
    try:
        return _fetch(cfg)
    except Exception as e:
        logger.warning("天气接口失败，回退静态数据: %s", e)
        return dict(_FALLBACK)


def _fetch(cfg) -> Dict[str, Any]:
    provider = (cfg.provider or "open-meteo").lower()
    if provider == "wttr":
        return _fetch_wttr(cfg)
    return _fetch_open_meteo(cfg)


def _fetch_open_meteo(cfg) -> Dict[str, Any]:
    params = {
        "latitude": cfg.default_latitude,
        "longitude": cfg.default_longitude,
        "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
        "timezone": "Asia/Shanghai",
    }
    with httpx.Client(timeout=cfg.timeout) as client:
        resp = client.get(cfg.base_url, params=params)
        resp.raise_for_status()
        body = resp.json()
    cur = body.get("current", {})
    code = cur.get("weather_code")
    return {
        "city": cfg.default_city,
        "date": date.today().isoformat(),
        "temperature": cur.get("temperature_2m"),
        "weather": _WMO.get(code, f"天气码{code}"),
        "wind_speed": cur.get("wind_speed_10m"),
        "humidity": cur.get("relative_humidity_2m"),
        "source": "open-meteo",
    }


def _fetch_wttr(cfg) -> Dict[str, Any]:
    # 经纬度定位，避免城市名歧义；format=j1 返回 JSON
    location = f"{cfg.default_latitude},{cfg.default_longitude}"
    with httpx.Client(timeout=cfg.timeout, follow_redirects=True) as client:
        resp = client.get(cfg.base_url, params={"format": "j1"}, headers={"Accept-Language": "zh"})
        resp.raise_for_status()
        body = resp.json()
    cur = body["current_condition"][0]
    code = int(cur["weatherCode"])
    en_desc = cur.get("weatherDesc", [{}])[0].get("value", "")
    return {
        "city": cfg.default_city,
        "date": date.today().isoformat(),
        "temperature": int(float(cur["temp_C"])),
        "weather": _zh_weather(code, en_desc),
        "wind_speed": float(cur["windspeedKmph"]),
        "humidity": int(cur["humidity"]),
        "source": "wttr",
    }
