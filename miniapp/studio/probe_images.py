"""列出一个事件下所有可用的图片候选（og:image / 正文 img / jina 回退），人工挑。"""
import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_originals import fetch, fetch_jina, md_text, metas  # noqa: E402

STUDIO = Path(__file__).resolve().parent
IMG_RE = re.compile(r"<img[^>]+>", re.I)
SRC_RE = re.compile(r'(?:data-src|data-original|src)="([^"]+)"', re.I)
WIDTH_RE = re.compile(r'(?:width|data-width)="(\d+)"', re.I)


def probe(url: str) -> None:
    print("=" * 70)
    print(url)
    try:
        doc, _ = fetch(url)
    except Exception as e:
        print("  direct ERR", str(e)[:60])
        doc = ""
    if doc:
        m = metas(doc)
        for k in ("og:image", "og:image:secure_url", "twitter:image", "twitter:image:src"):
            if m.get(k):
                print(f"  META {k}: {m[k][:150]}")
        n = 0
        for tag in IMG_RE.findall(doc):
            sm = SRC_RE.search(tag)
            if not sm:
                continue
            u = urllib.parse.urljoin(url, sm.group(1))
            wm = WIDTH_RE.search(tag)
            w = wm.group(1) if wm else "?"
            if n >= 8:
                break
            n += 1
            print(f"  IMG  w={w:>5} {u[:140]}")
    got = fetch_jina(url)
    if got:
        _, imgs = md_text(got[0])
        for u in imgs[:6]:
            print("  JINA", u[:140])
    else:
        print("  JINA none")


if __name__ == "__main__":
    data = json.loads((STUDIO / "content.json").read_text(encoding="utf-8"))
    want = sys.argv[1:]
    for h in data["hot20"]:
        if h["id"] in want:
            print("\n##", h["id"], h["title"])
            for l in h.get("links", [])[:3]:
                probe(l["url"])
