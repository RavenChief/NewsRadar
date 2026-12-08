import copy
import hashlib
import json

from writing_agent.audit import audit_text, rules_sha256
from writing_agent.models import validate_brief
from writing_agent.run_state import sha256_json


RULE_SKILLS = (
    "news-topic-scout",
    "news-evidence",
    "news-commentary-craft",
    "news-humanize",
    "news-writing-agent",
)


class RejectedTopic(Exception):
    pass


class AuditStructureError(RejectedTopic):
    def __init__(self, message, *, stage, response=None, raw=None, verdict=None):
        super().__init__(message)
        self.stage = stage
        self.response = copy.deepcopy(response)
        self.raw = copy.deepcopy(raw)
        self.verdict = copy.deepcopy(verdict)
        self.invalid_verdict = copy.deepcopy(verdict)
        self.error = message


class Pipeline:
    def __init__(self, client, skills, charter):
        self.client = client
        self.skills = skills
        self.charter = charter
        self.charter_hash = self._text_hash(charter)

    @staticmethod
    def _text_hash(value):
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def rule_hashes(self):
        self.charter_hash = self._text_hash(self.charter)
        return {
            "charter_sha256": self.charter_hash,
            "audit_rules_sha256": rules_sha256(),
            "skill_sha256": {
                name: self._text_hash(self.skills.load(name)) for name in RULE_SKILLS
            },
        }

    def _json(self, skill, payload, temperature=0.7):
        return self.client.call_json(
            self.skills.load(skill),
            json.dumps(payload, ensure_ascii=False),
            temperature=temperature,
        )

    def _text(self, skill, payload):
        response = self.client.call(
            self.skills.load(skill), json.dumps(payload, ensure_ascii=False)
        )
        if not isinstance(response, str) or not response.strip():
            raise RejectedTopic("模型文本响应无效: 必须为非空字符串")
        return response

    def _humanize(self, draft, issues, brief):
        return self._text(
            "news-humanize",
            {
                "draft": draft,
                "issues": issues,
                "charter": self.charter,
                "brief": brief,
            },
        )

    @staticmethod
    def _is_omission_category(value):
        normalized = value.strip().lower()
        return normalized.startswith(("missing", "omission")) or normalized.endswith(
            "omission"
        )

    def _normalize_gate(self, response, stage, draft, brief, prefix):
        if not isinstance(response, dict):
            raise RejectedTopic(f"{stage}响应结构无效: 必须为对象")
        if type(response.get("pass")) is not bool:
            raise RejectedTopic(f"{stage}响应结构无效: pass 必须为布尔值")
        if not isinstance(response.get("issues"), list):
            raise RejectedTopic(f"{stage}响应结构无效: issues 必须为数组")
        if response["pass"] is False and not response["issues"]:
            raise RejectedTopic(f"{stage}响应结构无效: pass=false 时 issues 不能为空")

        known_sources = {
            source.get("id")
            for source in brief.get("source_catalog", [])
            if isinstance(source, dict) and isinstance(source.get("id"), str)
        }
        raw = copy.deepcopy(response)
        raw["issues"] = []
        for index, issue in enumerate(response["issues"], start=1):
            if not isinstance(issue, dict):
                raise RejectedTopic(f"{stage}响应结构无效: issue 必须为对象")
            if not isinstance(issue.get("reason"), str) or not issue["reason"].strip():
                raise RejectedTopic(f"{stage}响应结构无效: issue.reason 必须为非空字符串")

            normalized = copy.deepcopy(issue)
            normalized["id"] = f"{prefix}{index:03d}"
            for field in ("category", "type"):
                if field in issue and (
                    not isinstance(issue[field], str) or not issue[field].strip()
                ):
                    raise RejectedTopic(
                        f"{stage}响应结构无效: {field} 必须为非空字符串"
                    )
                normalized.setdefault(field, "general")
            if any(
                self._is_omission_category(normalized[field])
                for field in ("category", "type")
            ):
                normalized["category"] = "omission"
                normalized["type"] = "omission"
            for field in ("sentence", "quote"):
                if field not in issue:
                    continue
                location = issue[field]
                if (
                    not isinstance(location, str)
                    or not location.strip()
                    or location not in draft
                ):
                    raise RejectedTopic(
                        f"{stage}响应结构无效: {field} 必须是当前正文中的非空原文"
                    )
            if "source_ids" in issue:
                source_ids = issue["source_ids"]
                if not isinstance(source_ids, list) or any(
                    not isinstance(source_id, str) or source_id not in known_sources
                    for source_id in source_ids
                ):
                    raise RejectedTopic(
                        f"{stage}响应结构无效: source_ids 必须只包含来源目录中的 ID"
                    )
            raw["issues"].append(normalized)
        return raw

    @staticmethod
    def _derive_result(raw, decisions=None):
        result = copy.deepcopy(raw)
        if decisions is None:
            kept = copy.deepcopy(raw["issues"])
        else:
            kept = [
                copy.deepcopy(issue)
                for issue in raw["issues"]
                if decisions[issue["id"]] == "keep"
            ]
        result["pass"] = not kept
        result["issues"] = kept
        return result

    def _apply_verdict(self, raw, response, stage):
        if not isinstance(response, dict) or set(response) != {"decisions"}:
            raise RejectedTopic(f"{stage}裁决结构无效: 只允许 decisions 字段")
        decisions = response["decisions"]
        if not isinstance(decisions, list):
            raise RejectedTopic(f"{stage}裁决结构无效: decisions 必须为数组")

        by_id = {}
        known_ids = {issue["id"] for issue in raw["issues"]}
        for decision in decisions:
            if not isinstance(decision, dict) or set(decision) != {
                "id",
                "decision",
                "reason",
            }:
                raise RejectedTopic(f"{stage}裁决结构无效: decision 字段不完整")
            issue_id = decision["id"]
            if not isinstance(issue_id, str) or issue_id not in known_ids:
                raise RejectedTopic(f"{stage}裁决结构无效: 包含未知问题 ID")
            if issue_id in by_id:
                raise RejectedTopic(f"{stage}裁决结构无效: 问题 ID 重复裁决")
            if not isinstance(decision["decision"], str) or decision["decision"] not in {
                "keep",
                "drop",
            }:
                raise RejectedTopic(f"{stage}裁决结构无效: decision 必须为 keep 或 drop")
            if not isinstance(decision["reason"], str) or not decision["reason"].strip():
                raise RejectedTopic(f"{stage}裁决结构无效: reason 必须为非空字符串")
            by_id[issue_id] = decision["decision"]
        if set(by_id) != known_ids or len(decisions) != len(known_ids):
            raise RejectedTopic(f"{stage}裁决结构无效: 每个问题 ID 必须恰好裁决一次")
        return self._derive_result(raw, by_id)

    def _verdict(self, draft, brief, factual):
        return self._json(
            "news-evidence",
            {
                "mode": "verdict",
                "draft": draft,
                "brief": brief,
                "issues": factual["issues"],
            },
            temperature=0.0,
        )

    def _audit(self, draft, brief):
        response = self._json(
            "news-evidence",
            {"mode": "audit", "draft": draft, "brief": brief},
            temperature=0.0,
        )
        try:
            raw = self._normalize_gate(response, "事实审校", draft, brief, "F")
        except RejectedTopic as error:
            raise AuditStructureError(
                str(error), stage="事实审校", response=response
            ) from error
        style = audit_text(draft)
        if not raw["issues"]:
            return raw, None, self._derive_result(raw), style
        verdict = self._verdict(draft, brief, raw)
        try:
            factual = self._apply_verdict(raw, verdict, "事实审校")
        except RejectedTopic as error:
            raise AuditStructureError(
                str(error),
                stage="事实审校",
                response=verdict,
                raw=raw,
                verdict=verdict,
            ) from error
        return raw, verdict, factual, style

    def _review(self, draft, brief, factual):
        payload = {
            "draft": draft,
            "brief": brief,
            "charter": self.charter,
            "factual": factual,
            "charter_sha256": self.rule_hashes()["charter_sha256"],
        }
        response = self._json(
            "news-writing-agent",
            {"mode": "review", **payload},
            temperature=0.0,
        )
        try:
            raw = self._normalize_gate(response, "主编审校", draft, brief, "R")
        except RejectedTopic as error:
            raise AuditStructureError(
                str(error), stage="主编审校", response=response
            ) from error
        if not raw["issues"]:
            return raw, None, self._derive_result(raw)
        verdict = self._json(
            "news-writing-agent",
            {"mode": "review_verdict", **payload, "review": raw},
            temperature=0.0,
        )
        try:
            review = self._apply_verdict(raw, verdict, "主编审校")
        except RejectedTopic as error:
            raise AuditStructureError(
                str(error),
                stage="主编审校",
                response=verdict,
                raw=raw,
                verdict=verdict,
            ) from error
        return raw, verdict, review

    @staticmethod
    def _blocked_review():
        return {"pass": False, "issues": [], "notes": ["事实或风格审校未通过"]}

    def _build_audit(
        self,
        draft,
        title,
        brief,
        raw_audit,
        factual_verdict,
        factual,
        raw_review,
        review_verdict,
        review,
        style,
    ):
        return {
            "raw_audit": raw_audit,
            "factual_verdict": factual_verdict,
            "factual": factual,
            "raw_review": raw_review,
            "review_verdict": review_verdict,
            "review": review,
            "style_issues": style,
            "brief": brief,
            **self.rule_hashes(),
            "script_sha256": self._text_hash(draft),
            "title_sha256": self._text_hash(title),
            "brief_sha256": sha256_json(brief),
        }

    def _structure_failure_audit(
        self,
        draft,
        title,
        brief,
        error,
        *,
        raw_audit=None,
        factual_verdict=None,
        factual=None,
        style=None,
    ):
        if style is None:
            style = audit_text(draft)
        if error.stage == "事实审校":
            raw_audit = copy.deepcopy(
                error.raw if error.raw is not None else error.response
            )
            factual_verdict = copy.deepcopy(error.verdict)
            factual = {
                "pass": False,
                "issues": [],
                "structure_error": error.error,
            }
            raw_review = None
            review_verdict = None
            review = self._blocked_review()
        else:
            raw_review = copy.deepcopy(
                error.raw if error.raw is not None else error.response
            )
            review_verdict = copy.deepcopy(error.verdict)
            review = {
                "pass": False,
                "issues": [],
                "structure_error": error.error,
            }
        return self._build_audit(
            draft,
            title,
            brief,
            raw_audit,
            factual_verdict,
            factual,
            raw_review,
            review_verdict,
            review,
            style,
        )

    def _finalize(self, draft, brief, title):
        for round_number in range(2):
            try:
                raw_audit, factual_verdict, factual, style = self._audit(draft, brief)
            except AuditStructureError as error:
                return draft, self._structure_failure_audit(
                    draft, title, brief, error
                )
            if factual["pass"] and not style:
                break
            if round_number == 0:
                draft = self._humanize(draft, factual["issues"] + style, brief)
                continue
            return draft, self._build_audit(
                draft,
                title,
                brief,
                raw_audit,
                factual_verdict,
                factual,
                None,
                None,
                self._blocked_review(),
                style,
            )

        try:
            raw_review, review_verdict, review = self._review(draft, brief, factual)
        except AuditStructureError as error:
            return draft, self._structure_failure_audit(
                draft,
                title,
                brief,
                error,
                raw_audit=raw_audit,
                factual_verdict=factual_verdict,
                factual=factual,
                style=style,
            )
        return draft, self._build_audit(
            draft,
            title,
            brief,
            raw_audit,
            factual_verdict,
            factual,
            raw_review,
            review_verdict,
            review,
            style,
        )

    def write_one(self, candidate, image):
        history = []
        if isinstance(candidate.get("history"), list):
            for item in candidate["history"]:
                if (
                    not isinstance(item, dict)
                    or item.get("eligible") is not True
                    or item.get("category") not in {"prior_report", "context"}
                ):
                    continue
                entry = copy.deepcopy(item)
                entry["id"] = f"H{len(history) + 1}"
                history.append(entry)
        candidate_input = copy.deepcopy(candidate)
        if "history" in candidate_input:
            candidate_input["history"] = copy.deepcopy(history)

        selection = self._json(
            "news-topic-scout",
            {"candidate": candidate_input, "image": image, "charter": self.charter},
        )
        if not isinstance(selection, dict):
            raise RejectedTopic("选题响应无效: 必须为对象")
        if selection.get("decision") == "reject":
            raise RejectedTopic(selection.get("reason") or "选题不通过")
        if selection.get("decision") != "pass":
            raise RejectedTopic("选题响应无效: decision 必须为 pass 或 reject")
        for field in ("selection_reason", "reader_interest", "china_relevance"):
            value = selection.get(field)
            if not isinstance(value, str) or not value.strip():
                raise RejectedTopic(f"选题响应无效: {field} 必须为非空字符串")

        brief = self._json(
            "news-evidence",
            {"mode": "brief", "candidate": candidate_input, "charter": self.charter},
        )
        if not isinstance(brief, dict):
            raise RejectedTopic("证据简报或评论设计结构无效: brief 必须为对象")
        brief["image"] = image
        brief["topic_id"] = candidate["topic_id"]
        brief["title"] = candidate["title"]
        brief["history"] = copy.deepcopy(history)
        brief["source_catalog"] = [
            {
                "id": f"S{index}",
                "source": title.get("source") or "",
                "title": title.get("title_zh") or title.get("title") or "",
                "url": title.get("url") or "",
            }
            for index, title in enumerate(candidate.get("titles", []), start=1)
        ]
        brief["source_catalog"].extend(
            {
                "id": entry["id"],
                "source": entry.get("source") or "",
                "title": entry.get("title") or "",
                "url": entry.get("url") or "",
                "published": entry.get("published") or "",
                "category": entry["category"],
                "body_sha256": entry.get("body_sha256") or "",
            }
            for entry in history
        )
        for field in ("selection_reason", "reader_interest", "china_relevance"):
            brief[field] = selection[field]

        design = self._json(
            "news-commentary-craft",
            {"mode": "design", "brief": brief, "charter": self.charter},
        )
        if not isinstance(design, dict):
            raise RejectedTopic("评论设计响应无效: 必须为对象")
        design_types = {
            "reader_impact": str,
            "observation_signals": list,
            "scenarios": dict,
            "humor_candidates": list,
            "core_conflict": str,
        }
        for field, expected_type in design_types.items():
            if field not in design:
                raise RejectedTopic(f"评论设计响应无效: 缺少字段 {field}")
            value = design[field]
            if not isinstance(value, expected_type):
                raise RejectedTopic(f"评论设计响应无效: {field} 类型无效")
            if expected_type is str and not value.strip():
                raise RejectedTopic(f"评论设计响应无效: {field} 必须为非空字符串")
            brief[field] = value

        try:
            errors = validate_brief(brief)
        except (AttributeError, TypeError) as error:
            raise RejectedTopic("证据简报或评论设计结构无效") from error
        if errors:
            raise RejectedTopic("证据简报或评论设计不完整: " + ";".join(errors))

        draft = self._text(
            "news-commentary-craft",
            {"mode": "draft", "brief": brief, "charter": self.charter},
        )
        draft = self._humanize(draft, audit_text(draft), brief)
        draft, audit = self._finalize(draft, brief, brief["title"])

        record = {
            "topic_id": brief["topic_id"],
            "title": brief["title"],
            "sources": candidate["sources"],
            "script": draft,
            "word_count": len(draft),
            "image": image,
        }
        return record, audit

    def revise_one(self, record, prior_audit, note):
        brief = prior_audit["brief"]
        draft = self._text(
            "news-commentary-craft",
            {
                "mode": "revise",
                "draft": record["script"],
                "note": note,
                "brief": brief,
                "charter": self.charter,
            },
        )
        draft = self._humanize(draft, audit_text(draft), brief)
        draft, audit = self._finalize(draft, brief, record["title"])

        record["script"] = draft
        record["word_count"] = len(draft)
        return record, audit

    @staticmethod
    def _complete_saved_result(result):
        return (
            isinstance(result, dict)
            and type(result.get("pass")) is bool
            and isinstance(result.get("issues"), list)
            and all(isinstance(issue, dict) for issue in result["issues"])
        )

    def recheck_one(self, record, prior_audit):
        if not isinstance(prior_audit, dict) or not isinstance(
            prior_audit.get("brief"), dict
        ):
            raise RejectedTopic("复检审校结构无效: 缺少 brief")
        brief = prior_audit["brief"]
        current_hashes = {
            **self.rule_hashes(),
            "script_sha256": self._text_hash(record["script"]),
            "title_sha256": self._text_hash(record["title"]),
            "brief_sha256": sha256_json(brief),
        }
        complete = (
            all(
                key in prior_audit
                for key in (
                    "raw_audit",
                    "factual_verdict",
                    "raw_review",
                    "review_verdict",
                )
            )
            and self._complete_saved_result(prior_audit.get("factual"))
            and self._complete_saved_result(prior_audit.get("review"))
            and isinstance(prior_audit.get("style_issues"), list)
            and all(
                isinstance(issue, dict) for issue in prior_audit.get("style_issues", [])
            )
        )
        if complete and all(
            prior_audit.get(field) == value for field, value in current_hashes.items()
        ):
            return record, copy.deepcopy(prior_audit)

        raw_audit = None
        factual_verdict = None
        factual = None
        style = None
        try:
            raw_audit, factual_verdict, factual, style = self._audit(
                record["script"], brief
            )
            if factual["pass"] and not style:
                raw_review, review_verdict, review = self._review(
                    record["script"], brief, factual
                )
            else:
                raw_review = None
                review_verdict = None
                review = self._blocked_review()
        except AuditStructureError as error:
            return record, self._structure_failure_audit(
                record["script"],
                record["title"],
                brief,
                error,
                raw_audit=raw_audit,
                factual_verdict=factual_verdict,
                factual=factual,
                style=style,
            )
        audit = self._build_audit(
            record["script"],
            record["title"],
            brief,
            raw_audit,
            factual_verdict,
            factual,
            raw_review,
            review_verdict,
            review,
            style,
        )
        return record, audit
