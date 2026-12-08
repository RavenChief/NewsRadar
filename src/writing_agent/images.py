import hashlib
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen


MAX_IMAGE_BYTES = 10_000_000
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.google.com/",
}


class _OgImageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.content = None

    def handle_starttag(self, tag, attrs):
        if self.content is not None or tag.lower() != "meta":
            return
        attributes = dict(attrs)
        is_og_image = any(
            (attributes.get(name) or "").lower() == "og:image"
            for name in ("property", "name")
        )
        if is_og_image:
            content = (attributes.get("content") or "").strip()
            if content:
                self.content = content


def extract_og_image(html, base_url):
    parser = _OgImageParser()
    parser.feed(html)
    parser.close()
    if parser.content is None:
        return None
    return urljoin(base_url, parser.content)


def validate_image_bytes(data):
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    return None


def download_real_image(article_url, destination):
    article_request = Request(article_url, headers=HEADERS)
    with urlopen(article_request, timeout=30) as response:
        html = response.read().decode("utf-8", errors="replace")
        image_url = extract_og_image(html, response.geturl())
    if image_url is None:
        raise ValueError("没有 og:image")

    image_request = Request(image_url, headers=HEADERS)
    with urlopen(image_request, timeout=30) as response:
        data = response.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("图片超过 10MB")

    extension = validate_image_bytes(data)
    if extension is None:
        raise ValueError("下载结果不是图片")

    local_path = Path(destination).with_suffix(extension)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_bytes(data)
    return {
        "url": image_url,
        "source_url": article_url,
        "local_path": str(local_path),
        "sha256": hashlib.sha256(data).hexdigest(),
        "verified": True,
        "visual_verified": False,
        "description": "",
    }


def import_user_image(source_path, article_url, destination):
    source = Path(source_path)
    if not source.is_file():
        raise ValueError("用户提供的图片文件不存在")
    if source.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError("图片超过 10MB")
    data = source.read_bytes()
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("图片超过 10MB")
    extension = validate_image_bytes(data)
    if extension is None:
        raise ValueError("用户提供的文件不是支持的图片")

    local_path = Path(destination).with_suffix(extension)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != local_path.resolve():
        local_path.write_bytes(data)
    return {
        "url": "",
        "source_url": article_url,
        "local_path": str(local_path),
        "sha256": hashlib.sha256(data).hexdigest(),
        "verified": True,
        "visual_verified": False,
        "description": "",
        "origin": "user_provided",
    }


def apply_visual_review(record, approved, description):
    if type(approved) is not bool:
        raise ValueError("图片审核 approved 必须为布尔值")
    clean_description = (description or "").strip()
    if approved and not clean_description:
        raise ValueError("通过图片审核必须填写实际内容")
    if record.get("local_path"):
        data = Path(record["local_path"]).read_bytes()
        if len(data) > MAX_IMAGE_BYTES or validate_image_bytes(data) is None:
            raise ValueError("本地图片未通过格式校验")
        digest = hashlib.sha256(data).hexdigest()
        if record.get("sha256") and record["sha256"] != digest:
            raise ValueError("图片文件哈希与既有审核记录不一致")
        record["sha256"] = digest
    record["visual_verified"] = approved
    record["description"] = clean_description
    return record
