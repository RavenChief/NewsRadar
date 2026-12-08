#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""智能分类引擎：根据新闻内容特征推荐分类标签。

与小程序 build_channels.py 的判定保持同源语义，避免后台与小程序分类口径分裂。

评分方式（可解释，每条都给出命中理由）：
  1. 分类关键词库命中（标题 / 摘要 / 关键词字段）
  2. 来源媒体属性加成（科技类媒体、财经类媒体等）
  3. 地域信号加成（地缘政治与战争更看重中国大陆/台湾地区/日本信源）

输出：
  recommended  推荐分类
  confidence   置信度 0-100
  hits         命中理由（用于后台展示与人工复核）
  ambiguous    是否存疑（置信度低于阈值，建议人工确认）
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from t2s import normalize

# 标准分类（与 init_content.py 的归并结果一致）
CATEGORIES = [
    "科技", "地缘政治与战争", "财经", "社会与民生", "文化与生活", "体育", "健康", "其他",
]

# 各分类的关键词库：权重越高越具决定性
SIGNALS: dict[str, dict[str, int]] = {
    "科技": {
        "人工智能": 5, "AI": 4, "芯片": 5, "半导体": 5, "算法": 4, "大模型": 5,
        "云计算": 4, "数据中心": 4, "量子": 5, "机器人": 4, "自动驾驶": 5,
        "电动车": 4, "电池": 4, "新能源": 4, "软件": 3, "操作系统": 4, "开源": 4,
        "网络安全": 5, "漏洞": 4, "黑客": 4, "编程": 4, "代码": 4, "苹果": 4,
        "英伟达": 4, "谷歌": 3, "微软": 3, "特斯拉": 4, "光刻": 5, "卫星": 4,
        "航天": 4, "火箭": 4, "浏览器": 4, "数据库": 4, "手机": 3, "显卡": 4,
        "生成式": 4, "机器学习": 5, "深度学习": 5, "编程语言": 4, "开源软件": 4,
        "智能手机": 4, "处理器": 4, "内存": 3, "互联网": 3, "应用商店": 4,
        # 繁体归一后的常见词
        "网络安全": 5, "硬体": 4, "软体": 4, "晶片": 5, "伺服器": 4,
        "资料中心": 4, "效能": 3, "晶圆": 4, "封测": 4, "台积电": 3,
        "联发科": 3, "加密": 4, "资安": 5, "数位": 3, "程式": 3,
    },
    "地缘政治与战争": {
        "战争": 6, "军事": 6, "导弹": 6, "空袭": 6, "停火": 6, "和谈": 5,
        "冲突": 5, "军队": 5, "部队": 5, "士兵": 4, "以色列": 5, "加沙": 6,
        "乌克兰": 5, "俄罗斯": 4, "北约": 5, "台海": 6, "解放军": 6, "演习": 5,
        "无人机": 4, "制裁": 5, "军演": 6, "防线": 5, "占领": 4, "伤亡": 5,
        "袭击": 5, "爆炸": 4, "政变": 5, "选举": 4, "议会": 3, "外交部": 4,
        "峰会": 4, "边境": 4, "军费": 5, "难民": 4, "核试验": 5, "撤军": 5,
        "国防": 5, "美军": 5, "解放军": 6, "军委": 6, "阅兵": 5, "制裁": 5,
        "主权": 4, "领土": 5, "制裁": 5, "外交": 3, "总统": 2, "总理": 2,
    },
    "财经": {
        "股市": 6, "股价": 5, "纳斯达克": 5, "道琼斯": 5, "标普": 5, "华尔街": 5,
        "美联储": 6, "利率": 5, "通胀": 5, "通缩": 5, "GDP": 6, "经济": 4,
        "通胀": 5, "财报": 6, "营收": 5, "利润": 4, "上市": 4, "IPO": 5,
        "融资": 4, "投资": 4, "债券": 5, "汇率": 5, "油价": 5, "黄金": 4,
        "通胀": 5, "经济": 4, "央行": 5, "关税": 5, "贸易": 4, "供应链": 4,
        "制造业": 4, "零售": 4, "消费者": 3, "银行": 4, "保险": 4, "基金": 4,
        "特朗普": 2, "监管": 3, "反垄断": 5, "收购": 4, "裁员": 4,
    },
    "社会与民生": {
        "教育": 4, "学校": 4, "大学": 4, "医院": 4, "疫情": 4, "养老": 4,
        "社保": 5, "移民": 5, "难民": 4, "失业": 5, "犯罪": 5, "警察": 4,
        "法院": 4, "示威": 5, "抗议": 5, "罢工": 5, "人口": 4, "住房": 5,
        "贫富": 4, "税收": 3, "福利": 4, "保险": 3, "交通": 3, "食品安全": 5,
        "自杀": 4, "救援": 4, "事故": 4, "失踪": 4, "社会": 2, "民生": 5,
    },
    "文化与生活": {
        "电影": 5, "音乐": 5, "艺术": 4, "展览": 4, "博物馆": 4, "文学": 4,
        "小说": 4, "电影奖": 6, "奥斯卡": 6, "格莱美": 6, "演唱会": 5, "时尚": 4,
        "旅游": 4, "美食": 4, "设计": 3, "建筑": 4, "摄影": 4, "戏剧": 5,
        "出版": 4, "文化": 4, "遗产": 4, "节日": 4, "娱乐": 4, "明星": 4,
        "大学": 2, "历史": 3, "考古": 5,
    },
    "体育": {
        "足球": 6, "篮球": 6, "橄榄球": 6, "棒球": 6, "网球": 6, "高尔夫": 6,
        "奥运": 6, "世界杯": 6, "联赛": 5, "季后赛": 6, "夺冠": 6, "冠军": 5,
        "球员": 5, "教练": 4, "比赛": 4, "赛事": 5, "球队": 5, "赛季": 5,
        "英超": 6, "西甲": 6, "NBA": 6, "MLB": 6, "F1": 6, "赛车": 5,
    },
    "健康": {
        "医疗": 5, "疫苗": 6, "病毒": 4, "疾病": 5, "癌症": 6, "制药": 5,
        "FDA": 5, "心理健康": 6, "抑郁": 5, "肥胖": 5, "营养": 5, "手术": 5,
        "医院": 4, "药物": 5, "疫情": 3, "死亡": 3, "公共卫生": 6, "睡眠": 4,
    },
}

# 来源媒体属性加成
SOURCE_HINTS: dict[str, tuple[str, int]] = {
    # 科技媒体
    "The Verge": ("科技", 6), "TechCrunch": ("科技", 6), "Ars Technica": ("科技", 6),
    "Wired": ("科技", 6), "ZDNet": ("科技", 6), "IEEE Spectrum": ("科技", 6),
    "EE Times": ("科技", 6), "LWN.net": ("科技", 6), "ITmedia": ("科技", 6),
    "Embedded.com": ("科技", 6), "日経クロステック": ("科技", 6),
    "Hacker News": ("科技", 6), "Slashdot": ("科技", 6), "Dev.to": ("科技", 6),
    "Scientific American": ("科技", 5), "MONOist": ("科技", 5), "Fast Company": ("科技", 4),
    # 财经媒体
    "Bloomberg": ("财经", 6), "Financial Times": ("财经", 6),
    "Wall Street Journal": ("财经", 6), "财新网": ("财经", 6),
    # 政军媒体
    "Foreign Policy": ("地缘政治与战争", 6), "Politico": ("地缘政治与战争", 5),
    "The Hill": ("地缘政治与战争", 5), "Defense News": ("地缘政治与战争", 6),
    # 中文综合
    "新华网": ("地缘政治与战争", 3), "人民网": ("社会与民生", 3), "央视网": ("社会与民生", 3),
    "界面新闻": ("财经", 3), "观察者网": ("地缘政治与战争", 4),
    "联合早报（新加坡）": ("地缘政治与战争", 4), "中央通讯社 CNA": ("地缘政治与战争", 4),
    "日本経済新聞": ("财经", 4), "日经科技": ("科技", 3),
}

# 地缘加权地区
GEO_REGIONS = {"中国大陆", "台湾地区", "其他华语"}


def _text_of(item: dict[str, Any]) -> str:
    """拼出用于匹配的文本：中文标题权重最高，其次英文标题、摘要、关键词。

    繁简归一在此完成 —— 否则「資安硬體」这类繁体条目的关键词永远匹配不到。
    """
    title = item.get("title") or ""
    en = item.get("titleEn") or ""
    summary = item.get("summary") or ""
    kws = " ".join(item.get("keywords") or [])
    return normalize(f"{title} {title} {en} {summary} {kws}")


# 天气 / 生活类内容不应因「台湾地区」标签被判为地缘政治
_LIFESTYLE_SIGNALS = (
    "天气", "气温", "高温", "低温", "降雨", "锋面", "季风", "台风", "豪雨", "雷雨",
    "湿度", "紫外线", "暖化", "梅雨", "晴朗", "多云", "阴天", "天气预报",
    "星座", "美食", "旅游", "电影", "演唱", "球赛", "recipe", "菜单", "餐厅",
)


def _is_lifestyle(item: dict[str, Any]) -> bool:
    """判断是否为天气/生活类内容（用于压制地域带来的地缘加分）。"""
    blob = normalize(f"{item.get('title') or ''} {item.get('summary') or ''}")
    return any(w in blob for w in _LIFESTYLE_SIGNALS)


def classify(item: dict[str, Any]) -> dict[str, Any]:
    """给单条内容推荐分类，返回 recommended / confidence / hits / ambiguous。"""
    blob = _text_of(item)
    scores: Counter[str] = Counter()
    hits: list[str] = []

    # 1) 关键词库
    for cat, words in SIGNALS.items():
        for w, weight in words.items():
            if w in blob:
                scores[cat] += weight
                hits.append(f"{cat}·{w}(+{weight})")

    # 2) 来源媒体加成
    for src in (item.get("sources") or []):
        hint = SOURCE_HINTS.get(src)
        if hint:
            cat, weight = hint
            scores[cat] += weight
            hits.append(f"来源·{src}→{cat}(+{weight})")

    # 3) 地域信号（天气/生活类内容不因地域被误判为地缘政治）
    if item.get("region") in GEO_REGIONS and not _is_lifestyle(item):
        scores["地缘政治与战争"] += 2
        hits.append(f"地区·{item['region']}(+2)")
    elif item.get("region") in GEO_REGIONS and _is_lifestyle(item):
        scores["社会与民生"] += 2
        hits.append(f"地区·{item['region']}且属生活类(+2)")

    if not scores:
        return {
            "recommended": item.get("category") or "其他",
            "confidence": 0,
            "hits": ["无明确信号，沿用原分类"],
            "ambiguous": True,
        }

    ranked = scores.most_common()
    best_cat, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0

    # 置信度：绝对分 + 领先优势
    confidence = min(99, int(best_score * 6 + (best_score - second_score) * 3))
    ambiguous = confidence < 45 or (best_score - second_score) < 3

    # 命中理由只保留前 6 条，按贡献排序
    hits.sort(key=lambda h: -int(h.split("(+")[-1].rstrip(")")))
    return {
        "recommended": best_cat,
        "confidence": confidence,
        "hits": hits[:6],
        "ambiguous": ambiguous,
        "runnerUp": ranked[1][0] if len(ranked) > 1 else "",
        "runnerUpScore": second_score,
    }


def analyze(content: dict[str, Any], limit: int = 0) -> dict[str, Any]:
    """对全部新闻做分类分析，返回统计与逐条结果。"""
    news = content.get("news") or []
    results: list[dict[str, Any]] = []
    changed = 0
    ambiguous = 0

    for item in news:
        r = classify(item)
        current = item.get("category") or "其他"
        r["id"] = item.get("id")
        r["title"] = item.get("title")
        r["summary"] = item.get("summary")
        r["sources"] = item.get("sources") or []
        r["region"] = item.get("region")
        r["current"] = current
        r["willChange"] = r["recommended"] != current
        if r["willChange"]:
            changed += 1
        if r["ambiguous"]:
            ambiguous += 1
        results.append(r)

    if limit:
        # 优先展示会改变的，其次展示存疑的
        results.sort(key=lambda r: (not r["willChange"], -r["confidence"]))
        results = results[:limit]

    by_cat = Counter(r["recommended"] for r in
                     [classify(n) for n in news] if r)
    return {
        "total": len(news),
        "changed": changed,
        "ambiguous": ambiguous,
        "byCategory": [{"name": k, "count": v} for k, v in by_cat.most_common()],
        "results": results,
    }
