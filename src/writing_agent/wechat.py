import html
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class WechatError(ValueError):
    pass


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _digest(script, limit=120):
    text = re.sub(r"[#>*`]", "", script or "")
    text = re.sub(r"\s+", "", text)
    return text[:limit]


def _content_html(script):
    parts = []
    for line in (script or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("## "):
            parts.append(f"<h2>{html.escape(line[3:].strip())}</h2>")
            continue
        escaped = html.escape(line)
        escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
        parts.append(f"<p>{escaped}</p>")
    return "\n".join(parts)


class WechatClient:
    def __init__(self, appid, secret, timeout=20):
        self.appid = appid
        self.secret = secret
        self.timeout = timeout

    def _json(self, request):
        try:
            with urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8", "ignore"))
        except WechatError:
            raise
        except Exception as error:
            raise WechatError(f"公众号接口请求失败：{error}") from error
        errcode = data.get("errcode")
        if errcode:
            message = data.get("errmsg") or ""
            if errcode == 40164:
                raise WechatError(
                    f"IP 不在公众号白名单（40164）：{message}。"
                    "请把当前公网 IP 加入公众号后台“IP 白名单”。"
                )
            if errcode in (40001, 40125):
                raise WechatError(f"AppSecret 无效或已重置（{errcode}）：{message}")
            raise WechatError(f"公众号接口错误 {errcode}：{message}")
        return data

    def access_token(self):
        query = urlencode(
            {
                "grant_type": "client_credential",
                "appid": self.appid,
                "secret": self.secret,
            }
        )
        data = self._json(
            Request(f"https://api.weixin.qq.com/cgi-bin/token?{query}")
        )
        token = data.get("access_token")
        if not token:
            raise WechatError("公众号未返回 access_token")
        return token

    def upload_image(self, path, token):
        boundary = "----NewsRadar" + uuid.uuid4().hex
        data = Path(path).read_bytes()
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="media"; filename="{Path(path).name}"\r\n'
            "Content-Type: image/jpeg\r\n\r\n"
        ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("utf-8")
        request = Request(
            "https://api.weixin.qq.com/cgi-bin/material/add_material?"
            + urlencode({"access_token": token, "type": "image"}),
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}"
            },
        )
        result = self._json(request)
        media_id = result.get("media_id")
        if not media_id:
            raise WechatError("公众号图片上传未返回 media_id")
        return media_id

    def add_draft(self, article, token):
        payload = {
            "articles": [
                {
                    "title": article["title"][:64],
                    "author": (article.get("author") or "NewsRadar")[:16],
                    "digest": (article.get("digest") or "")[:120],
                    "content": article["content"],
                    "content_source_url": article.get("content_source_url") or "",
                    "thumb_media_id": article["thumb_media_id"],
                    "need_open_comment": 0,
                    "only_fans_can_comment": 0,
                }
            ]
        }
        request = Request(
            "https://api.weixin.qq.com/cgi-bin/draft/add?"
            + urlencode({"access_token": token}),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        result = self._json(request)
        media_id = result.get("media_id")
        if not media_id:
            raise WechatError("公众号草稿创建未返回 media_id")
        return media_id


def article_from_run(run_dir, author="NewsRadar"):
    run_dir = Path(run_dir)
    state = _read(run_dir / "state.json")
    audit = _read(run_dir / "audit.json")
    records = _read(run_dir / "draft.json")
    if audit.get("all_passed") is not True:
        raise ValueError("审校未通过，不能创建公众号草稿")
    if state.get("stage") not in {"ready", "published"}:
        raise ValueError("只有 ready/published 的稿件才能创建公众号草稿")
    if not isinstance(records, list) or len(records) != 1:
        raise ValueError("公众号草稿要求恰好一篇最终稿件")
    record = records[0]
    image = record.get("image") or {}
    local_path = image.get("local_path")
    if not local_path:
        raise ValueError("公众号草稿缺少封面图片")
    caption = image.get("label") or image.get("description") or ""
    content = _content_html(record.get("script") or "")
    if caption:
        content += f"\n<p><em>配图：{html.escape(str(caption))}</em></p>"
    return {
        "title": record.get("title") or "未命名",
        "author": author,
        "digest": _digest(record.get("script") or ""),
        "content": content,
        "content_source_url": "",
        "image_path": str(local_path),
    }


def create_draft(args):
    from newsradar_core import load_env_file

    load_env_file()
    appid = os.getenv("WECHAT_APP_ID")
    secret = os.getenv("WECHAT_APP_SECRET")
    if not appid or not secret:
        raise ValueError(
            "请先在 .env 配置 WECHAT_APP_ID 和 WECHAT_APP_SECRET；"
            "并在公众号后台把当前公网 IP 加入白名单。"
        )
    client = WechatClient(appid, secret)
    if getattr(args, "check", False):
        client.access_token()
        print("公众号凭据与 IP 白名单校验通过；未创建草稿。")
        return 0
    if not getattr(args, "draft", None):
        raise ValueError("非 --check 模式必须提供 --draft")
    run_dir = Path(args.draft)
    article = article_from_run(run_dir, author=getattr(args, "author", None) or "NewsRadar")
    token = client.access_token()
    thumb_media_id = client.upload_image(article["image_path"], token)
    article["thumb_media_id"] = thumb_media_id
    media_id = client.add_draft(article, token)
    result = {
        "status": "draft",
        "media_id": media_id,
        "thumb_media_id": thumb_media_id,
        "title": article["title"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    (run_dir / "wechat-draft.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"公众号草稿已创建：media_id={media_id}")
    print("请到公众号后台草稿箱检查；本命令不会群发。")
    return 0
