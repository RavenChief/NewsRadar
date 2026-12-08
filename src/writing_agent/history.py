import hashlib
import html
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from merge_fetch import fetch_with_retry
from writing_agent.sources import source_quality_errors
from writing_agent.store import read_json, write_json_atomic


COVERAGE_LIMIT = "未主动限制时间；仅覆盖本次查询和可访问页面，不代表穷尽互联网"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class GoogleNewsRSSProvider:
    def __init__(self, timeout=20):
        self.timeout = timeout

    def discover(self, query):
        url = (
            "https://news.google.com/rss/search?q="
            + quote(query)
            + "&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
        )
        request = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=self.timeout) as response:
            root = ET.fromstring(response.read())

        results = []
        for item in root.findall(".//item"):
            link = (item.findtext("link") or "").strip()
            if not link:
                continue
            results.append(
                {
                    "url": link,
                    "title": (item.findtext("title") or "").strip(),
                    "source": (item.findtext("source") or "").strip(),
                    "published": (item.findtext("pubDate") or "").strip(),
                    "query": query,
                }
            )
        return results


class FallbackNewsProvider:
    def __init__(self, providers):
        self.providers = list(providers)

    def discover(self, query):
        last_error = None
        for provider in self.providers:
            try:
                results = provider.discover(query)
            except Exception as error:
                last_error = error
                continue
            if results:
                return results
        if last_error is not None:
            raise last_error
        return []


def _resolve_google_news_url(url, timeout=20):
    if "news.google.com/rss/articles/" not in (url or ""):
        return url
    try:
        page_request = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(page_request, timeout=timeout) as response:
            page = response.read().decode("utf-8", "ignore")
        signature = re.search(r'data-n-a-sg="([^"]+)"', page)
        timestamp = re.search(r'data-n-a-ts="([^"]+)"', page)
        if not signature or not timestamp:
            return url
        article_id = url.split("/articles/", 1)[1].split("?", 1)[0]
        inner = json.dumps(
            [
                "garturlreq",
                [
                    [
                        "X",
                        "X",
                        ["X", "X"],
                        None,
                        None,
                        1,
                        1,
                        "US:en",
                        None,
                        1,
                        None,
                        None,
                        None,
                        None,
                        None,
                        0,
                        1,
                    ],
                    "X",
                    "X",
                    1,
                    [1, 1, 1],
                    1,
                    1,
                    None,
                    0,
                    0,
                    None,
                    0,
                ],
                article_id,
                timestamp.group(1),
                signature.group(1),
            ],
            separators=(",", ":"),
        )
        payload = json.dumps([[["Fbv4je", inner]]], separators=(",", ":")).encode(
            "utf-8"
        )
        api_request = Request(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            data=urlencode({"f.req": payload.decode("utf-8")}).encode("utf-8"),
            headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
            },
        )
        with urlopen(api_request, timeout=timeout) as response:
            text = response.read().decode("utf-8", "ignore")
        targets = [
            html.unescape(target)
            for target in re.findall(r'https?://[^"\\\s]+', text)
            if "news.google.com" not in target
        ]
        plain = [target for target in targets if not target.endswith(".amp")]
        return (plain or targets or [url])[0]
    except Exception:
        return url


class So360NewsProvider:
    def __init__(self, timeout=15):
        self.timeout = timeout

    def discover(self, query):
        url = "https://news.so.com/ns?" + urlencode({"q": query})
        request = Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
        )
        with urlopen(request, timeout=self.timeout) as response:
            text = response.read().decode("utf-8", "ignore")
        return _parse_so360_results(text)


def _strip_tags(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def _parse_so360_results(text):
    results = []
    for block in (text or "").split('<li class="res-list')[1:]:
        block = block.split("</li>", 1)[0]
        data_url = re.search(r'data-url="([^"]+)"', block)
        href = re.search(r'<a[^>]+href="([^"]+)"', block)
        url = html.unescape(
            (data_url.group(1) if data_url else "")
            or (href.group(1) if href else "")
        )
        if not url.startswith(("http://", "https://")) or "so.com/link" in url:
            continue

        title_attr = re.search(r'<a[^>]+title="([^"]*)"', block)
        title = html.unescape(title_attr.group(1)).strip() if title_attr else ""
        if not title:
            heading = re.search(r"<h3[^>]*>(.*?)</h3>", block, re.S)
            title = _strip_tags(heading.group(1)) if heading else ""
        if not title:
            continue

        plain = _strip_tags(block)
        published = ""
        source = ""
        date_match = re.search(
            r"(20\d{2}-\d{2}-\d{2})\s+(\d{2}:\d{2})", plain
        )
        if date_match:
            published = (
                f"{date_match.group(1)}T{date_match.group(2)}:00+08:00"
            )
            before = plain[: date_match.start()].strip()
            parts = before.split()
            source = parts[-1] if parts else ""
        results.append(
            {
                "url": url,
                "title": title,
                "source": source,
                "published": published,
            }
        )
    return results


def _normalize_url(url):
    text = (url or "").strip()
    try:
        parts = urlsplit(text)
    except ValueError:
        return text
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_")
        and key.lower() not in {"gclid", "fbclid"}
    ]
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path,
            urlencode(sorted(query), doseq=True),
            "",
        )
    )


def _parse_published(value):
    text = (value or "").strip()
    if not text:
        return None
    parsed = None
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(
                text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
            )
        except (TypeError, ValueError, OverflowError):
            return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _candidate_entries(candidate):
    return candidate.get("titles") or [candidate]


def _candidate_queries(candidate, keyword_provider=None):
    queries = []
    title = (candidate.get("title") or "").strip()
    if title:
        queries.append(title)
    entries = _candidate_entries(candidate)
    original_title = ((entries[0].get("title") or "").strip()) if entries else ""
    if original_title and original_title not in queries:
        queries.append(original_title)
    if keyword_provider is not None:
        try:
            generated = keyword_provider(title) or []
        except Exception:
            generated = []
        for query in generated:
            text = str(query or "").strip()
            if text and text not in queries:
                queries.append(text)
    return queries


def _load_cache(cache_path):
    if cache_path is None:
        return {}
    try:
        data = read_json(Path(cache_path))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError):
        return {}
    urls = data.get("urls") if isinstance(data, dict) else None
    return dict(urls) if isinstance(urls, dict) else {}


def _new_result(item, url, query):
    return {
        "url": url,
        "source": item.get("source") or "",
        "title": item.get("title") or "",
        "published": item.get("published") or item.get("pubDate") or "",
        "body_excerpt": "",
        "body": "",
        "body_sha256": "",
        "fetch_status": "",
        "fetch_detail": "",
        "eligible": False,
        "category": "context",
        "query": query,
    }


def _fetch_result(result, fetcher, cache):
    url = result["url"]
    cached = cache.get(url)
    if isinstance(cached, dict) and {
        "body",
        "fetch_status",
        "fetch_detail",
    }.issubset(cached):
        body = cached.get("body") or ""
        fetch_status = cached.get("fetch_status") or ""
        fetch_detail = cached.get("fetch_detail") or ""
    else:
        try:
            _raw, _charset, body, fetch_status, _attempts = fetcher(url)
            fetch_detail = ""
        except Exception as error:
            body = ""
            fetch_status = "error"
            fetch_detail = str(error)
        body = " ".join(str(body or "").split())
        fetch_status = str(fetch_status or "")
        cache[url] = {
            "body": body,
            "fetch_status": fetch_status,
            "fetch_detail": str(fetch_detail or ""),
        }

    body = " ".join(str(body or "").split())
    result["body"] = body
    result["body_excerpt"] = body[:600]
    result["body_sha256"] = (
        hashlib.sha256(body.encode("utf-8")).hexdigest() if body else ""
    )
    result["fetch_status"] = str(fetch_status or "")
    result["fetch_detail"] = str(fetch_detail or "")
    result["eligible"] = (
        result["fetch_status"] == "ok"
        and len(body) >= 500
        and not source_quality_errors(result)
    )
    return result


def _failure_reason(result):
    if result.get("category") == "current_cluster":
        return ""
    reasons = []
    if result.get("fetch_status") == "error":
        reasons.append("抓取失败：" + (result.get("fetch_detail") or "未知错误"))
    elif result.get("fetch_status") not in ("", "ok"):
        reasons.append(result["fetch_status"])
    reasons.extend(source_quality_errors(result))
    return "；".join(dict.fromkeys(reasons))


def _no_evidence_reason(queries, results):
    query_errors = [query["error"] for query in queries if query["status"] == "error"]
    if not results:
        if query_errors:
            return "未找到历史证据：查询失败（" + "；".join(query_errors) + "）"
        return "未找到历史材料：本次查询无结果"

    historical = [
        result for result in results if result["category"] != "current_cluster"
    ]
    if not historical:
        reason = "未找到历史材料：检索结果均属于当前新闻簇"
        if query_errors:
            reason += "；查询失败（" + "；".join(query_errors) + "）"
        return reason

    reasons = []
    if query_errors:
        reasons.append("查询失败（" + "；".join(query_errors) + "）")
    for result in historical:
        failure = _failure_reason(result)
        if failure:
            reasons.append(f"{result['title'] or result['url']}：{failure}")
    if not reasons:
        reasons.append("材料未通过正文质量检查")
    return "未找到合格历史证据：" + "；".join(reasons)


def research_history(
    candidates,
    provider=None,
    fetcher=None,
    cache_path=None,
    now=None,
    max_results_per_topic=6,
    keyword_provider=None,
):
    provider = (
        FallbackNewsProvider(
            [GoogleNewsRSSProvider(timeout=12), So360NewsProvider()]
        )
        if provider is None
        else provider
    )
    fetcher = fetch_with_retry if fetcher is None else fetcher
    cache = _load_cache(cache_path)
    generated_at = datetime.now(timezone.utc) if now is None else now
    if hasattr(generated_at, "isoformat"):
        generated_at = generated_at.isoformat()
    else:
        generated_at = str(generated_at)

    topics = []
    for candidate in candidates:
        entries = _candidate_entries(candidate)
        current_urls = {
            _normalize_url(entry.get("url"))
            for entry in entries
            if entry.get("url")
        }
        current_dates = [
            parsed
            for parsed in (
                _parse_published(entry.get("published")) for entry in entries
            )
            if parsed is not None
        ]
        earliest_current = min(current_dates) if current_dates else None

        queries = []
        discoveries = []
        seen_urls = set()
        for query in _candidate_queries(candidate, keyword_provider):
            try:
                found = list(provider.discover(query) or [])
            except Exception as error:
                queries.append(
                    {
                        "query": query,
                        "status": "error",
                        "result_count": 0,
                        "error": str(error),
                    }
                )
                continue
            queries.append(
                {
                    "query": query,
                    "status": "ok",
                    "result_count": len(found),
                    "error": "",
                }
            )
            for item in found:
                if len(discoveries) >= max_results_per_topic:
                    break
                url = _normalize_url(item.get("url") or item.get("link"))
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                discoveries.append((item, url, query))

        results = []
        resolved_seen = set()
        for item, url, query in discoveries:
            url = _normalize_url(_resolve_google_news_url(url))
            if url in resolved_seen:
                continue
            resolved_seen.add(url)
            result = _new_result(item, url, query)
            if url in current_urls:
                result["category"] = "current_cluster"
                result["fetch_status"] = "skipped_current_cluster"
                result["fetch_detail"] = "当前新闻簇，无需作为历史证据抓取"
            else:
                published = _parse_published(result["published"])
                if (
                    published is not None
                    and earliest_current is not None
                    and published < earliest_current
                ):
                    result["category"] = "prior_report"
                _fetch_result(result, fetcher, cache)
            results.append(result)

        eligible_count = sum(result["eligible"] for result in results)
        topics.append(
            {
                "topic_id": candidate.get("topic_id") or "",
                "title": candidate.get("title") or "",
                "queries": queries,
                "results": results,
                "eligible_count": eligible_count,
                "no_evidence_reason": (
                    ""
                    if eligible_count
                    else _no_evidence_reason(queries, results)
                ),
            }
        )

    if cache_path is not None:
        write_json_atomic(cache_path, {"version": 1, "urls": cache})
    return {
        "time_scope": "unbounded",
        "generated_at": generated_at,
        "coverage_limit": COVERAGE_LIMIT,
        "topics": topics,
    }


def history_markdown(payload):
    lines = [
        "# 历史检索",
        "",
        f"生成时间：{payload.get('generated_at') or ''}",
        f"覆盖限制：{payload.get('coverage_limit') or COVERAGE_LIMIT}",
        "",
    ]
    for topic in payload.get("topics") or []:
        lines.extend(
            [
                f"## {topic.get('title') or ''}（{topic.get('topic_id') or ''}）",
                "",
                "### 查询状态",
            ]
        )
        for query in topic.get("queries") or []:
            line = (
                f"- {query.get('query') or ''}｜状态：{query.get('status') or ''}"
                f"｜结果数：{query.get('result_count', 0)}"
            )
            if query.get("error"):
                line += f"｜错误：{query['error']}"
            lines.append(line)
        lines.extend(["", "### 检索结果"])
        results = topic.get("results") or []
        if not results:
            lines.append("- 未找到检索结果")
        for result in results:
            title = result.get("title") or result.get("url") or "无标题"
            lines.append(f"- [{title}]({result.get('url') or ''})")
            line = (
                f"  - 媒体：{result.get('source') or '未知'}"
                f"；时间：{result.get('published') or '未知'}"
                f"；分类：{result.get('category') or ''}"
                f"；合格：{'是' if result.get('eligible') is True else '否'}"
            )
            if result.get("eligible") is not True:
                failure = _failure_reason(result)
                if failure:
                    line += f"；失败原因：{failure}"
            lines.append(line)
        lines.append(f"- 合格历史证据数：{topic.get('eligible_count', 0)}")
        if topic.get("no_evidence_reason"):
            lines.append(f"- 结论：{topic['no_evidence_reason']}")
        lines.append("")
    return "\n".join(lines)


def eligible_history(history_payload, topic_id):
    for topic in history_payload.get("topics") or []:
        if topic.get("topic_id") != topic_id:
            continue
        return [
            result
            for result in topic.get("results") or []
            if result.get("eligible") is True
            and result.get("category") in {"prior_report", "context"}
        ]
    return []
