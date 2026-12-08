import copy
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from writing_agent.llm import LazyLLMClient
from writing_agent.deepseek import SkillLoader
from writing_agent.history import (
    eligible_history,
    history_markdown,
    research_history,
)
from writing_agent.images import (
    apply_visual_review,
    download_real_image,
    import_user_image,
)
from writing_agent.pipeline import Pipeline, RejectedTopic
from writing_agent.publish import publish
from writing_agent.run_state import (
    create_run,
    load_state,
    parse_selection,
    save_state,
    sha256_json,
    snapshot_inputs,
    transition,
    verify_snapshots,
)
from writing_agent.selection import build_candidates, candidates_markdown
from writing_agent.store import read_json, write_json_atomic, write_text_atomic

from newsradar_core import load_env_file


def _deepseek_keywords(client):
    def build(title):
        system = (
            "你是新闻检索助手。把标题改写成 3 到 5 个中文检索关键词，"
            "用空格分隔；只输出关键词本身，不要标点、解释或换行。"
        )
        raw = client.call(system, f"标题：{title}", temperature=0.2)
        terms = []
        for token in raw.replace("，", " ").replace(",", " ").split():
            token = token.strip("、，。！？：；“”‘’()（）[]【】")
            if len(token) >= 2 and token not in terms:
                terms.append(token)
        return [" ".join(terms[:5])] if terms else []

    return build


def _all_passed(audits):
    items = audits.get("items") or {}
    return len(items) == 1 and all(
        (audit.get("factual") or {}).get("pass") is True
        and (audit.get("review") or {}).get("pass") is True
        and not audit.get("style_issues", [])
        for audit in items.values()
    )


def _empty_audits():
    return {
        "all_passed": False,
        "batch_complete": False,
        "approved_by_user": False,
        "items": {},
    }


class AgentServices:
    def __init__(
        self,
        root,
        pipeline,
        picker,
        downloader=download_real_image,
        history_provider=None,
        history_fetcher=None,
        keyword_provider=None,
    ):
        self.root = Path(root)
        self.pipeline = pipeline
        self.picker = picker
        self.downloader = downloader
        self.history_provider = history_provider
        self.history_fetcher = history_fetcher
        self.keyword_provider = keyword_provider

    @classmethod
    def default(cls):
        load_env_file()
        from gen_script_deep import pick_interesting_topics

        charter = (
            Path(__file__).parent / "charter" / "author-charter.md"
        ).read_text(encoding="utf-8")
        client = LazyLLMClient()
        pipeline = Pipeline(client, SkillLoader(), charter)
        return cls(
            Path("."),
            pipeline,
            pick_interesting_topics,
            keyword_provider=_deepseek_keywords(client),
        )

    def _save(self, out, records, audits, rejects):
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        audits["batch_complete"] = len(records) == 1
        audits["all_passed"] = audits["batch_complete"] and _all_passed(audits)
        audits.setdefault("approved_by_user", False)
        blocked_audits = {
            **audits,
            "all_passed": False,
            "batch_complete": False,
            "approved_by_user": False,
        }
        write_json_atomic(out / "audit.json", blocked_audits)
        write_json_atomic(out / "rejected.json", rejects)
        lines = []
        for index, record in enumerate(records, start=1):
            lines.extend([f"## {index}. {record['title']}", "", record["script"], ""])
        write_text_atomic(out / "draft.md", "\n".join(lines))
        write_json_atomic(out / "draft.json", records)
        write_json_atomic(out / "audit.json", audits)

    def _decision(self, image):
        if not sys.stdin.isatty():
            return None
        subprocess.run(["open", image["local_path"]], check=False)
        approved = input("图片与主题直接相关？[y/N] ").strip().lower() == "y"
        description = input("图片实际内容：").strip() if approved else ""
        return {"approved": approved, "description": description}

    def _load_reviews(self, out):
        path = out / "image-review.json"
        return path, (read_json(path) if path.exists() else {})

    def _load_decisions(self, path):
        decisions = read_json(path) if path else {}
        if not isinstance(decisions, dict):
            raise ValueError("图片决定必须是按 topic_id 索引的对象")
        for decision in decisions.values():
            if not isinstance(decision, dict) or type(decision.get("approved")) is not bool:
                raise ValueError("图片决定的 approved 必须为布尔值")
        return decisions

    def _candidates(self, out):
        payload = read_json(out / "candidates.json")
        candidates = payload.get("candidates")
        if not isinstance(candidates, list):
            raise ValueError("候选快照结构无效")
        return payload, candidates

    def _history(self, out):
        return read_json(out / "history.json")

    def _obtain_image(
        self, candidate, out, review_path, reviews, decisions, image_file=None
    ):
        topic_id = candidate["topic_id"]
        if topic_id not in reviews:
            article_url = candidate["titles"][0]["url"]
            try:
                if image_file:
                    reviews[topic_id] = import_user_image(
                        image_file, article_url, out / "images" / topic_id
                    )
                else:
                    reviews[topic_id] = self.downloader(
                        article_url, out / "images" / topic_id
                    )
            except (ValueError, OSError) as error:
                raise RejectedTopic(str(error)) from error
            write_json_atomic(review_path, reviews)
        decision = decisions.get(topic_id) or self._decision(reviews[topic_id])
        if decision is None:
            return None
        image = apply_visual_review(
            reviews[topic_id],
            decision["approved"],
            decision["description"],
        )
        write_json_atomic(review_path, reviews)
        return image

    def propose(self, args):
        if type(args.count) is not int or args.count != 20:
            raise ValueError("候选数量必须固定为 20")
        out, state = create_run(self.root, args.date)
        state["requested_count"] = args.count
        save_state(out, state)
        input_hashes = snapshot_inputs(self.root, out)
        inputs = out / "inputs"
        diff_path = inputs / "clusters-hybrid-diff.json"
        summary_path = inputs / "summary-zh.json"
        payload = build_candidates(
            read_json(inputs / "clusters-hybrid.json"),
            read_json(inputs / "daily-digest-zh.json"),
            self.picker,
            count=args.count,
            diff_clusters=read_json(diff_path) if diff_path.exists() else [],
            summary_map=read_json(summary_path) if summary_path.exists() else {},
        )
        write_json_atomic(out / "candidates.json", payload)
        markdown = candidates_markdown(payload)
        write_text_atomic(out / "candidates.md", markdown)
        state.update(
            candidate_count=payload["actual_count"],
            shortfall=payload["shortfall"],
            selected_ids=payload["selected_ids"],
            input_sha256=input_hashes,
            candidates_sha256=sha256_json(payload),
        )
        transition(out, state, "proposed")
        print(markdown)
        print(f"\n运行目录：{out}")
        print("请选择 5 个候选序号，再执行 research；本阶段未写评论、未下载图片。")
        return 0

    def research(self, args):
        out = Path(args.draft)
        state = load_state(out)
        verify_snapshots(out, state)
        if state["stage"] not in {"proposed", "researched"}:
            raise ValueError(f"当前运行阶段 {state['stage']} 不能执行历史核查")
        selected = parse_selection(
            args.select, state["candidate_count"], 5, label="短名单选择"
        )
        if state["stage"] == "researched":
            if state["shortlist"] != selected:
                raise ValueError("历史核查已完成，不能静默替换原短名单")
            print(history_markdown(self._history(out)))
            return 0

        _, candidates = self._candidates(out)
        shortlisted = [copy.deepcopy(candidates[index - 1]) for index in selected]
        payload = research_history(
            shortlisted,
            provider=self.history_provider,
            fetcher=self.history_fetcher,
            cache_path=out / "history-cache.json",
            keyword_provider=self.keyword_provider,
        )
        write_json_atomic(out / "history.json", payload)
        markdown = history_markdown(payload)
        write_text_atomic(out / "history.md", markdown)
        state["shortlist"] = selected
        state["shortlist_topic_ids"] = [item["topic_id"] for item in shortlisted]
        state["history_time_scope"] = payload["time_scope"]
        state["history_sha256"] = sha256_json(payload)
        transition(out, state, "researched")
        print(markdown)
        print("\n请按上方五题顺序最终选择 1 题，再执行 run --select <1-5>。")
        return 0

    def _archive_attempt(self, out, state):
        draft_path = out / "draft.json"
        if not draft_path.exists():
            return
        previous = state.get("final_selection") or {}
        attempt = out / "attempts" / (
            f"{previous.get('topic_id') or 'unknown'}-{uuid.uuid4().hex[:8]}"
        )
        attempt.mkdir(parents=True, exist_ok=False)
        for name in ("draft.json", "draft.md", "audit.json"):
            source = out / name
            if source.exists():
                shutil.copy2(source, attempt / name)
                source.unlink()
        if (out / "rejected.json").exists():
            shutil.copy2(out / "rejected.json", attempt / "rejected.json")
        if (out / "image-review.json").exists():
            shutil.copy2(out / "image-review.json", attempt / "image-review.json")

    def _reject_final(self, out, state, candidate, reasons):
        path = out / "rejected.json"
        rejects = read_json(path) if path.exists() else []
        rejects.append(
            {
                "topic_id": candidate["topic_id"],
                "title": candidate["title"],
                "reasons": reasons,
            }
        )
        write_json_atomic(path, rejects)
        if not (out / "audit.json").exists():
            write_json_atomic(out / "audit.json", _empty_audits())
        transition(out, state, "rejected")
        return 1

    def _finish_audit(self, out, state, records, audits, rejects):
        accepted = {record.get("topic_id") for record in records}
        rejects = [
            item for item in rejects if item.get("topic_id") not in accepted
        ]
        self._save(out, records, audits, rejects)
        passed = audits["all_passed"]
        transition(out, state, "ready" if passed else "needs_human")
        return 0 if passed else 1

    def run(self, args):
        out = Path(args.draft)
        state = load_state(out)
        allowed = {
            "researched",
            "selected",
            "image_pending",
            "auditing",
            "needs_human",
            "rejected",
            "ready",
        }
        if state["stage"] not in allowed:
            raise ValueError(f"当前运行阶段 {state['stage']} 不能执行最终写作")
        verify_snapshots(out, state, require_history=True)
        if len(state["shortlist"]) != 5:
            raise ValueError("最终写作前必须完成恰好 5 题的历史核查")
        shortlist_index = parse_selection(args.select, 5, 1, label="最终选择")[0]
        previous = state.get("final_selection") or {}
        same_choice = not previous or previous.get("shortlist_index") == shortlist_index

        if state["stage"] == "ready":
            if not same_choice:
                raise ValueError("稿件已就绪；如需改选，请先明确修订或另建运行")
            return 0
        image_file = getattr(args, "image_file", None)
        if state["stage"] in {"needs_human", "rejected"} and same_choice:
            if image_file or (
                state["stage"] == "needs_human"
                and not (out / "draft.json").exists()
            ):
                transition(out, state, "selected")
            else:
                return 1
        if state["stage"] in {"image_pending", "selected", "auditing"} and not same_choice:
            raise ValueError("最终选择已锁定，不能在处理中静默换题")
        if state["stage"] in {"needs_human", "rejected"} and not same_choice:
            self._archive_attempt(out, state)
            state["final_selection"] = None
            transition(out, state, "selected")
        elif state["stage"] == "researched":
            transition(out, state, "selected")

        _, candidates = self._candidates(out)
        candidate_index = state["shortlist"][shortlist_index - 1]
        candidate = copy.deepcopy(candidates[candidate_index - 1])
        if state.get("final_selection") is None:
            state["final_selection"] = {
                "shortlist_index": shortlist_index,
                "candidate_index": candidate_index,
                "topic_id": candidate["topic_id"],
            }
            save_state(out, state)
        history = self._history(out)
        candidate["history"] = eligible_history(history, candidate["topic_id"])

        if state["stage"] == "auditing" and (out / "draft.json").exists():
            records = read_json(out / "draft.json")
            audits = read_json(out / "audit.json")
            rejects = (
                read_json(out / "rejected.json")
                if (out / "rejected.json").exists()
                else []
            )
            return self._finish_audit(out, state, records, audits, rejects)

        review_path, reviews = self._load_reviews(out)
        decisions = self._load_decisions(args.image_decisions)
        try:
            image = self._obtain_image(
                candidate,
                out,
                review_path,
                reviews,
                decisions,
                image_file=image_file,
            )
        except RejectedTopic as error:
            return self._reject_final(out, state, candidate, [str(error)])
        if image is None:
            transition(out, state, "image_pending")
            return 2
        if image.get("verified") is not True:
            return self._reject_final(out, state, candidate, ["真图下载或格式校验未通过"])
        if image.get("visual_verified") is not True:
            return self._reject_final(out, state, candidate, ["真图内容未通过"])

        if state["stage"] != "auditing":
            transition(out, state, "auditing")
        try:
            record, audit = self.pipeline.write_one(candidate, image)
        except RejectedTopic as error:
            return self._reject_final(out, state, candidate, [str(error)])
        except Exception:
            transition(out, state, "needs_human")
            raise

        rejects = read_json(out / "rejected.json") if (out / "rejected.json").exists() else []
        return self._finish_audit(
            out,
            state,
            [record],
            {"items": {record["topic_id"]: audit}},
            rejects,
        )

    def revise(self, args):
        out = Path(args.draft)
        state = load_state(out)
        if state["stage"] not in {"ready", "needs_human"}:
            raise ValueError("只有已生成完整审校记录的稿件才能修订")
        verify_snapshots(out, state, require_history=True)
        records = read_json(out / "draft.json")
        audits = read_json(out / "audit.json")
        if args.index != 1 or len(records) != 1:
            raise IndexError("评论序号不存在；本次运行只允许最终入选的一篇")
        topic_id = records[0]["topic_id"]
        if state["final_selection"]["topic_id"] != topic_id:
            raise ValueError("最终选择与草稿不一致")
        record, audit = self.pipeline.revise_one(
            records[0], audits["items"][topic_id], args.note
        )
        records[0] = record
        audits["items"] = {topic_id: audit}
        audits["approved_by_user"] = False
        rejects = read_json(out / "rejected.json") if (out / "rejected.json").exists() else []
        transition(out, state, "auditing")
        return self._finish_audit(out, state, records, audits, rejects)

    def recheck(self, args):
        out = Path(args.draft)
        state = load_state(out)
        if state["stage"] not in {"ready", "needs_human"}:
            raise ValueError("只有已生成完整审校记录的稿件才能复检")
        verify_snapshots(out, state, require_history=True)
        records = read_json(out / "draft.json")
        audits = read_json(out / "audit.json")
        if len(records) != 1:
            raise ValueError("复检要求最终一篇草稿")
        topic_id = records[0]["topic_id"]
        before = records[0]["script"]
        record, audit = self.pipeline.recheck_one(
            records[0], audits["items"][topic_id]
        )
        if record["script"] != before:
            raise ValueError("复检不得修改正文")
        records[0] = record
        audits["items"] = {topic_id: audit}
        audits["approved_by_user"] = False
        rejects = read_json(out / "rejected.json") if (out / "rejected.json").exists() else []
        transition(out, state, "auditing")
        return self._finish_audit(out, state, records, audits, rejects)

    def publish(self, args):
        if args.approved_by_user is not True:
            raise PermissionError("缺少用户明确批准：请提供 --approved-by-user")
        out = Path(args.draft)
        state = load_state(out)

        def builder(root):
            env = {**os.environ, "NEWS_DATE": state["date"]}
            command = (
                [sys.executable, "__build-daily"]
                if getattr(sys, "frozen", False)
                else [sys.executable, "build_daily.py"]
            )
            subprocess.run(command, cwd=root, env=env, check=True)

        return publish(out, args.approved_by_user, builder, self.root)
