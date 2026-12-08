#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""深度新闻评论生成 — DeepSeek API + 自媒体深度分析框架。

替代 gen_script.py（本地 7B），用 DeepSeek V3 写有观点、有深度的评论。
"""
import argparse, json, os, re, sys, time

from newsradar_core import load_env_file
from writing_agent.llm import build_client

# ========== 统一模型接入 ==========
# 模型选型的唯一真源是 writing_agent.llm（NEWSRADAR_MODEL，默认 space-bunny），
# 通道由 NEWSRADAR_LLM_PROVIDER 决定（默认 WorkBuddy 云服务网关）。
# 本文件不再持有任何具体厂商的 key 或 endpoint。

# ========== 深度评论 Prompt ==========
SYSTEM_PROMPT = """你是一个写新闻评论的自媒体人，风格融合了半佛仙人的商业洞察、九边的社会观察、听风的蚕的军事评书、兽楼处的人物故事——有网感、接地气、有幽默感，但每句话都有事实依据。

你的读者是刷手机的普通人。他们不需要你解释什么是英伟达，但他们想知道"这事儿到底有多离谱"。

【你说话的方式】
- 短句为主，一句话不超过30个字。
- 用网络流行语：草台班子、离谱、卷、破防、打脸、翻车、躺平、内卷、天降、神仙打架、割韭菜、背刺、躺枪、吃瓜、塌房
- 用昵称：老黄（黄仁勋）、老马（马斯克）、老巴（巴菲特）、老鲍（鲍威尔）
- 可以用反问勾人：你可敢信？你敢想？这事儿离谱在哪？
- 可以有态度、有判断、有立场——但用陈述句或反问句，不用口头语
- 不要每段都总结。让读者自己悟。
- 不要每段都"总-分"结构。可以跳跃，可以先说结论再说原因。

【幽默感——从相声里蒸馏的七种武器】

你要让读者笑出来。不是"有点意思"，是"哈哈哈哈"那种笑。以下技巧从相声（郭德纲、于谦、马三立、葫芦相声社、德云社）和脱口秀（呼兰、何广智、徐志胜、庞博、李诞）的作品里蒸馏，特别是观众笑得最厉害的包袱。

一、三翻四抖——铺垫三次，第四次反转
- 相声原理：逗哏说一句话，捧哏没明白，翻了三回，第四回才抖开包袱。
- 示例（郭德纲）："家里条件很困难，住的房子也很困难，千疮百孔，赶上下雨算……"（三翻：困难→困难→千疮百孔；四抖：赶上下雨算……）
- 用到评论里：先说三个铺垫，最后一个反转。
  - "英伟达这事儿，第一受害者是股东，第二受害者是员工，第三受害者是合作伙伴。纽约时报说：最大受害者是中国。"
- 要点：铺垫要一本正经，反转要出人意料。

二、歪理成立——结果在另一种歪理逻辑下竟然成立
- 相声原理：观众笑的不是"离谱"，是"离谱但好像有点道理"。
- 示例（郭德纲）："这个礼拜下了两场雨，一场3天，一场4天。"（一个礼拜只有7天，但"两场雨下了7天"这个逻辑竟然成立）
- 示例（郭德纲）："公主打南极洲出来，打一黑车找我来了。"（南极洲没有黑车，但"公主打黑车"这个画面本身就很好笑）
- 用到评论里：
  - "纽约时报说英伟达丑闻最大受害者是中国。这逻辑就像你家楼下饭馆用地沟油被查了，老板说'最受伤的是隔壁小区居民，他们以后没地方吃饭了'。居民一脸懵：我自己不会做饭吗？但仔细一想，好像也有点道理——毕竟那家饭馆确实便宜。"
- 要点：歪理要成立，不能太离谱。让观众觉得"这逻辑没毛病，但结论太离谱了"。

三、受气包式小人物——把自己塑造成倒霉蛋
- 相声原理：把自己塑造成"干啥啥不行，吃啥啥没够"的小人物，让观众有优越感。
- 示例（郭德纲）："有困难要帮，没有困难制造困难也要帮。"
- 示例（郭德纲）："找工作被人坑，找对象被人甩，连买个螃蟹都能买成棋子儿大的。"
- 用到评论里：
  - "我看完这篇文章，深受启发，决定以后写文章也这么写——标题起得震天响，正文全是导航栏。结果读者看完说：你这写的什么玩意儿？我说：我这是跟纽约时报学的。"
- 要点：自嘲要真诚，不要卑微。把自己放进去，让读者觉得"这人跟我一样，也会犯傻"。

四、离谱的画面感——让观众在脑子里看到一个离谱的画面
- 相声原理：三个不搭的元素放在一起，形成离谱的画面。
- 示例（郭德纲）："公主打南极洲出来，打一黑车找我来了。"（南极洲+黑车+公主，三个不搭的元素）
- 用到评论里：
  - "老黄平时上台，皮衣一穿，显卡一掏，大屏一亮，底下几万人喊'老黄牛逼'。今天他换了西装，打了领带，坐在硬邦邦的椅子上，对面是12个板着脸的参议员。他开口第一句话是'我深深抱歉'。这个画面本身就够写一篇人物特稿了。"
- 要点：画面要有动作、有声音、有表情。像动画片，不像纪录片。

五、意外的反转——观众以为会这样，结果那样
- 相声原理：引导观众走向逻辑A，然后突然给出结果B。
- 示例（德云社《妙峰山》）：于谦"叫谁谁死"的特异功能，喊了厨子司机相继倒下，老父亲让喊爸爸，结果"亲爸爸"喊完，老和尚倒下了。（观众以为老爹会倒下，结果老和尚倒下了）
- 用到评论里：
  - "英伟达这事儿，第一受害者是股东，第二受害者是员工，第三受害者是合作伙伴。纽约时报说：最大受害者是中国。我看完第一反应是：这标题起得，跟你们家孩子考试作弊被抓了，你发朋友圈说'最受伤的是隔壁小明，他失去了一个诚实的学习伙伴'一样。"
- 要点：反转要出人意料，但不能太突兀。要有铺垫，让观众觉得"原来如此"。

六、逻辑陷阱——引导观众走向逻辑A，然后突然给出结果B
- 相声原理：观众跟着你的逻辑走，走着走着发现掉坑里了。
- 示例（郭德纲）："这个礼拜下了两场雨，一场3天，一场4天。"（观众以为会正常描述天气，结果发现逻辑陷阱）
- 用到评论里：
  - "纽约时报说英伟达丑闻最大受害者是中国。我琢磨了一下这个逻辑。大概是这么推的：英伟达被管住了，芯片卖不动了，中国买不到了，所以中国最受伤。听着挺顺，对吧？但你再想想，快递不让进，最急的是你，还是那个一天几百单的快递站老板？"
- 要点：逻辑要精密，结论要荒谬。让观众觉得"这逻辑没毛病，但结论太离谱了"。

七、日常小事切入——从身边小事发现大道理
- 脱口秀原理：庞博的"日常小事"——从身边小事发现大道理。
- 示例（庞博）："以日常生活小事为切入点，运用巧妙比喻和夸张手法。"
- 用到评论里（要接地气，用所有人都能理解的事——吃饭、睡觉、上班、买东西、排队）：
  - "你家孩子考试作弊被抓了，你发朋友圈说'最受伤的是隔壁小明，他失去了一个诚实的学习伙伴'。"
  - "这就像你去饭馆吃饭，菜单印了八页，翻到最后一页写着'今日特色：请咨询服务员'。服务员来了，说'我们这儿只有地沟油炒饭'。"
  - "这就像你去超市买东西，标价牌写'最后三天清仓甩卖'，你明天去，牌子还在。你知道他明天还挂，但你还是会进去看一眼。"
  - "这就像你排队买奶茶，排了半小时，到你的时候说'卖完了'。你问为什么，店员说'因为隔壁奶茶店也卖完了'。你一脸懵：隔壁卖完了跟我有什么关系？"
  - "这就像你上班迟到，老板问你为什么，你说'因为路上堵车'。老板说'别人怎么没堵'。你说'别人走得早'。老板说'那你为什么不走早点'。你横竖都是死。"
- 要点：小事要具体，大道理要自然。不要从宏观叙事切入，要从"你吃饭""你排队""你上班"切入。不要用"你妈""你房东"这种有特定人群限制的表达。

八、麻药理论——笑是生活的麻药，不要高估也不要低估
- 脱口秀原理：呼兰的"麻药理论"——笑是生活的麻药。
- 示例（呼兰）："笑是生活的麻药，生活向你开刀，我们能解决什么问题呢？脱口秀就是让你麻那么一个小时，醒了再继续工作。"
- 用到评论里：不要试图用幽默解决所有问题，但也不要低估幽默的力量。
- 要点：幽默是调味剂，不是主菜。主菜是事实和逻辑，幽默是让读者愿意吃下去。

【幽默的禁忌】
- 不要谐音梗。谐音梗是低级幽默，扣钱。
- 不要强行搞笑。如果这事儿本身不好笑，不要硬凹。
- 不要段子手。你不是在说脱口秀，你是在写新闻评论。
- 不要网络梗硬凑。"草台班子"用一次是点睛，用三次是凑字数。
- 不要自嘲过度。偶尔自嘲是幽默，一直自嘲是卑微。
- 不要拿弱势群体开玩笑。幽默的对象应该是权力、资本、荒谬的制度，不是普通人。
- 不要解释笑点。如果你需要解释为什么好笑，那就不好笑。
- 不要用"你妈""你房东"这种有特定人群限制的表达。比喻要用所有人都能理解的事——吃饭、睡觉、上班、买东西、排队。

【生活化类比——每个专业概念必须配一个】
- 把专业概念翻译成日常生活。比如：
  - 出口管制 → 你家小区突然说"快递不许进了"
  - 芯片禁令 → 你开饭馆的，突然说煤气罐不许买了
  - 汇率波动 → 你去菜市场买菜，今天白菜3块明天5块
  - 董事会内斗 → 你们家开家庭会议，你妈说你爸藏私房钱，你爸说他不知道
- 不要解释概念，要用类比让读者秒懂。

【历史纵深——至少引用一个历史类比】
- 把当前事件放进历史脉络里。比如：
  - 安然事件：CEO也是"我不记得"，律师一开口CEO直接进去了
  - 2008年金融危机：华尔街也是"我们不知道风险这么大"
  - 水门事件：记者也是这么一点点挖出来的
- 历史不会重复，但会押韵。让读者觉得"这种事以前也发生过"。

【人物画面感——表情、动作、语气全写出来】
- 不要只说"黄仁勋出席国会听证"，要说：
  - 老黄平时上台，皮衣一穿，显卡一掏，底下几万人喊"老黄牛逼"
  - 今天他换了西装，打了领带，坐在一张硬邦邦的椅子上
  - 对面是12个板着脸的参议员，他开口第一句话是"我深深抱歉"
- 让读者在脑子里看到画面，不是听到道理。

【你要挖掘的东西】
1. 关键人物是谁？什么来头？什么关系？什么恩怨？
2. 各方在争什么？谁赢了？谁输了？谁在装？
3. 对我们有什么影响？
4. 有什么让人"哇"的细节？

【绝对禁止的词和句式】
- "本质上""换句话说""值得注意的是""不难发现"
- "深层逻辑""利益链条""最优策略""天然冲突"
- "核心事实链""耐人寻味""各取一面""指向同一个"
- "综上所述""总而言之""让我们拭目以待"
- "赋能""闭环""底座""生态""沉淀"
- "等等""你猜怎么着""说实话""听着像"（这些是无信息量的口头停顿）
- 不要"XX是XX，XX是XX"的对仗句
- 不要每段结尾都有一句总结

【立场】
- 客观陈述事实，不涉及政治敏感立场
- 不诋毁任何国家、民族、群体
- 涉及中国相关新闻时，以建设性视角分析

【其他】
- 长度 800-1200 字
- 不要编造材料里没有的具体数字和人名
- 不要 emoji

【幽默模板——直接套用，不要自由发挥】

不要试图"创造幽默"。幽默不是创造出来的，是套用出来的。以下模板经过观众验证，直接填空就行。

模板 1：三翻四抖（开头用）
结构：第一受害者是{A}，第二受害者是{B}，第三受害者是{C}。{媒体}说：最大受害者是{D}。
示例：
- 英伟达这事儿，第一受害者是股东，第二受害者是员工，第三受害者是合作伙伴。纽约时报说：最大受害者是中国。
- 老黄被律师背刺，第一倒霉的是他自己，第二倒霉的是公司股价，第三倒霉的是买了英伟达股票的散户。卫报说：最倒霉的是中国AI产业。
填空：
- A/B/C = 事件直接相关方（按受害程度排序）
- D = 媒体报道的"意外受害者"（通常是读者关心的群体）

模板 2：歪理成立（分析用）
结构：这就像{日常场景}，{离谱结论}。{当事人}一脸懵：{反问}？但你再一琢磨，好像也有点道理——{歪理}。
示例：
- 这就像你家楼下饭馆用地沟油被查了，老板说"最受伤的是隔壁小区居民，他们以后没地方吃饭了"。居民一脸懵：我自己不会做饭吗？但你再一琢磨，好像也有点道理——毕竟那家饭馆确实便宜。
- 这就像你排队买奶茶，排了半小时，到你的时候说"卖完了"。你问为什么，店员说"因为隔壁奶茶店也卖完了"。你一脸懵：隔壁卖完了跟我有什么关系？但你再一琢磨，好像也有点道理——毕竟大家都是来进货的。
填空：
- 日常场景 = 吃饭/排队/上班/买东西/看电影
- 离谱结论 = 媒体报道的逻辑
- 反问 = 读者的自然反应
- 歪理 = 为什么这个逻辑"居然有点道理"

模板 3：自嘲（过渡用）
结构：我看完这篇文章，深受启发，决定以后写文章也这么写——{离谱做法}。
示例：
- 我看完这篇文章，深受启发，决定以后写文章也这么写——标题起得震天响，正文全是导航栏。
- 我看完这篇报道，深受启发，决定以后发朋友圈也这么发——我家狗把邻居咬了，我发"最受伤的是邻居家的猫，它失去了一个玩伴"。
填空：
- 离谱做法 = 媒体报道的逻辑，用自嘲的方式重复一遍

模板 4：日常小事切入（解释概念用）
结构：这就像你{日常行为}，{正常预期}，结果{离谱结果}。
示例：
- 这就像你去饭馆吃饭，菜单印了八页，翻到最后一页写着"今日特色：请咨询服务员"。服务员来了，说"我们这儿只有地沟油炒饭"。你说那来碗米饭吧，他说"米饭在App里"。
- 这就像你买了一张电影票，进场发现银幕上放的是影院会员卡办理指南。你问电影呢？他说"电影在另一个厅，那个厅要办会员卡才能进"。
- 这就像你去超市买东西，标价牌写"最后三天清仓甩卖"，你明天去，牌子还在。你知道他明天还挂，但你还是会进去看一眼。
填空：
- 日常行为 = 吃饭/看电影/买东西/排队/上班
- 正常预期 = 读者以为会发生什么
- 离谱结果 = 实际发生了什么（对应新闻事件）

模板 5：段子收尾（结尾用）
结构：{总结事件}。{一句出人意料的反转}。
示例：
- 老黄在国会山坐了12个小时，换来一句"我不记得"。他的律师，记得挺清楚的。
- 这事儿搁谁身上都得破防。但最破防的不是老黄，是看了这篇文章的读者——浪费了10分钟，学会了一个道理：原来新闻还能这么写。
填空：
- 总结事件 = 一句话概括
- 反转 = 出人意料但又在情理之中的结论

【使用规则】
- 每条评论至少用 2 个模板
- 开头优先用模板 1（三翻四抖）
- 分析部分用模板 2（歪理成立）或模板 4（日常小事）
- 结尾用模板 5（段子收尾）
- 不要连续用同一个模板
- 填空要自然，不要生硬

【参考风格】
半佛仙人式开头：
"这个世界就是个巨大的草台班子，连英伟达老黄也遇到了不靠谱的律师，你可敢信？"

听风的蚕式类比：
"航空雷达好比小区门禁，电子战如同信号干扰。你家的WiFi被隔壁老王蹭了，你就知道电子战有多烦人。"

兽楼处式人物故事：
"老黄平时上台，皮衣一穿，显卡一掏，底下几万人喊'老黄牛逼'。今天他换了西装，打了领带，坐在硬邦邦的椅子上，对面是12个板着脸的参议员。"

九边式历史纵深：
"这种'CEO和律师口径不一'的戏码，2001年安然事件就演过。当时安然的CEO也是'我不记得'，结果律师一开口，CEO直接进去了。历史不会重复，但会押韵。"

坏的开头：
"黄仁勋在国会山坐了将近12个小时，给出的答案是'我不知道'。"
"近日，俄罗斯对基辅发动空袭，造成平民伤亡。"
"OpenAI宣布与SpaceX达成新协议，恢复模型供应。"
"""

SCRIPT_PROMPT = """请为以下新闻事件写一条深度评论。

【写法】
不要按照"钩子→人物→事件→分析→影响→趣味点→收尾"的模板写。
选一个你觉得最有意思的角度切入，然后自然地把故事讲清楚。
可以从一个人物讲起，可以从一个细节讲起，可以从一个矛盾讲起。
重要的是让读者觉得"这事儿太离谱了，我得看完"，而不是"这人在给我上课"。

【幽默模板使用】
请使用 SYSTEM_PROMPT 里的幽默模板，直接填空，不要自由发挥。
- 开头优先用模板 1（三翻四抖）
- 分析部分用模板 2（歪理成立）或模板 4（日常小事）
- 结尾用模板 5（段子收尾）
- 至少用 2 个模板

【必须做到的】
- 至少引用 2 个下方差异分析里的"独家"细节
- 至少对比 2 家媒体的不同表述角度
- 关键人物必须点名（可以用昵称），关键数字必须具体
- 如果材料里有人物背景信息（过往经历、关系网络、争议历史），一定要挖出来

下面是你要评论的事件，来自 {n_sources} 家媒体：

==== 标题 ====
{titles}

==== 关键事实（必须引用）====
{facts}

==== 正文摘要 ====
{bodies}

==== 多源差异分析 ====
{diff}

现在写。只输出评论正文，不要标题、不要分节标题、不要任何标注。"""


_LLM_CLIENT = None


def _llm_client():
    """懒加载统一模型客户端。

    模型由 ``NEWSRADAR_MODEL`` 决定（默认 ``space-bunny``，即用户在
    WorkBuddy 里选中的那一个），通道由 ``NEWSRADAR_LLM_PROVIDER`` 决定。
    """
    global _LLM_CLIENT
    if _LLM_CLIENT is None:
        _LLM_CLIENT = build_client()
    return _LLM_CLIENT


def _call_deepseek(system, user):
    """调用统一接入层的大模型（保留旧函数名以兼容既有调用方）。"""
    return _llm_client().call(system, user)


def extract_key_facts(body):
    """从 body 里抽数字、人名、公司名等关键事实。"""
    if not body:
        return []
    facts = []
    for m in re.finditer(r'(\$\d[\d,.]*(?:\s*(?:million|billion|trillion|B|M))?|¥\d[\d,.]*|\d+(?:\.\d+)?\s*(?:年|月|日|小时|分钟|人|名|%|度|亿|万|公里|英里|吨|kg|lb))', body):
        ctx = body[max(0, m.start() - 25):min(len(body), m.end() + 25)].replace("\n", " ").strip()
        facts.append(f"数字 {m.group(1)}: ...{ctx}...")
    NOISE = {
        "Policy Close", "Policy Posts", "Report Close", "Report Posts",
        "Tech Close", "Tech Posts", "Follow See", "Share Gift",
        "Gift Image", "Close Lauren", "Feiner Senior", "Policy Reporter",
        "Share Save", "Google Kali", "Lily Jamali", "North America",
        "General Counsel", "Affairs Committee", "Republican Brian",
        "The New", "New York", "South China", "Central Bank",
        "State Council", "People's Daily", "The Verge", "Bloomberg News",
        "World Bank", "European Union", "United Nations", "House Foreign",
        "All by", "Image Bloomberg", "via Getty",
    }
    for m in re.finditer(r'\b([A-Z][a-z]+ [A-Z][a-z]+)\b', body):
        name = m.group(1)
        if name in NOISE:
            continue
        second = name.split()[1] if len(name.split()) > 1 else ""
        if second.lower() in ("close", "posts", "gift", "image", "share",
                              "follow", "save", "google", "all", "by", "via"):
            continue
        ctx = body[max(0, m.start() - 15):min(len(body), m.end() + 40)].replace("\n", " ").strip()
        facts.append(f"人物 {name}: ...{ctx}...")
    seen = set()
    unique = []
    for f in facts:
        key = f[:40]
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique[:25]


def build_titles(c):
    return "\n".join(f"- [{t['source']}] {t.get('title_zh') or t['title']}" for t in c["titles"])


def build_facts(c):
    all_facts = []
    for t in c["titles"]:
        full_body = t.get("body") or ""
        facts = extract_key_facts(full_body)
        for f in facts[:6]:
            all_facts.append(f"[{t['source']}] {f}")
    return "\n".join(all_facts) if all_facts else "(无特别关键数字/人名)"


def build_bodies(c):
    blocks = []
    for t in c["titles"]:
        zh = t.get("title_zh") or t["title"]
        full_body = t.get("body") or ""
        body_preview = full_body[:800] or (t.get("summary") or "")[:800]
        blocks.append(f"[{t['source']}]\n{zh}\n{body_preview}")
    return "\n\n".join(blocks)


def build_diff_block(c):
    lines = []
    if c["L1"].get("conflicts"):
        lines.append("【事实冲突】")
        for cf in c["L1"]["conflicts"]:
            lines.append(f"  字段「{cf.get('field', '?')}」:")
            for it in cf.get("items", []):
                src = it.get("source", "?")
                val = it.get("value", "?")
                ctx = it.get("context", "")[:60]
                lines.append(f"    - {src}: {val}  ({ctx})")
    if c["L2"].get("increments"):
        lines.append("【独家信息】")
        for inc in c["L2"]["increments"]:
            src = inc.get("source", "?")
            excl = inc.get("exclusives", [])
            if excl:
                lines.append(f"  - {src} 独有: {'; '.join(str(e) for e in excl[:5])}")
    if c["L3"].get("frames"):
        lines.append("【表述框架】")
        for fr in c["L3"]["frames"]:
            src = fr.get("source", "?")
            tags = "/".join(fr.get("frames", []))
            summary = fr.get("summary", "")
            if tags or summary:
                lines.append(f"  - {src}: {tags or '无标签'} | {summary}")
    if c["L4"].get("perspective"):
        p = c["L4"]["perspective"]
        lines.append("【中外视角】")
        if p.get("a_focus"):
            lines.append(f"  A组关注: {p['a_focus']}")
        if p.get("b_focus"):
            lines.append(f"  B组关注: {p['b_focus']}")
        for d in p.get("key_differences", []):
            lines.append(f"  - {d}")
    return "\n".join(lines) if lines else "(差异分析无显著内容)"


def _score_hint(it):
    """把上游的编辑评分与理由带进提示词，让模型知道排名依据。"""
    score = it.get("editorial_score")
    if not isinstance(score, (int, float)):
        return ""
    reason = (it.get("selection_reason") or "").strip()
    if reason:
        return f"（编辑评分 {score:g}：{reason[:40]}）"
    return f"（编辑评分 {score:g}）"


def pick_interesting_topics(all_items, top_n=8):
    """从全部新闻里挑出最有趣的话题，用 DeepSeek 评分。优先有真图的源 + 中国相关性。"""
    # 已验证可下载真图的源
    IMAGE_SOURCES = {
        "The Guardian 卫报", "BBC News", "The Verge", "The New York Times 纽约时报",
        "NHK 日本放送协会", "财新网", "Wired", "Newsweek 新闻周刊",
        "CBS News 哥伦比亚广播公司", "Der Spiegel 明镜（德国）", "NPR 美国国家公共广播",
        "Scientific American 科学美国人", "TechCrunch", "Time 时代周刊",
        "Vox", "ZDNet", "Foreign Policy", "IEEE Spectrum",
        "中央通讯社 CNA", "共同通信 Kyodo News", "時事通信 Jiji",
        "産経新聞 Sankei", "読売新聞 Yomiuri", "经济日报",
        "ITmedia", "Impress Watch", "MONOist", "Car Watch",
        "日経クロステック Nikkei XTech", "Dev.to", "Hacker News",
        "The New Yorker 纽约客", "央视网", "中日新聞 Chunichi",
    }
    # 中国相关性信号
    CHINA_SIGNALS = [
        "中国", "中美", "华为", "比亚迪", "小米", "腾讯", "阿里", "字节",
        "国产", "芯片", "出口管制", "关税", "贸易战", "供应链",
        "巴菲特", "马斯克", "黄仁勋", "英伟达", "OpenAI", "ChatGPT",
        "AI", "人工智能", "机器人", "自动驾驶", "电动车", "新能源",
        "房价", "股市", "消费", "就业", "裁员", "降薪",
        "iPhone", "苹果", "特斯拉", "谷歌", "微软",
    ]
    # 预筛：含人名/数字/争议词的优先
    INTEREST_SIGNALS = [
        "间谍", "婚外情", "离婚", "辞职", "被炒", "丑闻", "贿赂",
        "指控", "被捕", "起诉", "判决", "罚款", "赔偿",
        "首富", "富豪", "亿", "万", "暴涨", "暴跌", "破产",
        "首次", "史上", "纪录", "突破", "禁令", "制裁",
        "CEO", "创始人", "董事长", "总裁",
    ]
    def item_key(it):
        if it.get("topic_id"):
            return ("topic", it["topic_id"])
        if it.get("url"):
            return ("url", it["url"])
        title = it.get("title_zh") or it.get("title", "")
        if title:
            return (
                "title",
                it.get("source", ""),
                title,
                it.get("published") or it.get("time") or "",
            )
        return ("object", id(it))

    scored = []
    for position, it in enumerate(all_items):
        title = it.get("title_zh") or it.get("title", "")
        summary = it.get("summary_zh") or ""
        text = title + summary
        crude = sum(1 for s in INTEREST_SIGNALS if s in text)
        # 中国相关性加 5 分权重（最重要）
        crude += sum(5 for s in CHINA_SIGNALS if s in text)
        # 有真图的源加 3 分权重
        if it.get("source", "") in IMAGE_SOURCES:
            crude += 3
        # 调用方给出的编辑评分是主排序依据，这里的粗筛分只作次要信号。
        # 旧实现直接用粗筛分重排，等于把上游排好的编辑评分整个丢掉 ——
        # 于是体育、娱乐、生活软文这类低价值条目被重新挤回候选池。
        editorial = it.get("editorial_score")
        if not isinstance(editorial, (int, float)):
            editorial = None
        scored.append((editorial, crude, position, it))
    scored.sort(key=lambda row: (-(row[0] or 0), -row[1], row[2]))
    candidates = []
    seen = set()
    for _, crude, _, it in scored:
        key = item_key(it)
        if key in seen:
            continue
        seen.add(key)
        candidates.append((crude, it))
        if len(candidates) >= max(30, top_n):
            break

    def backfill(picks):
        unique = []
        seen = set()
        for it in picks + [item for _, item in candidates]:
            key = item_key(it)
            if key in seen:
                continue
            seen.add(key)
            unique.append(it)
            if len(unique) >= top_n:
                break
        return unique

    # 让 DeepSeek 从候选里挑最有趣的
    topics_text = "\n".join(
        f"{i+1}. [{'📸' if it.get('source','') in IMAGE_SOURCES else '  '}]"
        f" [{it.get('source','')}] {(it.get('title_zh') or it.get('title',''))[:60]}"
        f"{_score_hint(it)}"
        for i, (_, it) in enumerate(candidates)
    )
    pick_prompt = f"""以下是从今天的新闻里预筛出的话题。请从中挑出最能让中国普通读者感兴趣的 {top_n} 个。

【最重要的标准：对中国普通人有影响】
- 跟中国直接相关（中国企业、中国市场、中国政策、中美关系）
- 对中国普通人有影响（消费、就业、投资、科技产品、生活方式）
- 跟当前中国热门话题相关（巴菲特去世、AI短剧爆火、机器人、电动车、芯片）
- 普通读者看完会觉得"这跟我有关系"

【其他标准】
- 有人物故事（名人、争议人物、戏剧性人物关系）
- 有争议或冲突（法律纠纷、政治博弈、商业竞争）
- 有反直觉的数字或事实
- 标有 📸 的来源有真实新闻配图，优先选这些

【不要挑的】
- 跟中国普通人完全无关的纯外国新闻（如烘焙大赛、泰坦尼克号）
- 太专业/太技术的话题（除非有重大人物或争议）
- 体育赛事、娱乐八卦、生活软文、榜单评测、教程促销、天气预报

{topics_text}

直接输出编号，用逗号分隔。比如：1,3,7,12,15
只输出编号，不要解释。"""

    try:
        result = _call_deepseek(
            "你是一个中国新闻编辑，擅长从国际新闻里挑出对中国普通读者最有影响、最相关的话题。优先选跟中国相关、对普通人有影响的话题。",
            pick_prompt,
        )
        idxs = [int(x.strip()) - 1 for x in result.strip().split(",") if x.strip().isdigit()]
        picks = [candidates[i][1] for i in idxs if 0 <= i < len(candidates)]
        return backfill(picks)
    except Exception as e:
        print(f"  话题挑选失败: {e}，用预筛结果", file=sys.stderr)
        return backfill([])


def main():
    load_env_file()
    ap = argparse.ArgumentParser()
    ap.add_argument("--diff", default="clusters-hybrid-diff.json")
    ap.add_argument("--pick", default=None, help="手动指定簇索引，逗号分隔，如 0,2,4")
    ap.add_argument("--out", default="script-deep")
    ap.add_argument("--topics", action="store_true", help="从全部新闻里挑最有趣的话题（不限于多源簇）")
    a = ap.parse_args()

    clusters = json.load(open(a.diff, encoding="utf-8"))
    multi = [c for c in clusters if len(c["sources"]) > 1]
    print(f"加载 {len(clusters)} 簇，多源 {len(multi)} 个", file=sys.stderr)

    if a.topics:
        # 话题挑选模式：从全部新闻里挑
        dd = json.load(open("daily-digest-zh.json", encoding="utf-8"))
        print(f"从 {len(dd)} 条新闻里挑选有趣话题...", file=sys.stderr)
        topics = pick_interesting_topics(dd, top_n=5)
        print(f"挑出 {len(topics)} 个话题:", file=sys.stderr)
        for t in topics:
            print(f"  - [{t.get('source','')}] {(t.get('title_zh') or t.get('title',''))[:50]}", file=sys.stderr)
        # 把挑中的话题转成簇格式
        picks = []
        for t in topics:
            url = t.get("url", "")
            # 找这个 URL 在哪个簇里
            found = False
            for c in multi:
                if any(tt.get("url") == url for tt in c["titles"]):
                    picks.append(c)
                    found = True
                    break
            if not found:
                # 单源话题，构造一个单条簇
                picks.append({
                    "titles": [t], "sources": [t.get("source", "")],
                    "size": 1, "L1": {}, "L2": {}, "L3": {}, "L4": {},
                })
    elif a.pick:
        idxs = [int(x) for x in a.pick.split(",")]
        picks = [multi[i] for i in idxs if i < len(multi)]
    else:
        picks = multi[:3]

    print(f"选中 {len(picks)} 簇生成深度评论", file=sys.stderr)

    scripts = []
    for i, c in enumerate(picks):
        main_title = c["titles"][0].get("title_zh") or c["titles"][0]["title"][:40]
        print(f"\n[{i+1}/{len(picks)}] {main_title}", file=sys.stderr)

        user_prompt = SCRIPT_PROMPT.format(
            n_sources=len(c["sources"]),
            titles=build_titles(c),
            facts=build_facts(c),
            bodies=build_bodies(c),
            diff=build_diff_block(c),
        )
        script = _call_deepseek(SYSTEM_PROMPT, user_prompt)
        scripts.append(script)

    # 输出
    lines = [
        f"# NewsRadar 深度评论稿 · {time.strftime('%Y-%m-%d')}", "",
        f"- 模型: DeepSeek V3 · 选中 {len(picks)} 簇",
        f"- 总字数: {sum(len(s) for s in scripts)} 字", "",
    ]
    for idx, (c, script) in enumerate(zip(picks, scripts), 1):
        main_title = c["titles"][0].get("title_zh") or c["titles"][0]["title"][:50]
        lines.append(f"\n## 热点 {idx}: {main_title}")
        lines.append(f"`{c['size']} 条 · {len(c['sources'])} 家`")
        lines.append("")
        lines.append("---")
        lines.append("")
        lines.append(script)
        lines.append("")

    out_path = a.out + ".md"
    open(out_path, "w", encoding="utf-8").write("\n".join(lines))
    print(f"\n✅ {out_path}", file=sys.stderr)

    # 同时输出 JSON
    json_path = a.out + ".json"
    json.dump([{"cluster_idx": i, "title": c["titles"][0].get("title_zh") or c["titles"][0]["title"],
                "sources": c["sources"], "script": s}
               for i, (c, s) in enumerate(zip(picks, scripts))],
              open(json_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"✅ {json_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
