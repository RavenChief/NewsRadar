#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地聚类：同语种用 TF-IDF 余弦，跨语种用实体映射桥接。不依赖模型与第三方库。"""
import argparse, json, math, re, unicodedata
from collections import Counter

from newsradar_core import nums

STOP = set("""the a an and or but of to in on for with at by from as is are was were be been
will would can could may might not no its it this that these those has have had says said
after before over under new more than about into out up down amid says say report reports
ota について の に を は が で と も や から まで より へ という こと もの ため など""".split())

# 跨语种实体桥（可扩展）：规范名 -> 各语种写法
ENTITIES = {
    # 国家与地区
    "俄罗斯": ["russia", "russian", "россия", "ロシア", "俄方", "俄军", "俄国"],
    "乌克兰": ["ukraine", "ukrainian", "ウクライナ", "乌克兰", "乌方", "乌军"],
    "美国": ["united states", "u.s.", "america", "american", "アメリカ", "米国", "美方", "美军", "米軍", "米政府", "米連邦"],
    "中国": ["china", "chinese", "中国", "中方", "中共"],
    "日本": ["japan", "japanese", "日本", "日方"],
    "韩国": ["south korea", "korean", "韓国", "韩国"],
    "朝鲜": ["north korea", "北朝鮮", "朝鲜"],
    "台湾": ["taiwan", "台湾", "台灣", "台北", "台北市"],
    "以色列": ["israel", "israeli", "イスラエル", "以色列"],
    "加沙": ["gaza", "ガザ", "加沙"],
    "黎巴嫩": ["lebanon", "レバノン", "黎巴嫩"],
    "伊朗": ["iran", "iranian", "イラン", "伊朗"],
    "叙利亚": ["syria", "シリア", "叙利亚"],
    "印度": ["india", "indian", "インド", "印度"],
    "巴基斯坦": ["pakistan", "パキスタン", "巴基斯坦"],
    "德国": ["germany", "german", "ドイツ", "德国", "德方"],
    "法国": ["france", "french", "フランス", "法国", "法方"],
    "英国": ["britain", "british", "uk ", "イギリス", "英国", "英方"],
    "意大利": ["italy", "イタリア", "意大利"],
    "西班牙": ["spain", "スペイン", "西班牙"],
    "澳大利亚": ["australia", "オーストラリア", "豪州", "澳大利亚"],
    "加拿大": ["canada", "カナダ", "加拿大"],
    "墨西哥": ["mexico", "メキシコ", "墨西哥"],
    "巴西": ["brazil", "ブラジル", "巴西"],
    "土耳其": ["turkey", "türkiye", "トルコ", "土耳其"],
    "沙特": ["saudi", "サウジ", "沙特"],
    "埃及": ["egypt", "エジプト", "埃及"],
    "新加坡": ["singapore", "シンガポール", "新加坡"],
    "越南": ["vietnam", "ベトナム", "越南"],
    "泰国": ["thailand", "タイ王国", "泰国"],
    "印尼": ["indonesia", "インドネシア", "印尼"],
    "菲律宾": ["philippines", "フィリピン", "菲律宾"],
    # 城市
    "基辅": ["kyiv", "kiev", "キーウ", "キエフ", "基辅"],
    "莫斯科": ["moscow", "モスクワ", "莫斯科"],
    "华盛顿": ["washington", "ワシントン", "华盛顿"],
    "纽约": ["new york", "ニューヨーク", "纽约"],
    "伦敦": ["london", "ロンドン", "伦敦"],
    "巴黎": ["paris", "パリ", "巴黎"],
    "柏林": ["berlin", "ベルリン", "柏林"],
    "东京": ["tokyo", "東京", "东京"],
    "北京": ["beijing", "北京", "北京市"],
    "上海": ["shanghai", "上海"],
    "香港": ["hong kong", "香港"],
    "首尔": ["seoul", "ソウル", "首尔"],
    "德黑兰": ["tehran", "テヘラン", "德黑兰"],
    "布鲁塞尔": ["brussels", "ブリュッセル", "布鲁塞尔"],
    # 机构
    "欧盟": ["european union", "eu ", "eu's", "欧州連合", "欧盟", "欧州"],
    "北约": ["nato", "nato's", "ＮＡＴＯ", "北约"],
    "联合国": ["united nations", "国連", "联合国"],
    "白宫": ["white house", "ホワイトハウス", "白宫"],
    "五角大楼": ["pentagon", "ペンタゴン", "五角大楼"],
    "克里姆林宫": ["kremlin", "クレムリン", "克里姆林宫"],
    "最高法院": ["supreme court", "最高裁", "最高法院"],
    "美联储": ["federal reserve", "the fed", "frb", "美联储", "連邦準備"],
    "欧洲央行": ["ecb", "european central bank", "欧州中央銀行", "欧洲央行"],
    "日本央行": ["boj", "bank of japan", "日銀", "日本央行"],
    "自民党": ["ldp", "自民党", "自由民主党"],
    "民主党": ["democrats", "democratic party", "民主党"],
    "共和党": ["republicans", "republican party", "共和党"],
    "国务院": ["state department", "国務省", "国务院"],
    # 人物
    "特朗普": ["trump", "トランプ", "特朗普", "川普"],
    "拜登": ["biden", "バイデン", "拜登"],
    "普京": ["putin", "プーチン", "普京"],
    "泽连斯基": ["zelensky", "zelenskyy", "ゼレンスキー", "泽连斯基"],
    "习近平": ["xi jinping", "習近平", "习近平"],
    "马克龙": ["macron", "マクロン", "马克龙"],
    "内塔尼亚胡": ["netanyahu", "ネタニヤフ", "内塔尼亚胡"],
    "马斯克": ["musk", "マスク氏", "马斯克"],
    "黄仁勋": ["jensen huang", "huang", "黄仁勋", "ジェンスン・フアン"],
    "库克": ["tim cook", "クック", "库克"],
    "奥特曼": ["altman", "アルトマン", "奥特曼"],
    "鲍威尔": ["powell", "パウエル", "鲍威尔"],
    "巴菲特": ["buffett", "バフェット", "巴菲特"],
    # 企业与产业
    "英伟达": ["nvidia", "エヌビディア", "英伟达", "辉达"],
    "苹果": ["apple", "アップル", "苹果公司"],
    "微软": ["microsoft", "マイクロソフト", "微软"],
    "谷歌": ["google", "グーグル", "谷歌"],
    "亚马逊": ["amazon", "アマゾン", "亚马逊"],
    "OpenAI": ["openai", "オープンai"],
    "特斯拉": ["tesla", "テスラ", "特斯拉"],
    "丰田": ["toyota", "トヨタ", "丰田"],
    "本田": ["honda", "ホンダ", "本田"],
    "日产": ["nissan", "日産", "日产汽车"],
    "比亚迪": ["byd", "比亚迪", "ビーワイディー"],
    "大众": ["volkswagen", "vw", "フォルクスワーゲン", "大众汽车"],
    "宝马": ["bmw", "ベーエムベーハー", "宝马"],
    "奔驰": ["mercedes", "メルセデス", "メルセデス・ベンツ", "奔驰"],
    "福特": ["ford", "フォード", "福特"],
    "现代": ["hyundai", "ヒョンデ", "现代汽车"],
    "斯巴鲁": ["subaru", "スバル", "斯巴鲁"],
    "马自达": ["mazda", "マツダ", "马自达"],
    "台积电": ["tsmc", "台湾積体電路", "台积电", "台積電"],
    "三星": ["samsung", "サムスン", "三星"],
    "索尼": ["sony", "ソニー", "索尼"],
    "任天堂": ["nintendo", "任天堂"],
    "软银": ["softbank", "ソフトバンク", "软银"],
    # 主题
    "半导体": ["semiconductor", "半導体", "半导体", "芯片", "chip", "chips"],
    "人工智能": ["artificial intelligence", " ai ", "人工知能", "生成ai", "人工智能", "大模型"],
    "关税": ["tariff", "tariffs", "関税", "关税"],
    "降息": ["rate cut", "rate cuts", "利下げ", "降息"],
    "加息": ["rate hike", "rate hikes", "利上げ", "加息"],
    "通胀": ["inflation", "インフレ", "通胀", "通膨"],
    "就业": ["jobs report", "payrolls", "雇用統計", "就业"],
    "选举": ["election", "選挙", "选举"],
    "制裁": ["sanctions", "制裁"],
    "停火": ["ceasefire", "停戦", "停火"],
    "无人机": ["drone", "drones", "ドローン", "无人机"],
    "导弹": ["missile", "missiles", "ミサイル", "导弹"],
    "卫星": ["satellite", "satellites", "衛星", "卫星"],
    "反卫星": ["anti-satellite", "asat", "対衛星", "反卫星"],
    "电动车": ["electric vehicle", "ev ", "evs", "電気自動車", "电动车", "电动汽车"],
    "自动驾驶": ["autonomous driving", "self-driving", "自動運転", "自动驾驶"],
    "数据中心": ["data center", "datacenter", "データセンター", "数据中心"],
    "地震": ["earthquake", "地震"],
    "台风": ["typhoon", "台風", "台风"],
    "枪击": ["shooting", "銃撃", "枪击"],
    "火灾": ["fire broke out", "火災", "火灾"],
    "汽车": ["automaker", "auto industry", "自動車", "汽车", "车企"],
}


def lang_of(t):
    if re.search(r"[\u3040-\u30ff]", t):
        return "ja"
    if re.search(r"[\u4e00-\u9fff]", t):
        return "zh"
    return "latin"


def tokens(text):
    t = unicodedata.normalize("NFKC", text).lower()
    out = re.findall(r"[a-z][a-z\-']{2,}", t)
    out = [w.strip("-'") for w in out if w not in STOP]
    cjk = re.findall(r"[\u4e00-\u9fff\u3040-\u30ff]+", t)
    for run in cjk:
        out.extend(run[i:i + 2] for i in range(max(len(run) - 1, 1)))
    out.extend(re.findall(r"\d{2,}", t))
    return out


def entities(text):
    low = " " + text.lower() + " "
    hit = set()
    for canon, aliases in ENTITIES.items():
        if any(a in low for a in aliases):
            hit.add(canon)
    return hit


def cosine(a, b):
    if not a or not b:
        return 0.0
    common = set(a) & set(b)
    return sum(a[k] * b[k] for k in common) / (math.sqrt(sum(v * v for v in a.values())) *
                                               math.sqrt(sum(v * v for v in b.values())) + 1e-9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="daily-digest.json")
    ap.add_argument("--out", default="clusters")
    ap.add_argument("--sim", type=float, default=0.30)
    a = ap.parse_args()

    docs = json.load(open(a.data, encoding="utf-8"))
    for d in docs:
        t = d.get("title_zh") or d["title"]
        d["text"] = t + " " + (d.get("summary") or "")[:100]
        d["lang"] = lang_of(t)
        d["lang0"] = lang_of(d["title"])
        d["ents"] = entities(d["title"] + " " + (d.get("summary") or "")[:100] + " " +
                             (d.get("body") or "")[:300])
        d["nums"] = nums(d["title"] + " " + (d.get("summary") or "")[:100])
        d["tf"] = Counter(v for v in tokens(d["text"]) if len(v) > 1)
        d["keys"] = set(d["tf"])

    df = Counter()
    for d in docs:
        df.update(d["keys"])
    n = len(docs)
    for d in docs:
        d["vec"] = {k: (1 + math.log(d["tf"][k])) * math.log((n + 1) / (df[k] + 1))
                    for k in d["keys"]}

    rare = {t for t, c in df.items() if c <= max(3, n // 4)}
    # 过于宽泛的地理/主体实体，单独出现不足以判定同一事件
    GEO_BROAD = {"美国", "中国", "俄罗斯", "日本", "德国", "法国", "英国", "欧盟", "北约",
                 "联合国", "乌克兰", "以色列", "伊朗", "韩国", "朝鲜", "印度", "巴西",
                 "加拿大", "澳大利亚", "墨西哥", "土耳其", "沙特", "埃及", "新加坡",
                 "台湾", "越南", "泰国", "印尼", "菲律宾", "意大利", "西班牙",
                 "黎巴嫩", "叙利亚", "加沙", "汽车", "人工智能", "半导体"}

    # 星型聚类：只与簇代表比较，避免单链传递导致的巨型簇
    order = sorted(range(n), key=lambda i: -len(docs[i]["keys"]))
    buckets = []
    for i in order:
        A = docs[i]
        best, best_score = None, 0.0
        for c in buckets:
            if len(c["members"]) >= 6:
                continue
            if any(docs[m]["source"] == A["source"] for m in c["members"]):
                continue
            R = docs[c["rep"]]
            common = set(R["ents"])
            for m in c["members"]:
                common &= docs[m]["ents"]
            shared_e = A["ents"] & common
            shared_num = A["nums"] & c["nums"]
            if A["lang"] == R["lang"]:
                cos = cosine(A["vec"], R["vec"])
                ok = (cos >= a.sim and (A["keys"] & R["keys"] & rare)) or \
                     (len(shared_e) >= 2 and shared_num)
                score = cos + 0.1 * len(shared_e)
            else:
                ok = len(shared_e) >= 3 and len(shared_e - GEO_BROAD) >= 2
                score = 0.2 * len(shared_e) + (0.1 if shared_num else 0)
            if ok and score > best_score:
                best, best_score = c, score
        if best:
            best["members"].append(i)
            best["ents"] |= A["ents"]
            best["nums"] |= A["nums"]
        else:
            buckets.append({"rep": i, "members": [i],
                            "ents": set(A["ents"]), "nums": set(A["nums"])})

    clusters = []
    for b in buckets:
        members = [docs[i] for i in b["members"]]
        regions = sorted({m["region"] for m in members})
        srcs = sorted({m["source"] for m in members})
        langs = {m.get("lang0", m["lang"]) for m in members}
        clusters.append({"members": members, "sources": srcs, "regions": regions,
                         "cross_lang": len(langs) > 1, "size": len(members)})
    clusters.sort(key=lambda c: (-c["size"], -len(c["regions"]), -len(c["sources"])))

    md = ["# 事件聚类结果", "", f"- 条目 {n} · 簇 {len(clusters)} · "
          f"跨语种簇 {sum(1 for c in clusters if c['cross_lang'])}", ""]
    for idx, c in enumerate(clusters, 1):
        head = c["members"][0]["title"]
        md.append(f"\n## {idx}. {head[:60]}")
        md.append(f"`{c['size']} 条 · {len(c['sources'])} 家 · {'/'.join(c['regions'])}"
                  f"{' · 跨语种' if c['cross_lang'] else ''}`")
        nums = Counter()
        for m in c["members"]:
            nums.update(m["nums"])
        for m in c["members"]:
            md.append(f"- [{m['source']}] {m['title'][:70]}")
        if nums:
            md.append(f"\n> 数字出现：{', '.join(f'{k}×{v}' for k, v in nums.most_common(6))}")
        md.append("")

    json.dump([{k: v for k, v in c.items() if k != "members"} |
               {"titles": [{"source": m["source"], "title": m["title"], "url": m["url"],
                            "region": m["region"]} for m in c["members"]]}
               for c in clusters], open(a.out + ".json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    open(a.out + ".md", "w", encoding="utf-8").write("\n".join(md))

    multi = [c for c in clusters if len(c["sources"]) >= 2]
    print(f"条目 {n} · 簇 {len(clusters)} · 多源簇 {len(multi)} · "
          f"跨语种 {sum(1 for c in clusters if c['cross_lang'])}")
    print("\n前 8 个簇：")
    for c in clusters[:8]:
        print(f"  [{c['size']:>2}条/{len(c['sources'])}家/{','.join(c['regions'])[:14]:<14}] "
              f"{c['members'][0]['title'][:44]}")


if __name__ == "__main__":
    main()
