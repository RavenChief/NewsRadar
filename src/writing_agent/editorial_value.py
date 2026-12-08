"""选题价值评估：识别低新闻价值内容并给出可解释的扣分理由。

背景
----
`selection.py` 的原始评分只看「正向信号」（中国相关性、人物、数字、正文长度），
导致三类内容混进候选：

1. **榜单 / 评测 / 教程 / 产品说明**
   「2026最佳取暖器Top 8」「试用 Galaxy Z Flip8」「它还支持将纸质和PDF绘图…」
   —— 这些正文天然很长，反而拿到「正文充分性」加分。
2. **标题残缺**
   以「它」「这」「该」等代词开头，翻译丢主语，读起来不成句。
3. **促销 / 广告 / 活动稿**
   「史上最大优惠」「限时特惠」「扫码领取」。

修法
----
* `LOW_VALUE_PATTERNS`：命中即扣分（不是加分），并记录理由。
* `TITLE_ISSUES`：标题结构性缺陷，扣分并可硬性排除。
* 「数字信号」收紧：只有金额 / 比例 / 人数 / 百分比这类**有新闻意义的量**
  才算数字信号，避免「Top 8」「11月30日-12月6日」刷分。
* 「正文充分性」不再无脑加分：正文长度只作门槛（≥500 字由
  `source_quality_errors` 保证），评分改看「事件性词汇」。

本模块保持纯函数、无副作用，便于单测。
"""
from __future__ import annotations

import re
from typing import NamedTuple


class Assessment(NamedTuple):
    """一次价值评估的结果。"""

    penalty: int
    reasons: list[str]
    hard_exclude: str = ""   # 非空表示应直接排除该候选


# 硬性排除的低价值类别：命中即排除，不占候选名额。
# 扣分只适合「轻度可疑」；榜单/娱乐/软文这类应当直接出局，
# 否则它们只是排在后面，却仍会挤占 20 个名额。
HARD_EXCLUDE_CATEGORIES = frozenset({
    "榜单排名", "产品评测", "教程说明", "产品功能说明",
    "娱乐八卦", "生活软文", "企业软文", "促销优惠", "活动预告",
})


# 榜单 / 评测 / 教程 / 产品说明 —— 新闻价值低
LOW_VALUE_PATTERNS: dict[str, tuple[str, ...]] = {
    "榜单排名": (
        "Top 8", "Top 10", "Top 12", "最佳", "排行", "排名",
        "榜单", "评测榜", "排行榜",
        # 「最多的」「十大/十款/十件」是 listicle 的中文特征。
        # 不收「最好」「最具」——它们在正常新闻标题里也常见（最好的朋友、最具影响力人物）。
        "最多的", "十大", "十款", "十件",
    ),
    "产品评测": (
        "试用", "上手体验", "实测", "评测", "开箱", "上手",
        "体验报告", "使用体验",
    ),
    "教程说明": (
        "怎么用", "如何用", "使用方法", "教程", "指南", "操作指南",
        "使用指南", "快速上手", "一图看懂",
    ),
    "产品功能说明": (
        "支持将", "支持对", "支持在", "支持以", "功能介绍",
        "规格参数", "产品规格", "技术规格",
    ),
    # 促销优惠
    # 注意：「补贴」「优惠」在政治/经济语境里是正常词
    # （如「高市首相称不能谈论补贴」是硬新闻），不能单凭它们判为软文。
    # 这里只保留商业促销语境明确的组合。
    "促销优惠": (
        "限时特惠", "好礼相送", "免费领取", "扫码领取", "抽奖活动",
        "满减", "折上折", "买一送", "专属优惠",
    ),
    "活动预告": (
        "即将开幕", "活动预告", "敬请期待", "倒计时",
    ),
    # 娱乐八卦 / 软新闻
    "娱乐八卦": (
        "嘲讽", "调侃", "笑谈", "剧透", "首映礼", "红毯",
        "综艺", "选秀", "cp", "粉丝", "应援", "打投",
    ),
    "生活软文": (
        "跨年", "约会", "穿搭", "食谱", "减肥", "养生", "宠物",
        "旅游攻略", "打卡", "好去处", "周边游",
        "开店", "咨询会", "搬家",
    ),
    # 企业软文 / 商业稿
    # 注意：「打造」「开启」「亮相」在硬新闻里也常见，不能收进词表，
    # 否则会误伤「特朗普表示将打造新关税框架」这类真新闻。
    "企业软文": (
        "解决方案", "赋能", "一站式", "全方位", "助力企业",
        "发布会", "白皮书",
    ),
    # 体育赛事 —— 不是新闻选题（产品需求的读者定位是国际时政/科技/财经）
    # 只收赛事语境明确的词，避免误伤「教练组」「球员证词」这类政治语境。
    "体育赛事": (
        "接力赛", "接力传", "棒球赛", "足球赛", "篮球赛", "季后赛", "锦标赛",
        "世界杯", "奥运会", "夺冠", "卫冕", "转会", "破纪录",
        "主场", "客场", "赛季", "半决赛", "决赛",
        # 台港体育媒体的常见写法
        "羽球", "黄金男双", "女双", "男单", "女单", "混双", "签表",
        "全中運", "全中运", "银弹", "夺牌",
        # 联赛名
        "英超", "西甲", "意甲", "德甲", "法甲", "中超", "NBA",
    ),
    # 天气预报 —— 服务性信息，不是新闻选题
    # 不收「气温」「台风」这类词：气候变暖、台风登陆本身是真新闻。
    "天气预报": (
        "锋面", "气象台", "雨势", "寒潮", "雷暴", "持续降雨",
    ),
    # 官方通稿 / 专访 / 座谈会 —— 有价值但不适合当评论选题
    "官方通稿": (
        "专访丨", "专访:", "专访：", "座谈会", "招待会", "会晤并", "拜会",
        "出席并发表", "署名文章",
    ),
    # 娱乐产业 / 节目内容
    "娱乐产业": (
        "票房", "预售破亿", "转录：", "60 Minutes", "颁奖礼",
        "红毯", "粉丝应援", "演唱会门票", "预告片", "漫展", "首映",
    ),
}

# 标题结构性缺陷
# 注意：Python 的 \b 在中文字符间不成立（中文是 \w），所以中文代词不能用 \b。
# 代词开头只判断「标题首字是代词」——「它还支持…」是翻译缺主语的典型症状。
_TITLE_PRONOUN_START = re.compile(r"^(它|这|该|其|此|这些|那些|一款|一种|这个|那个)")
_TITLE_TRUNCATED = re.compile(r"(…|\.\.\.|省略)$")
# 中英混杂：中文标题里夹了未翻译的英文副词（reportedly / said / says）
# 注意：Python 的 \b 在中文字符间不成立（中文是 \w），所以边界只能用 ASCII 环视。
_TITLE_MIXED_LANG = re.compile(
    r"(?<![A-Za-z])(reportedly|allegedly|said|says|claims|according to|weekend)(?![A-Za-z])",
    re.IGNORECASE,
)
_TITLE_TOO_LONG = 90
_TITLE_TOO_SHORT = 6

# 有新闻意义的数字：金额、比例、人数、百分比、倍数
_MEANINGFUL_NUMBER = re.compile(
    r"(\d+(?:\.\d+)?\s*(?:亿|万|兆|%|％|美元|元|欧元|日元|人|名|座|艘|架|辆|倍))"
    r"|(百分之[一二三四五六七八九十百]+)"
)


def low_value_hits(text: str) -> list[str]:
    """返回命中的低价值类别名。"""
    if not text:
        return []
    hits = []
    for label, patterns in LOW_VALUE_PATTERNS.items():
        if any(p in text for p in patterns):
            hits.append(label)
    return hits


def title_issues(title: str) -> list[str]:
    """返回标题的结构性缺陷。"""
    if not title:
        return ["标题缺失"]
    issues = []
    stripped = title.strip()
    if _TITLE_PRONOUN_START.search(stripped):
        issues.append("标题以代词开头（翻译缺主语）")
    if _TITLE_TRUNCATED.search(stripped):
        issues.append("标题被截断")
    if _TITLE_MIXED_LANG.search(stripped):
        issues.append("标题中英混杂")
    if len(stripped) > _TITLE_TOO_LONG:
        issues.append(f"标题过长（{len(stripped)} 字）")
    if 0 < len(stripped) < _TITLE_TOO_SHORT:
        issues.append("标题过短")
    return issues


def meaningful_number(text: str) -> bool:
    """是否存在有新闻意义的数字（而非版本号、日期、排名）。"""
    return bool(_MEANINGFUL_NUMBER.search(text or ""))


def assess(title: str, summary: str = "", body: str = "") -> Assessment:
    """对候选做价值评估，返回扣分与理由。

    规则（可解释、可回归）：
      · 命中低价值类别（榜单/评测/教程/产品说明/娱乐/软文/促销/活动预告）
        → 直接排除，不占候选名额
      · 标题以代词开头或被截断 → 直接排除（这类内容不可用）
      · 标题其他结构缺陷（过长/过短/中英混杂）→ 扣分
    """
    text = f"{title or ''} {summary or ''}"
    reasons: list[str] = []
    penalty = 0

    hits = low_value_hits(text)
    if hits:
        return Assessment(
            penalty=0,
            reasons=[f"低新闻价值（{'、'.join(hits)}）→ 排除"],
            hard_exclude=f"低新闻价值内容（{'、'.join(hits)}）",
        )

    issues = title_issues(title)
    if issues:
        penalty += 3 * len(issues)
        reasons.append(f"{'、'.join(issues)} -{3 * len(issues)}")

    hard = ""
    if not (title or "").strip():
        hard = "标题缺失，无法作为选题"
    elif any("代词开头" in i for i in issues):
        hard = "标题缺主语，翻译不完整"
    elif any("被截断" in i for i in issues):
        hard = "标题被截断"
    elif any("中英混杂" in i for i in issues):
        hard = "标题中英混杂，翻译不完整"

    return Assessment(penalty=penalty, reasons=reasons, hard_exclude=hard)
