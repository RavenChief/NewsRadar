#!/usr/bin/env python3
"""NewsRadar 内容排版后台（零第三方依赖）。

职责单一：托管后台静态页面 + 提供内容真源的读写 API。
保存内容时调用 apply_content.py 生成小程序数据层，失败则回滚并给出结构化错误。

启动：
    python3 studio/server.py            # http://127.0.0.1:8787
    python3 studio/server.py --port 9000
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import classifier
import edition
import preview
import review_api

STUDIO = Path(__file__).resolve().parent
APP = STUDIO.parent
CONTENT = STUDIO / "content.json"
APPLY = STUDIO / "apply_content.py"
SYNC = STUDIO / "sync_daily.py"
INDEX = STUDIO / "index.html"

# 每个功能一个独立 URL：全部由同一个单文件后台返回，
# 前端按地址（currentPage）决定显示哪个面板。加页面只改这张表。
PAGE_ROUTES: tuple[str, ...] = (
    "/", "/index.html", "/news.html",
    "/hot.html", "/smart.html", "/cats.html",
    "/sources.html", "/workflow.html", "/review.html",
)

MAX_BODY = 8 * 1024 * 1024  # 8 MiB，足够容纳全部新闻底稿


class ApiError(Exception):
    """可预期的 API 错误，携带 HTTP 状态码。"""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _writing_root() -> Path:
    """定位 writing-output 目录。"""
    env = os.getenv("NEWSRADAR_WRITING_OUTPUT")
    if env:
        return Path(env)
    for cand in (
        STUDIO.parent.parent / "temp_20261203_01" / "writing-output",
        Path("/Users/ericzhang/Raven_projects/temp_20261203_01/writing-output"),
    ):
        if cand.exists():
            return cand
    return STUDIO.parent.parent / "temp_20261203_01" / "writing-output"


def daily_status(date_str: str | None = None) -> dict[str, Any]:
    """返回指定日期（默认今天）的选题运行状态。"""
    d = date_str or date.today().isoformat()
    day_dir = _writing_root() / d
    out: dict[str, Any] = {
        "date": d, "hasRun": False, "runId": "", "stage": "",
        "candidates": 0, "shortlist": 0, "commentary": 0,
        "message": f"没有 {d} 的运行目录，需要先运行 propose",
    }
    if not day_dir.exists():
        return out
    runs = sorted(p for p in day_dir.glob("runs/*") if p.is_dir())
    if not runs:
        return out
    run = runs[-1]
    state_path = run / "state.json"
    out["hasRun"] = True
    out["runPath"] = str(run)
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        out["message"] = f"state.json 读取失败：{exc}"
        return out
    out["runId"] = state.get("run_id", "")
    out["stage"] = state.get("stage", "")
    out["shortlist"] = len(state.get("shortlist", []))
    cands = run / "candidates.json"
    if cands.exists():
        try:
            out["candidates"] = json.loads(
                cands.read_text(encoding="utf-8")).get("count", 0)
        except (OSError, json.JSONDecodeError):
            pass
    draft = run / "draft.json"
    if draft.exists():
        try:
            d0 = json.loads(draft.read_text(encoding="utf-8"))
            if isinstance(d0, list) and d0:
                out["commentary"] = len(
                    [p for p in d0[0].get("script", "").split("\n") if p.strip()])
        except (OSError, json.JSONDecodeError):
            pass
    out["message"] = (
        f"{d} 运行 {out['runId']}｜阶段 {out['stage']}｜"
        f"候选 {out['candidates']}｜短名单 {out['shortlist']}｜深评 {out['commentary']} 段"
    )
    return out


class StudioHandler(BaseHTTPRequestHandler):
    server_version = "NewsRadarStudio/1.0"

    # ---------- 响应工具 ----------
    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ApiError(400, "Content-Length 非法") from exc
        if length <= 0 or length > MAX_BODY:
            raise ApiError(413, f"请求体大小必须在 1..{MAX_BODY} 字节之间")
        return self.rfile.read(length)

    # ---------- 路由 ----------
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        path = self.path.split("?", 1)[0]
        try:
            if path in PAGE_ROUTES:
                if not INDEX.exists():
                    raise ApiError(404, "后台页面不存在")
                self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            elif path == "/preview":
                # 独立预览页：渲染已保存内容（供浏览器直接访问与分享）
                if not CONTENT.exists():
                    raise ApiError(404, "内容底稿不存在")
                payload = json.loads(CONTENT.read_text(encoding="utf-8"))
                html = preview.render(payload, dirty=False)
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif path.startswith("/assets/"):
                # 预览页要显示热20 封面图；只放开 assets/ 一层的静态文件
                fp = (APP / path.lstrip("/")).resolve()
                if (not str(fp).startswith(str(APP.resolve()))
                        or not fp.is_file() or fp.suffix.lower() not in
                        (".jpg", ".jpeg", ".png", ".webp", ".gif")):
                    raise ApiError(404, "资源不存在")
                ctype = "image/jpeg" if fp.suffix.lower() in (".jpg", ".jpeg") else \
                    f"image/{fp.suffix.lstrip('.').lower()}"
                self._send(200, fp.read_bytes(), ctype)
            elif path == "/api/content":
                if not CONTENT.exists():
                    raise ApiError(404, "内容底稿不存在，请先运行 init_content.py")
                self._send(
                    200,
                    CONTENT.read_bytes(),
                    "application/json; charset=utf-8",
                )
            elif path == "/api/preview":
                # 预览已保存到磁盘的内容
                if not CONTENT.exists():
                    raise ApiError(404, "内容底稿不存在")
                payload = json.loads(CONTENT.read_text(encoding="utf-8"))
                html = preview.render(payload, dirty=False)
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/classify":
                # 智能分类分析：返回推荐分类、置信度与命中理由
                if not CONTENT.exists():
                    raise ApiError(404, "内容底稿不存在")
                payload = json.loads(CONTENT.read_text(encoding="utf-8"))
                # 只分析当期新闻：后台与小程序保持同一展示口径
                scoped = dict(payload)
                scoped["news"] = edition.edition_news(payload)
                report = classifier.analyze(scoped)
                self._json(200, {"ok": True, **report})
            elif path == "/api/workflow":
                # 今日选题运行状态：日期 / 阶段 / 候选数 / 短名单
                status = daily_status()
                self._json(200, {"ok": True, **status})
            elif path == "/api/workflow/data":
                # 当日选题数据（data/workflow.js，由 sync_daily.py 生成）
                wf_path = STUDIO.parent / "data" / "workflow.js"
                if not wf_path.exists():
                    raise ApiError(404, "尚未生成当日选题数据")
                # workflow.js 带一行 JS 注释头，需用正则抠出 JSON 部分
                import re as _re
                m = _re.search(r"module\.exports = (\{.*\});",
                               wf_path.read_text(encoding="utf-8"), _re.S)
                if not m:
                    raise ApiError(500, "workflow.js 格式异常")
                self._json(200, json.loads(m.group(1)))
            elif path == "/api/edition":
                # 期次信息：小程序当前只展示这一天的新闻，后台据此过滤
                if not CONTENT.exists():
                    raise ApiError(404, "内容底稿不存在")
                payload = json.loads(CONTENT.read_text(encoding="utf-8"))
                summary = edition.edition_summary(payload)
                dates = {}
                for n in payload.get("news") or []:
                    d = edition.item_date(n)
                    if d:
                        dates[d] = dates.get(d, 0) + 1
                self._json(200, {
                    "ok": True,
                    **summary,
                    "availableDates": [
                        {"date": d, "count": c}
                        for d, c in sorted(dates.items(), key=lambda kv: -kv[1])
                    ],
                })
            elif path == "/api/review/runs":
                # 待审核草稿：列出某日的运行及三类草稿状态（?date=YYYY-MM-DD）
                from urllib.parse import parse_qs, urlparse
                query = parse_qs(urlparse(self.path).query)
                day = (query.get("date") or [""])[0] or date.today().isoformat()
                self._json(200, {"ok": True, "date": day, "runs": review_api.list_runs(day)})
            elif path == "/api/review/draft":
                from urllib.parse import parse_qs, urlparse
                query = parse_qs(urlparse(self.path).query)
                day = (query.get("date") or [""])[0]
                run_id = (query.get("runId") or [""])[0]
                kind = (query.get("kind") or [""])[0]
                if not day or not run_id or not kind:
                    raise ApiError(400, "缺少 date / runId / kind")
                draft = review_api.get_draft(day, run_id, kind)
                manifest = review_api.get_manifest(day, run_id)
                self._json(200, {"ok": True, "draft": draft, "reviews": manifest.get("reviews", [])})
            elif path == "/api/health":
                self._json(200, {"ok": True, "service": "newsradar-studio"})
            else:
                raise ApiError(404, "未知路径")
        except ApiError as exc:
            self._json(exc.status, {"ok": False, "error": exc.message})
        except (OSError, json.JSONDecodeError) as exc:
            self._json(500, {"ok": False, "error": f"预览渲染失败：{exc}"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/review/publish":
                # 发布审核通过的草稿（独立 AI 简报产物，不动 content.json 真源）。
                raw = self._read_body()
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ApiError(400, f"请求体不是合法 UTF-8 JSON：{exc}") from exc
                day = str(payload.get("date") or "")
                run_id = str(payload.get("runId") or "")
                if not day or not run_id:
                    raise ApiError(400, "缺少 date / runId")
                result = review_api.publish(day, run_id)
                if not result.get("ok"):
                    raise ApiError(422, result.get("reason", "发布失败"))
                self._json(200, {"ok": True, **result})
                return
            if path in ("/api/review/patch", "/api/review/decision"):
                # 审核操作：字段级修改 / 通过驳回。只写草稿层，不碰 content.json。
                raw = self._read_body()
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ApiError(400, f"请求体不是合法 UTF-8 JSON：{exc}") from exc
                day = str(payload.get("date") or "")
                run_id = str(payload.get("runId") or "")
                kind = str(payload.get("kind") or "")
                if not day or not run_id or not kind:
                    raise ApiError(400, "缺少 date / runId / kind")
                if path == "/api/review/patch":
                    field = str(payload.get("field") or "")
                    if not field:
                        raise ApiError(400, "缺少 field")
                    result = review_api.patch(day, run_id, kind, field, payload.get("value"))
                    self._json(200, {"ok": True, "draft": result})
                else:
                    decision = str(payload.get("decision") or "")
                    if decision not in ("approved", "rejected"):
                        raise ApiError(400, "decision 必须是 approved / rejected")
                    result = review_api.review(day, run_id, kind, decision, payload.get("note", ""))
                    self._json(200, {"ok": True, "status": result.get("status")})
                return
            if path == "/api/preview":
                # 预览「当前内存态」内容：含尚未保存的编辑
                raw = self._read_body()
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ApiError(400, f"请求体不是合法 UTF-8 JSON：{exc}") from exc
                if not isinstance(payload, dict):
                    raise ApiError(400, "请求体必须是 JSON 对象")
                html = preview.render(payload, dirty=True)
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/api/classify/apply":
                # 应用分类建议：按 id 写入推荐分类
                raw = self._read_body()
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ApiError(400, f"请求体不是合法 UTF-8 JSON：{exc}") from exc
                assignments = payload.get("assignments") or {}
                if not isinstance(assignments, dict):
                    raise ApiError(400, "assignments 必须是 {id: category} 映射")
                if not CONTENT.exists():
                    raise ApiError(404, "内容底稿不存在")
                content = json.loads(CONTENT.read_text(encoding="utf-8"))
                applied = 0
                for item in content.get("news", []):
                    new_cat = assignments.get(item.get("id"))
                    if new_cat and new_cat != item.get("category"):
                        item["category"] = new_cat
                        applied += 1
                backup = CONTENT.read_bytes()
                self._save_atomic(content)
                try:
                    result = subprocess.run(
                        [sys.executable, str(APPLY)],
                        capture_output=True, text=True, timeout=180,
                    )
                except subprocess.TimeoutExpired:
                    self._restore(backup)
                    raise ApiError(504, "生成小程序数据超时，已回滚")
                if result.returncode != 0:
                    self._restore(backup)
                    detail = (result.stderr or result.stdout or "生成失败").strip()
                    last = [ln for ln in detail.splitlines() if ln.strip()]
                    raise ApiError(422, f"分类应用失败，已回滚：{(last[-1] if last else detail)[-200:]}")
                self._json(200, {"ok": True, "applied": applied,
                                 "detail": result.stdout.strip()})
                return
            if path == "/api/workflow/sync":
                # 同步今日选题到小程序数据层（只同步，不应用其他内容）
                raw = self._read_body()
                try:
                    payload = json.loads(raw.decode("utf-8")) if raw else {}
                except (UnicodeDecodeError, json.JSONDecodeError):
                    payload = {}
                date_str = payload.get("date") or date.today().isoformat()
                cmd = [sys.executable, str(SYNC), "--date", date_str]
                if payload.get("allowStale"):
                    cmd.append("--allow-stale")
                try:
                    result = subprocess.run(
                        cmd, capture_output=True, text=True, timeout=180,
                        cwd=str(STUDIO.parent))
                except subprocess.TimeoutExpired:
                    raise ApiError(504, "同步超时")
                if result.returncode != 0:
                    detail = (result.stdout or result.stderr or "").strip()
                    raise ApiError(422, detail[-600:] or "同步失败")
                self._json(200, {
                    "ok": True,
                    "message": result.stdout.strip(),
                    "status": daily_status(date_str),
                })
                return
            if path != "/api/content":
                raise ApiError(404, "未知路径")
            raw = self._read_body()
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ApiError(400, f"请求体不是合法 UTF-8 JSON：{exc}") from exc
            if not isinstance(payload, dict):
                raise ApiError(400, "请求体必须是 JSON 对象")

            # 备份旧真源：apply 失败必须回滚，绝不让非法内容污染 content.json
            backup = CONTENT.read_bytes() if CONTENT.exists() else None
            self._save_atomic(payload)
            try:
                result = subprocess.run(
                    [sys.executable, str(APPLY)],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
            except subprocess.TimeoutExpired:
                self._restore(backup)
                raise ApiError(504, "生成小程序数据超时，已回滚")
            if result.returncode != 0:
                self._restore(backup)
                detail = (result.stderr or result.stdout or "生成小程序数据失败").strip()
                # 只回传最后一行业务错误，避免把 traceback 泄漏到前端
                last = [ln for ln in detail.splitlines() if ln.strip()]
                brief = last[-1] if last else detail
                raise ApiError(422, f"内容校验失败，已回滚：{brief[-300:]}")
            self._json(
                200,
                {
                    "ok": True,
                    "message": "已保存并应用到小程序",
                    "detail": result.stdout.strip(),
                    "counts": {
                        "news": len(payload.get("news", [])),
                        "included": sum(
                            1 for n in payload.get("news", []) if n.get("included")
                        ),
                        "hot": len(payload.get("hot20", [])),
                        "sources": len(payload.get("sources", [])),
                    },
                },
            )
        except ApiError as exc:
            self._json(exc.status, {"ok": False, "error": exc.message})
        except subprocess.TimeoutExpired:
            self._json(504, {"ok": False, "error": "生成小程序数据超时"})
        except OSError as exc:
            self._json(500, {"ok": False, "error": f"文件写入失败：{exc}"})

    @staticmethod
    def _restore(backup: bytes | None) -> None:
        """把内容真源恢复到上一次成功的状态。"""
        try:
            if backup is None:
                CONTENT.unlink(missing_ok=True)
            else:
                fd, tmp = tempfile.mkstemp(dir=str(STUDIO), prefix=".restore-", suffix=".json")
                with open(fd, "wb") as fh:
                    fh.write(backup)
                Path(tmp).replace(CONTENT)
        except OSError:
            pass  # 回滚失败不掩盖原始错误

    @staticmethod
    def _save_atomic(payload: dict[str, Any]) -> None:
        """先写临时文件再原子替换，避免写坏内容真源。"""
        fd, tmp = tempfile.mkstemp(dir=str(STUDIO), prefix=".content-", suffix=".json")
        try:
            with open(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
                fh.flush()
            Path(tmp).replace(CONTENT)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def log_message(self, fmt: str, *args: Any) -> None:
        # 保持简洁：只记录方法与路径，不打印敏感请求体
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def main() -> None:
    parser = argparse.ArgumentParser(description="NewsRadar 内容排版后台")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()

    httpd = ThreadingHTTPServer((args.host, args.port), StudioHandler)
    print(f"NewsRadar Studio → http://{args.host}:{args.port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止", flush=True)
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
