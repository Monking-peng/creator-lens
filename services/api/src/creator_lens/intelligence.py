import hashlib
import math
import re
from collections import Counter
from datetime import UTC
from typing import Any

import httpx

from creator_lens.models import AnswerRecord, ClaimRecord, VideoRecord
from creator_lens.semantic_retrieval import cosine_similarity
from creator_lens.settings import Settings

STOP_WORDS = {
    "一个",
    "这个",
    "那个",
    "我们",
    "你们",
    "他们",
    "自己",
    "就是",
    "其实",
    "因为",
    "所以",
    "但是",
    "然后",
    "如果",
    "可以",
    "可能",
    "还是",
    "已经",
    "没有",
    "什么",
    "怎么",
    "这样",
    "那样",
    "非常",
    "需要",
    "应该",
    "进行",
    "一些",
    "这种",
    "这里",
    "现在",
    "时候",
    "东西",
    "问题",
    "内容",
    "视频",
    "博主",
    "来说",
    "觉得",
    "认为",
    "比较",
    "很多",
    "真的",
    "大家",
    "今天",
    "那么",
    "以及",
    "对于",
}
OPINION_MARKERS = (
    "我认为",
    "我觉得",
    "核心是",
    "本质是",
    "关键是",
    "真正",
    "建议",
    "应该",
    "不要",
    "不能",
    "可以",
    "必须",
    "更重要",
    "最重要",
    "不是",
    "而是",
    "意味着",
    "值得",
    "优先",
    "结论",
)


def generate_creator_profile(videos: list[VideoRecord]) -> tuple[dict[str, Any], list[dict]]:
    ready = [video for video in videos if video.transcript_text]
    title_text = "。".join(video.title for video in videos)
    body_text = "。".join((video.transcript_text or "")[:6000] for video in ready)
    keywords = extract_keywords(f"{title_text}。{body_text}", limit=24)
    title_keywords = extract_keywords(title_text, limit=10)
    topics = _deduplicate(title_keywords + keywords, limit=8)
    domains = topics[:4] or ["待博主确认"]
    style = _infer_style(body_text)
    audience = _infer_audience(body_text, title_text)
    one_liner = (
        f"这是一位主要讨论{'、'.join(domains[:3])}的内容创作者，"
        f"当前画像来自{len(ready)}个已处理样本。"
    )
    profile = {
        "one_liner": one_liner,
        "audience": audience,
        "domains": domains,
        "recurring_topics": topics,
        "terminology": keywords[:16],
        "communication_style": style,
        "answer_boundaries": [
            "只总结档案中有证据支持的观点",
            "不冒充博主本人回答",
            "新旧观点冲突时同时展示时间与出处",
            "证据不足时明确说明未找到",
        ],
    }
    evidence = [
        {
            "video_id": video.id,
            "title": video.title,
            "source_url": video.source_url,
            "reason": "用于生成Creator Profile的代表性样本",
        }
        for video in ready[:5]
    ]
    return profile, evidence


def extract_claims(video: VideoRecord, profile: dict[str, Any] | None) -> list[dict[str, Any]]:
    segments = video.transcript_segments or []
    topics = (profile or {}).get("recurring_topics", [])
    video_topic = _match_profile_topic(video, topics)
    candidates: list[tuple[float, dict, str]] = []
    for segment in segments:
        sentences = [
            sentence.strip()
            for sentence in re.split(r"(?<=[。！？!?；;])", segment.get("text", ""))
            if 12 <= len(sentence.strip()) <= 180
        ]
        for sentence in sentences:
            marker_score = sum(1 for marker in OPINION_MARKERS if marker in sentence)
            density = min(len(sentence) / 70, 1.0)
            score = marker_score * 1.5 + density
            if marker_score or len(sentence) >= 28:
                candidates.append((score, segment, sentence))

    candidates.sort(key=lambda item: item[0], reverse=True)
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for score, segment, sentence in candidates:
        normalized = re.sub(r"\W+", "", sentence)
        if any(_similarity(normalized, existing) > 0.78 for existing in seen):
            continue
        seen.add(normalized)
        topic = next((topic for topic in topics if topic and topic in sentence), None)
        if topic is None:
            # Creator-confirmed topics are the only stable taxonomy when a profile
            # exists. The content-review model may refine this suggestion later.
            # Falling back to keyword fragments here created labels such as “人不”
            # and “了很”, which are not useful navigation concepts.
            topic = video_topic or ("核心观点" if topics else _concise_topic(sentence))
        claim_id = hashlib.sha256(
            f"{video.id}|{segment.get('id')}|{sentence}".encode()
        ).hexdigest()[:32]
        selected.append(
            {
                "id": claim_id,
                "project_id": video.project_id,
                "topic": topic,
                "text": sentence,
                "excerpt": segment.get("text", sentence)[:360],
                "start_seconds": segment.get("start_seconds"),
                "end_seconds": segment.get("end_seconds"),
                "confidence": min(0.58 + score * 0.07, 0.96),
            }
        )
        if len(selected) >= 8:
            break
    return selected


def retrieve_claims(
    question: str,
    rows: list[tuple[ClaimRecord, VideoRecord]],
    limit: int = 3,
    query_embedding: list[float] | None = None,
) -> list[tuple[float, ClaimRecord, VideoRecord]]:
    query_tokens = {
        token for token in _search_tokens(question) if token not in STOP_WORDS
    }
    ranked: list[tuple[float, ClaimRecord, VideoRecord]] = []
    candidates: list[tuple[ClaimRecord, VideoRecord, str, set[str]]] = []
    document_frequency: Counter[str] = Counter()
    for claim, video in rows:
        candidate = f"{claim.topic} {claim.text} {claim.excerpt} {video.title}"
        candidate_tokens = _search_tokens(candidate)
        candidates.append((claim, video, candidate, candidate_tokens))
        document_frequency.update(query_tokens & candidate_tokens)

    active_query_tokens = {
        token for token in query_tokens if document_frequency[token] > 0
    }
    token_weights = {
        token: 1
        + math.log((len(candidates) + 1) / (document_frequency[token] + 1))
        for token in active_query_tokens
    }
    total_query_weight = sum(token_weights.values()) or 1.0
    newest_timestamp = max(
        (video.published_at.timestamp() for _, video in rows if video.published_at),
        default=0,
    )
    for claim, video, candidate, candidate_tokens in candidates:
        overlap = sum(
            token_weights[token]
            for token in active_query_tokens
            if token in candidate_tokens
        ) / total_query_weight
        exact_bonus = 0.35 if question in candidate or claim.topic in question else 0
        title_bonus = min(
            0.04,
            0.08
            * sum(
                token_weights[token]
                for token in active_query_tokens
                if token in video.title
            )
            / total_query_weight,
        )
        recency = 0.0
        if newest_timestamp and video.published_at:
            recency = 0.05 * (video.published_at.timestamp() / newest_timestamp)
        lexical_score = overlap + exact_bonus + title_bonus
        lexical_rescue = 0.12 if overlap >= 0.2 else 0.05 if overlap >= 0.1 else 0.0
        has_vector = bool(query_embedding and claim.embedding)
        vector_score = (
            cosine_similarity(query_embedding, claim.embedding) if has_vector else 0.0
        )
        source_bonus = 0.03 if getattr(claim, "source_kind", "claim") == "claim" else 0.0
        if has_vector:
            # Qwen3.7 embeddings in this archive show a clean separation:
            # directly relevant passages are typically >= 0.60 cosine while
            # unrelated domains stay below 0.45. Map that useful interval to a
            # human-readable relevance score and explicitly abstain below it.
            semantic_score = max(0.0, min((vector_score - 0.35) / 0.45, 1.0))
            score = (
                semantic_score * 0.78
                + min(lexical_score, 1.0) * 0.16
                + lexical_rescue
                + recency
                + source_bonus
            )
            qualifies = vector_score >= 0.5 or lexical_score >= 0.22
        else:
            semantic_score = lexical_score
            score = semantic_score + lexical_rescue + recency + source_bonus
            qualifies = semantic_score >= 0.14
        if qualifies:
            ranked.append((score, claim, video))
    ranked.sort(
        key=lambda item: (
            item[0],
            item[2].published_at.replace(tzinfo=UTC).timestamp()
            if item[2].published_at and item[2].published_at.tzinfo is None
            else item[2].published_at.timestamp()
            if item[2].published_at
            else 0,
        ),
        reverse=True,
    )
    if not ranked:
        return []
    if query_embedding and ranked[0][0] < 0.34:
        return []
    relative_cutoff = (
        max(0.28, ranked[0][0] * 0.68)
        if query_embedding
        else max(0.18, ranked[0][0] * 0.45)
    )
    selected: list[tuple[float, ClaimRecord, VideoRecord]] = []
    for item in ranked:
        if item[0] < relative_cutoff:
            continue
        if any(
            item[2].id == existing[2].id
            and _similarity(item[1].excerpt, existing[1].excerpt) > 0.84
            for existing in selected
        ):
            continue
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


class GroundedAnswerer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def answer(
        self,
        question: str,
        evidence: list[tuple[float, ClaimRecord, VideoRecord]],
    ) -> tuple[str, str, list[str]]:
        if not evidence:
            return (
                "当前档案中没有找到足够直接的证据来回答这个问题。你可以换一个更具体的说法，或继续补充博主素材。",
                "检索式回答",
                ["没有命中达到最低相关度的观点证据"],
            )
        if self.settings.llm_api_key:
            generated = await self._answer_with_llm(question, evidence)
            if generated:
                return generated, self.settings.llm_model, []
        return (
            self._deterministic_answer(question, evidence),
            "证据编排器",
            ["未配置云端大模型，使用本地证据编排"],
        )

    async def _answer_with_llm(
        self,
        question: str,
        evidence: list[tuple[float, ClaimRecord, VideoRecord]],
    ) -> str | None:
        evidence_text = "\n".join(
            f"[证据{index}] 视频《{video.title}》：{claim.excerpt}"
            for index, (_, claim, video) in enumerate(evidence, start=1)
        )
        prompt = (
            "你是博主观点导航员，不是博主本人。只能根据给定证据回答。"
            "每个实质性结论后必须标注[证据N]；证据不足就明确说不足。"
            "第一句话直接回答问题且同样必须带引用，最多使用最相关的4条证据。"
            "全文控制在150到350个汉字，最多三个短段落；不要写研究报告式的长篇推演。"
            "除非用户询问观点变化或冲突，否则不要主动讨论证据矛盾。"
            "不要写‘证据N中’之类的正文编号，只使用方括号引用。"
            "不要自行补充证据中没有的因果或优先级。"
            "使用自然中文纯文本，不要输出Markdown粗体、标题或表格。"
            "如果证据存在真实的时间差或冲突，需要简短说明。\n\n"
            f"问题：{question}\n\n{evidence_text}"
        )
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                    json={
                        "model": self.settings.llm_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                        "max_completion_tokens": 900,
                    },
                )
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"].strip()
                if content and "[证据" in content:
                    return content
        except (httpx.HTTPError, KeyError, IndexError, TypeError):
            return None
        return None

    def _deterministic_answer(
        self,
        question: str,
        evidence: list[tuple[float, ClaimRecord, VideoRecord]],
    ) -> str:
        lines = [f"关于“{question}”，从这位博主的往期内容里可以整理出以下观点："]
        for index, (_, claim, _) in enumerate(evidence[:3], start=1):
            lines.append(f"{index}. {claim.text} [证据{index}]")
        if len(evidence) > 3:
            lines.append("其余相关内容可以在下方证据卡片中继续查看。")
        return "\n".join(lines)


def evaluate_project(
    videos: list[VideoRecord],
    claim_rows: list[tuple[ClaimRecord, VideoRecord]],
    answers: list[AnswerRecord] | None = None,
    semantic_expected: bool = False,
) -> dict[str, Any]:
    claims_count = len(claim_rows)
    total = len(videos)
    ready = sum(video.status == "ready" for video in videos)
    failed = sum(video.status == "failed" for video in videos)
    timestamped = sum(
        bool(video.transcript_segments)
        and any(
            segment.get("start_seconds") is not None for segment in video.transcript_segments or []
        )
        for video in videos
        if video.status == "ready"
    )
    checks = [
        _check("素材处理覆盖率", ready / max(total, 1), f"{ready}/{total} 个视频已完成"),
        _check(
            "观点证据可用性",
            min(claims_count / max(ready * 3, 1), 1),
            f"已提取 {claims_count} 条观点",
        ),
        _check(
            "时间戳覆盖率", timestamped / max(ready, 1), f"{timestamped}/{ready} 个完成视频带时间戳"
        ),
        _check("处理稳定性", 1 - failed / max(total, 1), f"{failed} 个视频处理失败"),
    ]
    reviewed_claims = sum(
        claim.review_status in {"ai_reviewed", "local_reviewed"}
        for claim, _ in claim_rows
    )
    checks.append(
        _check(
            "内容审查覆盖率",
            reviewed_claims / max(claims_count, 1),
            f"{reviewed_claims}/{claims_count} 条观点已完成价值与时效审查",
        )
    )
    if semantic_expected:
        indexed_claims = sum(bool(claim.embedding) for claim, _ in claim_rows)
        checks.append(
            _check(
                "语义索引覆盖率",
                indexed_claims / max(claims_count, 1),
                f"{indexed_claims}/{claims_count} 条观点已写入向量索引",
            )
        )
    # Evaluation is about coverage across distinct user intents. Repeatedly asking
    # the same question during manual QA should refresh that case, not duplicate it
    # in Bad Case Analysis or skew the aggregate confidence score. Repository
    # results are newest-first, so the first occurrence is the result we retain.
    unique_answers: list[AnswerRecord] = []
    seen_questions: set[str] = set()
    for answer in answers or []:
        normalized_question = re.sub(r"\s+", "", answer.question).casefold()
        if normalized_question in seen_questions:
            continue
        seen_questions.add(normalized_question)
        unique_answers.append(answer)
    answers = unique_answers
    if answers:
        grounded_answers = sum(bool(answer.evidence) for answer in answers)
        checks.append(
            _check(
                "问答证据命中率",
                grounded_answers / len(answers),
                f"{grounded_answers}/{len(answers)} 次问答找到可引用证据",
            )
        )
        average_confidence = sum(answer.confidence for answer in answers) / len(answers)
        checks.append(
            _check(
                "问答证据强度",
                average_confidence,
                f"{len(answers)} 次真实问答的平均证据置信度为 "
                f"{round(average_confidence * 100)}%",
            )
        )
    overall = round(sum(check["score"] for check in checks) / len(checks), 3)
    bad_cases = [
        {
            "category": "processing_failure",
            "video_id": video.id,
            "title": video.title,
            "detail": video.error_message or "未知错误",
        }
        for video in videos
        if video.status == "failed"
    ]
    bad_cases.extend(
        {
            "category": "no_evidence" if not answer.evidence else "low_confidence",
            "video_id": answer.id,
            "title": answer.question,
            "detail": (
                "没有检索到达到最低相关度的观点，请补充素材或检查主题词。"
                if not answer.evidence
                else f"回答证据置信度仅为 {round(answer.confidence * 100)}%，建议人工复核。"
            ),
        }
        for answer in answers
        if not answer.evidence or answer.confidence < 0.55
    )
    return {"overall_score": overall, "checks": checks, "bad_cases": bad_cases}


def extract_keywords(text: str, limit: int = 20) -> list[str]:
    phrases = re.findall(r"[\u4e00-\u9fff]{2,8}|[A-Za-z][A-Za-z0-9+-]{1,20}", text)
    counter: Counter[str] = Counter()
    for phrase in phrases:
        lowered = phrase.lower()
        if lowered in STOP_WORDS or phrase in STOP_WORDS:
            continue
        if len(phrase) > 4 and all("\u4e00" <= char <= "\u9fff" for char in phrase):
            for size in (2, 3, 4):
                for index in range(len(phrase) - size + 1):
                    token = phrase[index : index + size]
                    if token not in STOP_WORDS:
                        counter[token] += 1 / size
        counter[phrase] += 1.2
    return [token for token, _ in counter.most_common(limit)]


def _infer_style(text: str) -> list[str]:
    style: list[str] = []
    if any(marker in text for marker in ("第一", "第二", "首先", "其次", "最后")):
        style.append("结构化分点")
    if any(marker in text for marker in ("比如", "举个例子", "举例")):
        style.append("偏好举例说明")
    if sum(text.count(marker) for marker in OPINION_MARKERS) >= 3:
        style.append("观点表达明确")
    if any(marker in text for marker in ("可能", "不一定", "取决于", "看情况")):
        style.append("会说明条件与边界")
    return style or ["直接解释", "以实际内容为准"]


def _infer_audience(text: str, titles: str) -> str:
    combined = f"{titles} {text[:12000]}"
    candidates = [
        (("高三", "高考", "考生", "学生"), "正在备考或需要建立认知框架的学生"),
        (("职场", "工作", "求职"), "希望改善工作与职业决策的人"),
        (("耳机", "音响", "试听"), "关注音频设备与真实体验的消费者"),
        (("创业", "商业", "产品"), "关注商业、产品与创业实践的人"),
    ]
    for markers, audience in candidates:
        if any(marker in combined for marker in markers):
            return audience
    return "关注该博主长期主题、希望快速检索往期观点的观众"


def _search_tokens(text: str) -> set[str]:
    normalized = re.sub(r"\s+", "", text.lower())
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", normalized))
    tokens = {chinese[index : index + 2] for index in range(max(len(chinese) - 1, 0))}
    tokens.update(re.findall(r"[a-z0-9]{2,}", normalized))
    tokens.update(token for token in extract_keywords(text, limit=12) if len(token) > 1)
    return tokens


def _match_profile_topic(video: VideoRecord, topics: list[str]) -> str | None:
    """Choose one stable, creator-confirmed theme for claims from the same video."""
    haystack = f"{video.title} {video.transcript_text or ''}"
    haystack_tokens = _search_tokens(haystack)
    best_topic: str | None = None
    best_score = 0.0
    for topic in topics:
        clean = topic.strip()
        if not clean:
            continue
        topic_tokens = _search_tokens(clean)
        overlap = len(topic_tokens & haystack_tokens) / max(len(topic_tokens), 1)
        exact = 2.0 if clean in haystack else 0.0
        score = exact + overlap
        if score > best_score:
            best_topic = clean
            best_score = score
    return best_topic if best_score >= 0.24 else None


def _concise_topic(sentence: str) -> str:
    candidates = extract_keywords(sentence, limit=16)
    for candidate in candidates:
        if 2 <= len(candidate) <= 4 and candidate not in STOP_WORDS:
            return candidate
    return "核心观点"


def _similarity(left: str, right: str) -> float:
    left_tokens = _search_tokens(left)
    right_tokens = _search_tokens(right)
    return len(left_tokens & right_tokens) / max(len(left_tokens | right_tokens), 1)


def _deduplicate(items: list[str], limit: int) -> list[str]:
    result: list[str] = []
    for item in items:
        if item in STOP_WORDS or len(item.strip()) < 2:
            continue
        if any(item in existing or existing in item for existing in result):
            continue
        result.append(item)
        if len(result) >= limit:
            break
    return result


def _check(name: str, score: float, detail: str) -> dict[str, Any]:
    bounded = round(max(0.0, min(score, 1.0)), 3)
    return {
        "name": name,
        "status": "passed" if bounded >= 0.75 else "warning" if bounded >= 0.4 else "failed",
        "score": bounded,
        "detail": detail,
    }
