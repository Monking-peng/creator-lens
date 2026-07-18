import asyncio
import json
import re
from datetime import date
from difflib import SequenceMatcher
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pypinyin import Style, lazy_pinyin

from creator_lens.models import VideoRecord
from creator_lens.settings import Settings


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=160)
    replacement: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=240)
    confidence: float = Field(ge=0, le=1)


class ReviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=8, max_length=64)
    topic: str | None = Field(default=None, min_length=1, max_length=120)
    corrected_text: str = Field(min_length=1, max_length=500)
    corrected_excerpt: str = Field(min_length=1, max_length=800)
    corrections: list[Correction] = Field(default_factory=list, max_length=12)
    content_type: Literal[
        "evergreen_claim",
        "method",
        "personal_experience",
        "temporary_notice",
        "promotion",
        "filler",
        "noise",
        "uncertain",
    ]
    temporal_status: Literal["evergreen", "current", "expired", "unknown"]
    knowledge_value: float = Field(ge=0, le=1)
    action: Literal["publish", "hide", "review"]
    reason: str = Field(min_length=1, max_length=300)
    confidence: float = Field(ge=0, le=1)


class ReviewBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ReviewItem] = Field(max_length=20)


class ContentReviewer:
    """Conservatively correct ASR text and gate low-value claims before publishing."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def review_claims(
        self,
        video: VideoRecord,
        claims: list[dict[str, Any]],
        profile: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        if not claims:
            return []

        fallback = self._fallback_review(claims, reviewed_by="local-review-rules")
        if not self.settings.content_review_enabled or not self.settings.llm_api_key:
            return fallback

        prepared_claims = [_prepare_claim_for_ai(claim) for claim in claims]
        try:
            batch = await self._request_review(video, prepared_claims, profile)
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, ValidationError):
            return self._fallback_review(claims, reviewed_by="local-review-fallback")

        by_id = {item.id: item for item in batch.items}
        prepared_by_id = {claim["id"]: claim for claim in prepared_claims}
        allowed_topics = _profile_topics(profile)
        reviewed: list[dict[str, Any]] = []
        for claim in claims:
            item = by_id.get(claim["id"])
            prepared = prepared_by_id[claim["id"]]
            if item is None or not _review_item_matches_claim(prepared, item):
                reviewed.extend(self._fallback_review([claim], reviewed_by="local-review-fallback"))
                continue
            published = self._apply_ai_review(
                prepared, item, allowed_topics
            )
            if published is not None:
                reviewed.append(published)
        return reviewed

    async def _request_review(
        self,
        video: VideoRecord,
        claims: list[dict[str, Any]],
        profile: dict[str, Any] | None,
    ) -> ReviewBatch:
        payload = {
            "current_date": date.today().isoformat(),
            "video": {
                "title": video.title,
                "published_at": video.published_at.isoformat() if video.published_at else None,
            },
            "creator_profile": {
                "domains": (profile or {}).get("domains", []),
                "recurring_topics": (profile or {}).get("recurring_topics", []),
                "terminology": (profile or {}).get("terminology", []),
            },
            "candidates": [
                {
                    "id": claim["id"],
                    "suggested_topic": claim.get("topic"),
                    "text": claim["text"],
                    "excerpt": claim["excerpt"],
                    "start_seconds": claim.get("start_seconds"),
                }
                for claim in claims
            ],
        }
        system_prompt = (
            "你是语音转录纠错与知识价值审查器。请按照JSON格式输出。"
            "你不能改写说话者观点，只能修正有上下文充分支持的同音字、近音字、专有名词和明显断句错误。"
            "必须保留原有口语、粗话、语气、修辞、人称和表达风格；不得为了更书面、更简洁、"
            "更专业或平台合规而润色，不得补充原文未说出的条件、术语或事实。"
            "原文不确定时必须保持原样。每个输入id必须且只能输出一次，不得生成新观点。"
            "长期有效的观点和方法可publish；直播预告、预约、报名、促销、引流、时效性通知、"
            "口头填充和无完整语义内容必须hide；无法可靠判断则review。"
            "temporary_notice和promotion即使曾经有效，也不进入长期知识资料库。"
            "corrected_excerpt只做与corrected_text一致的必要纠错，不得摘要。"
            "若creator_profile.recurring_topics非空，topic必须从该数组中原样选择最匹配的一项；"
            "不得生成新主题或输出零碎词语。若没有任何匹配项则输出“核心观点”。"
            "输出对象只能包含items数组，数组元素严格包含：id、topic、corrected_text、corrected_excerpt、"
            "corrections、content_type、temporal_status、knowledge_value、action、reason、confidence。"
            "corrections元素严格包含source、replacement、reason、confidence。"
            "content_type只能是evergreen_claim、method、personal_experience、temporary_notice、"
            "promotion、filler、noise、uncertain之一；temporal_status只能是evergreen、current、"
            "expired、unknown之一；action只能是publish、hide、review之一。"
            "knowledge_value、confidence以及corrections中的confidence必须是0到1之间的JSON数字，"
            "不得使用null、none或字符串。"
        )
        request_body = {
            "model": self.settings.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": "审查以下候选内容，并严格返回JSON：\n"
                    + json.dumps(payload, ensure_ascii=False),
                },
            ],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "max_completion_tokens": 6000,
        }
        endpoint = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {self.settings.llm_api_key}"}
        last_error: httpx.HTTPError | None = None
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds) as client:
                    response = await client.post(endpoint, headers=headers, json=request_body)
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                raw = json.loads(_strip_json_fence(content))
                return ReviewBatch.model_validate(_normalize_review_payload(raw, claims))
            except httpx.HTTPStatusError as exc:
                last_error = exc
                if attempt or exc.response.status_code not in {408, 429, 500, 502, 503, 504}:
                    raise
            except httpx.RequestError as exc:
                last_error = exc
                if attempt:
                    raise
            await asyncio.sleep(1.5)
        if last_error:
            raise last_error
        raise RuntimeError("AI review did not return a result")

    def _apply_ai_review(
        self,
        claim: dict[str, Any],
        item: ReviewItem,
        allowed_topics: list[str] | None = None,
    ) -> dict[str, Any] | None:
        local_type, _, _, _ = _local_classification(
            f"{claim['text']}\n{claim['excerpt']}"
        )
        if (
            local_type in {"temporary_notice", "promotion", "filler", "noise"}
            or item.action != "publish"
            or item.knowledge_value < self.settings.content_review_min_knowledge_value
            or item.content_type
            in {"temporary_notice", "promotion", "filler", "noise", "uncertain"}
        ):
            return None

        prepared_text = claim["text"]
        prepared_excerpt = claim["excerpt"]
        original_text = claim.get("_original_text", prepared_text)
        original_excerpt = claim.get("_original_excerpt", prepared_excerpt)
        local_corrections = claim.get("_local_corrections", [])
        protected_terms = {correction["replacement"] for correction in local_corrections}
        model_corrections = [
            correction
            for correction in item.corrections
            if correction.source not in protected_terms
            and _is_conservative_model_correction(correction)
        ]
        corrected_text = _safe_correction(
            prepared_text, item.corrected_text, model_corrections
        )
        corrected_excerpt = _safe_correction(
            prepared_excerpt, item.corrected_excerpt, model_corrections
        )
        accepted_model_corrections = [
            correction.model_dump()
            for correction in model_corrections
            if correction.confidence >= 0.85
            and (
                correction.source in prepared_text
                or correction.source in prepared_excerpt
            )
        ]
        accepted_corrections = _deduplicate_corrections(
            local_corrections + accepted_model_corrections
        )
        review_reason = item.reason
        for correction in accepted_corrections:
            review_reason = review_reason.replace(
                correction["source"], correction["replacement"]
            )
        result = {key: value for key, value in claim.items() if not key.startswith("_")}
        result.update(
            {
                "topic": _resolve_topic(
                    item.topic, allowed_topics or [], claim.get("topic")
                ),
                "text": corrected_text,
                "excerpt": corrected_excerpt,
                "original_text": original_text,
                "original_excerpt": original_excerpt,
                "content_type": item.content_type,
                "temporal_status": item.temporal_status,
                "knowledge_value": item.knowledge_value,
                "review_status": "ai_reviewed",
                "review_reason": review_reason,
                "corrections": accepted_corrections,
                "reviewed_by": self.settings.llm_model,
                "confidence": round(
                    min(0.98, claim["confidence"] * 0.45 + item.confidence * 0.55), 3
                ),
            }
        )
        return result

    def _fallback_review(
        self, claims: list[dict[str, Any]], reviewed_by: str
    ) -> list[dict[str, Any]]:
        reviewed: list[dict[str, Any]] = []
        for claim in claims:
            original_text = claim["text"]
            original_excerpt = claim["excerpt"]
            corrected_text, corrections = _apply_contextual_fixes(original_text)
            corrected_excerpt, excerpt_corrections = _apply_contextual_fixes(original_excerpt)
            merged_corrections = _deduplicate_corrections(corrections + excerpt_corrections)
            content_type, temporal_status, knowledge_value, reason = _local_classification(
                f"{corrected_text}\n{corrected_excerpt}"
            )
            if content_type in {"temporary_notice", "promotion", "filler", "noise"}:
                continue
            result = dict(claim)
            result.update(
                {
                    "text": corrected_text,
                    "excerpt": corrected_excerpt,
                    "original_text": original_text,
                    "original_excerpt": original_excerpt,
                    "content_type": content_type,
                    "temporal_status": temporal_status,
                    "knowledge_value": knowledge_value,
                    "review_status": "local_reviewed",
                    "review_reason": reason,
                    "corrections": merged_corrections,
                    "reviewed_by": reviewed_by,
                }
            )
            reviewed.append(result)
        return reviewed


TEMPORARY_NOTICE = re.compile(
    r"(?:直播|开播|连麦|预约|报名|截止|今晚|明晚|本周|下周|"
    r"\d{1,2}月\d{1,2}[日号]|[一二三四五六七八九十]{1,3}月"
    r"[一二三四五六七八九十]{1,3}[日号])"
)
CALL_TO_ACTION = re.compile(r"(?:视频下方|评论区|私信|点链接|点击|约一下|预约|报名)")
PROMOTION = re.compile(r"(?:购买|下单|优惠|折扣|橱窗|课程报名|付费群|咨询服务)")
FILLER = re.compile(r"^(?:嗯+|啊+|呃+|然后呢|对吧|是不是|感谢大家|谢谢大家)[。！？!?]*$")
ENGAGEMENT_BANTER = re.compile(
    r"(?:请让我看到满屏|小黑子|动态对喷|别爱我没结果|君子报仇十年不晚)"
)
DANGLING_CLAUSE = re.compile(
    r"(?:而是|就是|那就是|因为|所以|但是|如果|然后|以及|并且)[^，。！？!?；;]{0,2}[。！？!?]*$"
)
RHETORICAL_INSULT = re.compile(
    r"(?:寄生虫|蠢货|废物|傻子|窝囊废)[^，。；;]{0,8}[吗呢？?][。！？!?]*$"
)


def _local_classification(text: str) -> tuple[str, str, float, str]:
    if TEMPORARY_NOTICE.search(text) and CALL_TO_ACTION.search(text):
        return "temporary_notice", "expired", 0.08, "检测到日期、直播或预约等临时通知"
    if PROMOTION.search(text) and CALL_TO_ACTION.search(text):
        return "promotion", "unknown", 0.08, "检测到购买、报名或引流信息"
    if ENGAGEMENT_BANTER.search(text):
        return "filler", "unknown", 0.05, "内容属于互动口号或与长期观点无关的玩笑"
    if FILLER.fullmatch(text.strip()):
        return "filler", "unknown", 0.05, "内容属于口头填充或结束语"
    if DANGLING_CLAUSE.search(text.strip()):
        return "noise", "unknown", 0.05, "句子以未完成的转折或连接结构结束"
    if RHETORICAL_INSULT.search(text.strip()):
        return "noise", "unknown", 0.08, "内容是缺少独立知识信息的辱骂式反问"
    if len(re.sub(r"\W+", "", text)) < 12:
        return "noise", "unknown", 0.1, "内容过短，缺少可独立理解的观点"
    return "evergreen_claim", "unknown", 0.72, "通过本地保守规则初筛"


def _prepare_claim_for_ai(claim: dict[str, Any]) -> dict[str, Any]:
    original_text = claim["text"]
    original_excerpt = claim["excerpt"]
    corrected_text, corrections = _apply_contextual_fixes(original_text)
    corrected_excerpt, excerpt_corrections = _apply_contextual_fixes(original_excerpt)
    prepared = dict(claim)
    prepared.update(
        {
            "text": corrected_text,
            "excerpt": corrected_excerpt,
            "_original_text": original_text,
            "_original_excerpt": original_excerpt,
            "_local_corrections": _deduplicate_corrections(
                corrections + excerpt_corrections
            ),
        }
    )
    return prepared


def _apply_contextual_fixes(text: str) -> tuple[str, list[dict[str, Any]]]:
    replacements: list[tuple[re.Pattern[str], str, str]] = [
        (re.compile(r"成绩上线"), "成绩上限", "学习成绩语境中的同音字纠错"),
        (
            re.compile(r"装逼挂门(?=最后|的)"),
            "装逼门槛",
            "固定搭配“门槛”在快速口语中的明显误听",
        ),
        (
            re.compile(r"最强版(?=[^。！？!?]{0,16}最短板)"),
            "最强板",
            "与同句中的“最短板”构成对照",
        ),
        (
            re.compile(r"清醒的知道"),
            "清醒地知道",
            "副词修饰动词时使用“地”的机械语法纠错",
        ),
        (
            re.compile(r"(?<=(?:学生|老师|家长))反亏"),
            "反馈",
            "学生、老师、家长的评价语境中为“反馈”的近音字误听",
        ),
    ]
    corrected = text
    corrections: list[dict[str, Any]] = []
    for pattern, replacement, reason in replacements:
        for match in list(pattern.finditer(corrected)):
            corrections.append(
                {
                    "source": match.group(0),
                    "replacement": replacement,
                    "reason": reason,
                    "confidence": 0.97,
                }
            )
        corrected = pattern.sub(replacement, corrected)
    return corrected, corrections


def _safe_correction(original: str, _proposed: str, corrections: list[Correction]) -> str:
    applicable = [
        correction
        for correction in corrections
        if correction.confidence >= 0.85 and correction.source in original
    ]
    if not applicable:
        return original
    expected = original
    for correction in applicable:
        expected = expected.replace(correction.source, correction.replacement)
    # Build the published text from individually accepted edits. Returning the
    # model's whole rewritten sentence would let one rejected style change leak
    # through beside an otherwise valid typo correction.
    return expected


def _review_item_matches_claim(claim: dict[str, Any], item: ReviewItem) -> bool:
    """Reject shifted IDs or a model response that reviewed a neighboring claim."""

    source = re.sub(r"\s+", "", claim["text"])
    proposed = re.sub(r"\s+", "", item.corrected_text)
    if not source or not proposed:
        return False
    length_ratio = len(proposed) / len(source)
    similarity = SequenceMatcher(None, source, proposed).ratio()
    return 0.65 <= length_ratio <= 1.35 and similarity >= 0.62


STYLE_REWRITE_REASON = re.compile(
    r"(?:润色|更简|精炼|书面|正式|专业|平台合规|传播|调性|风格|"
    r"术语化|增强|强化|人称|指令性|冗余|精简|更自然|更真实|标准化|"
    r"俚语|贬义|同义)"
)
PHONETIC_REASON = re.compile(r"(?:同音|近音|误听|错字|ASR|语音|转录)")
MECHANICAL_REASON = re.compile(r"(?:语法|助词|标点|断句|缺字|漏字|数字|单位)")


def _is_conservative_model_correction(correction: Correction) -> bool:
    """Accept only mechanical or phonetically plausible edits, never rewrites."""

    source = correction.source.strip()
    replacement = correction.replacement.strip()
    if not source or not replacement or source == replacement:
        return False
    if STYLE_REWRITE_REASON.search(correction.reason):
        return False

    source_lexical = _lexical_text(source)
    replacement_lexical = _lexical_text(replacement)
    if source_lexical == replacement_lexical:
        return bool(MECHANICAL_REASON.search(correction.reason))

    source_core, replacement_core = _changed_core(source_lexical, replacement_lexical)
    changed_size = len(source_core) + len(replacement_core)
    if not source_core or not replacement_core:
        return False

    if (
        MECHANICAL_REASON.search(correction.reason)
        and len(source_core) == len(replacement_core) == 1
        and source_core in "的地得"
        and replacement_core in "的地得"
    ):
        return True
    if (
        PHONETIC_REASON.search(correction.reason)
        and len(source_core) == len(replacement_core)
        and changed_size <= 8
    ):
        return _phonetic_similarity(source_core, replacement_core) >= 0.64
    return False


def _lexical_text(value: str) -> str:
    return "".join(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]+", value)).lower()


def _changed_core(left: str, right: str) -> tuple[str, str]:
    prefix = 0
    while prefix < min(len(left), len(right)) and left[prefix] == right[prefix]:
        prefix += 1

    left_end = len(left)
    right_end = len(right)
    while (
        left_end > prefix
        and right_end > prefix
        and left[left_end - 1] == right[right_end - 1]
    ):
        left_end -= 1
        right_end -= 1
    return left[prefix:left_end], right[prefix:right_end]


def _phonetic_similarity(left: str, right: str) -> float:
    left_pinyin = "".join(lazy_pinyin(left, style=Style.NORMAL, errors="default"))
    right_pinyin = "".join(lazy_pinyin(right, style=Style.NORMAL, errors="default"))
    if not left_pinyin or not right_pinyin:
        return 0.0
    return SequenceMatcher(None, left_pinyin, right_pinyin).ratio()


def _deduplicate_corrections(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        key = (item["source"], item["replacement"])
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


CONTENT_TYPES = {
    "evergreen_claim",
    "method",
    "personal_experience",
    "temporary_notice",
    "promotion",
    "filler",
    "noise",
    "uncertain",
}
TEMPORAL_STATUSES = {"evergreen", "current", "expired", "unknown"}
REVIEW_ACTIONS = {"publish", "hide", "review"}


def _normalize_review_payload(
    raw: Any,
    claims: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Coerce common model-format slips into a conservative, valid review payload."""

    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        raise ValueError("AI review payload must contain an items array")

    candidates = {claim["id"]: claim for claim in claims}
    normalized: list[dict[str, Any]] = []
    for item in raw["items"][:20]:
        if not isinstance(item, dict):
            continue
        identifier = item.get("id")
        claim = candidates.get(identifier)
        if claim is None:
            continue

        content_type = item.get("content_type")
        temporal_status = item.get("temporal_status")
        action = item.get("action")
        normalized.append(
            {
                "id": identifier,
                "topic": _nonempty_text(
                    item.get("topic"), claim.get("topic") or "核心观点"
                ),
                "corrected_text": _nonempty_text(
                    item.get("corrected_text"), claim["text"]
                ),
                "corrected_excerpt": _nonempty_text(
                    item.get("corrected_excerpt"), claim["excerpt"]
                ),
                "corrections": _normalize_model_corrections(item.get("corrections")),
                "content_type": (
                    content_type if content_type in CONTENT_TYPES else "uncertain"
                ),
                "temporal_status": (
                    temporal_status if temporal_status in TEMPORAL_STATUSES else "unknown"
                ),
                "knowledge_value": _score(item.get("knowledge_value")),
                "action": action if action in REVIEW_ACTIONS else "review",
                "reason": _nonempty_text(
                    item.get("reason"), "模型返回不完整，已保守降级处理"
                ),
                "confidence": _score(item.get("confidence")),
            }
        )
    return {"items": normalized}


def _profile_topics(profile: dict[str, Any] | None) -> list[str]:
    values = (profile or {}).get("recurring_topics", [])
    if not isinstance(values, list):
        return []
    return [
        value.strip()
        for value in values
        if isinstance(value, str) and value.strip()
    ]


def _resolve_topic(
    proposed: str | None,
    allowed_topics: list[str],
    fallback: str | None,
) -> str:
    """Keep navigation topics inside the creator-confirmed taxonomy."""

    allowed = [topic.strip() for topic in allowed_topics if topic.strip()]
    proposed_value = proposed.strip() if isinstance(proposed, str) else ""
    fallback_value = fallback.strip() if isinstance(fallback, str) else ""
    if allowed:
        if proposed_value in allowed:
            return proposed_value
        if fallback_value in allowed:
            return fallback_value
        return "核心观点"
    return proposed_value or fallback_value or "核心观点"


def _normalize_model_corrections(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    for item in value[:12]:
        if not isinstance(item, dict):
            continue
        source = item.get("source")
        replacement = item.get("replacement")
        if not isinstance(source, str) or not source.strip():
            continue
        if not isinstance(replacement, str) or not replacement.strip():
            continue
        result.append(
            {
                "source": source.strip()[:160],
                "replacement": replacement.strip()[:160],
                "reason": _nonempty_text(
                    item.get("reason"), "模型建议的上下文纠错"
                )[:240],
                "confidence": _score(item.get("confidence")),
            }
        )
    return result


def _score(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(score, 1.0))


def _nonempty_text(value: Any, fallback: str) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return fallback


def _strip_json_fence(value: str) -> str:
    stripped = value.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"\s*```$", "", stripped)
    return stripped.strip()
