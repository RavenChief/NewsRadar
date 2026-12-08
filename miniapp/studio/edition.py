#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""期次（edition）规则 —— 小程序与后台只展示某一日的新闻。

设计要点
--------
1. **单一真源**：`content.json` 的 `meta.editionDate`（YYYY-MM-DD）。
   派生数据（news / all / hot / channels / workflow.overview）全部经过这里过滤，
   避免「首页只显示当天、分类页却混进旧闻」这种口径不一致。
2. **日期口径（地区当地日，以北京时间为基准换算）**：条目 `time` 先还原成时间轴上的
   绝对时刻，再换算到**该条目所属地区**的当地时间取日期。
   抓取端对欧美源存的是 UTC（如 `2026-12-06T23:36:01+00:00`），旧口径直接截字符串
   前 10 位，会把当地 12-06 晚间（= 北京 12-07 上午）的稿子判成「12-06 的日期」，
   于是 12-07 期次里欧美版块整体为空。只有日期没有时刻的条目（URL 反解出来的
   `2026-12-06`）无法换算，按源站当地日原样使用。
3. **欧美期次回落到前一天**：欧美比北京晚 13 小时。以北京时间为基准换算当地时刻后，
   若欧美当地还没真正进入 `D` 这一天（当地 08:00 之前，当天稿子尚未形成），
   该地区当期就取 `D-1`，即「还没到 12-07 就抓 12-06 的欧美新闻」。
4. **缺时间即排除**：无法证明属于当期的条目一律不进小程序（后台仍可见并标注）。
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date as Date, datetime, timedelta, timezone
from typing import Any

BEIJING = timezone(timedelta(hours=8))

# 各地区相对北京的时间差（小时）。欧美取美东（UTC-5）：它是最后进入新一天的市场。
REGION_OFFSET = {
    "中国大陆": 0,
    "台湾地区": 0,
    "其他华语": 0,
    "日本": 1,
    "欧美": -13,
}

# 当地几点之前视为「还没进入新的一天」——之前当天的新闻流尚未形成，当期回落到前一天。
NEWS_DAY_START = 8

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class EditionError(ValueError):
    """期次配置非法。"""


def edition_date(content: dict[str, Any]) -> str:
    """当前期次日期（YYYY-MM-DD）。"""
    meta = content.get("meta") or {}
    raw = meta.get("editionDate") or meta.get("date") or ""
    date = str(raw).strip()
    if not ISO_DATE.match(date):
        raise EditionError(
            "content.json 的 meta.editionDate 必须是 YYYY-MM-DD，"
            f"当前为 {raw!r}")
    return date


def raw_item_date(item: dict[str, Any]) -> str:
    """条目 `time` 原样截取的前 10 位（源站时区，仅用于排查）。"""
    return str(item.get("time") or "").strip()[:10]


def _parse_time(value: Any) -> datetime | None:
    """解析条目时间；无法解析返回 None。缺时区的按 UTC 处理（抓取端统一存 UTC）。"""
    s = str(value or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def item_date(item: dict[str, Any]) -> str:
    """条目的**地区当地**发布日（YYYY-MM-DD）。

    - 带时刻的（`...+00:00`）→ 换算到条目所属地区的当地时间取日期；
    - 只有日期的（URL 反解，无法换算时区）→ 原样返回；
    - 缺失或无法解析 → 空串。
    """
    raw = raw_item_date(item)
    if not raw or not ISO_DATE.match(raw):
        return ""
    raw_time = str(item.get("time") or "").strip()
    if len(raw_time) <= 10:
        return raw
    dt = _parse_time(raw_time)
    if dt is None:
        return raw
    offset = REGION_OFFSET.get(str(item.get("region") or ""), 0)
    return (dt.astimezone(timezone.utc) + timedelta(hours=8 + offset)).date().isoformat()


def region_local_now(region: str, now: datetime | None = None) -> datetime:
    """该地区当前当地时间（以北京时间为基准换算）。"""
    base = now or datetime.now(BEIJING)
    if base.tzinfo is None:
        base = base.replace(tzinfo=BEIJING)
    return base.astimezone(BEIJING) + timedelta(hours=REGION_OFFSET.get(region, 0))


def region_target_date(region: str, date: str, now: datetime | None = None) -> str:
    """该地区在本期次应取的新闻日。

    **纯日期规则，不读系统时钟**（`now` 仅为兼容旧签名保留，不参与计算）。

    欧美比北京晚 13 小时：北京 D 日白天出报时，欧美当地还停在 D-1，
    D 日新闻流尚未形成（语料里欧美最新一天就是 D-1），所以欧美取 D-1；
    亚洲地区与北京同步或更快，当期始终取 `date`。

    为什么不按「当地现在几点」判断：那样同一期次在不同时间打开会给出
    不同条数（实测 20:57 是 154 条、过零点变 70 条），报纸期次必须稳定。
    """
    if REGION_OFFSET.get(region, 0) >= 0:
        return date
    return (Date.fromisoformat(date) - timedelta(days=1)).isoformat()


def in_edition(item: dict[str, Any], date: str, now: datetime | None = None) -> bool:
    """条目是否属于该期次（地区当地日 == 该地区当期目标日）。缺时间的一律 False。"""
    day = item_date(item)
    if not day:
        return False
    return day == region_target_date(str(item.get("region") or ""), date, now)


def edition_news(content: dict[str, Any]) -> list[dict[str, Any]]:
    """当期全部新闻（不区分 included）。"""
    date = edition_date(content)
    return [n for n in (content.get("news") or []) if in_edition(n, date)]


def edition_sources(content: dict[str, Any]) -> list[dict[str, Any]]:
    """当期来源清单：条数按当期新闻重算，地区沿用真源元数据。

    真源 `content.sources[*].count` 是全量语料的条数，直接沿用会让
    「本期 10 家来源」显示成 60 家的条数，因此这里重算。
    """
    news = edition_news(content)
    counter: Counter[str] = Counter()
    for n in news:
        for s in n.get("sources") or []:
            if s:
                counter[s] += 1
    meta = {s.get("name"): s for s in (content.get("sources") or [])}
    out: list[dict[str, Any]] = []
    for name, count in counter.most_common():
        base = meta.get(name) or {}
        out.append({
            "name": name,
            "region": base.get("region", ""),
            "count": count,
        })
    return out


def edition_summary(content: dict[str, Any]) -> dict[str, Any]:
    """当期概览：条数 / 来源 / 分类 / 多源事件。后台状态条与测试都读这里。"""
    date = edition_date(content)
    news = edition_news(content)
    sources = edition_sources(content)
    cats = Counter(n.get("category") or "未分类" for n in news)
    multi = [n for n in news if len(n.get("sources") or []) >= 2]
    return {
        "date": date,
        "total": len(news),
        "included": sum(1 for n in news if n.get("included")),
        "sources": len(sources),
        "multiSource": len(multi),
        "withSummary": sum(1 for n in news if n.get("summary")),
        "withUrl": sum(1 for n in news if n.get("url")),
        "noTime": sum(1 for n in (content.get("news") or [])
                      if not item_date(n)),
        "categories": [
            {"name": name, "count": n} for name, n in cats.most_common()
        ],
    }
