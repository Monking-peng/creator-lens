from datetime import UTC, datetime

import pytest

from creator_lens.content_review import (
    ContentReviewer,
    Correction,
    ReviewBatch,
    ReviewItem,
    _is_conservative_model_correction,
    _normalize_review_payload,
    _resolve_topic,
)
from creator_lens.models import VideoRecord
from creator_lens.settings import Settings


def _video() -> VideoRecord:
    return VideoRecord(
        id="video-review-test",
        project_id="project-review-test",
        platform="bilibili",
        platform_video_id="BVREVIEWTEST",
        title="学习方法测试",
        published_at=datetime(2023, 11, 12, tzinfo=UTC),
    )


def _claim(identifier: str, text: str) -> dict:
    return {
        "id": identifier,
        "project_id": "project-review-test",
        "topic": "学习方法",
        "text": text,
        "excerpt": text,
        "start_seconds": 12.0,
        "end_seconds": 20.0,
        "confidence": 0.86,
    }


@pytest.mark.asyncio
async def test_local_review_corrects_contextual_creator_phrase() -> None:
    reviewer = ContentReviewer(Settings(llm_api_key=None))
    claim = _claim(
        "claim-creator-phrase",
        "高中是装逼挂门最后的高光时刻，这个时候的装逼成本很低。",
    )

    reviewed = await reviewer.review_claims(_video(), [claim], profile=None)

    assert "装逼门槛" in reviewed[0]["text"]
    assert reviewed[0]["corrections"][0]["replacement"] == "装逼门槛"


@pytest.mark.asyncio
async def test_local_review_corrects_obvious_asr_and_hides_expired_notice() -> None:
    reviewer = ContentReviewer(Settings(llm_api_key=None))
    claims = [
        _claim(
            "claim-correction",
            "真正决定你成绩上线的，不是你的最强版，而是你的最短板。",
        ),
        _claim(
            "claim-temporary",
            "九月三十号咱们有个直播，在视频下面你们可以约一下。",
        ),
    ]

    reviewed = await reviewer.review_claims(_video(), claims, profile=None)

    assert len(reviewed) == 1
    assert reviewed[0]["text"] == "真正决定你成绩上限的，不是你的最强板，而是你的最短板。"
    assert reviewed[0]["original_text"] == claims[0]["text"]
    assert reviewed[0]["review_status"] == "local_reviewed"
    assert {item["replacement"] for item in reviewed[0]["corrections"]} == {
        "成绩上限",
        "最强板",
    }


@pytest.mark.asyncio
async def test_local_review_corrects_feedback_homophone_in_audience_list() -> None:
    reviewer = ContentReviewer(Settings(llm_api_key=None))
    claim = _claim(
        "claim-feedback-homophone",
        "这些记录是两个手机制造出来的学生反亏，老师反亏，家长反亏。",
    )

    reviewed = await reviewer.review_claims(_video(), [claim], profile=None)

    assert reviewed[0]["text"].endswith("学生反馈，老师反馈，家长反馈。")
    assert reviewed[0]["corrections"] == [
        {
            "source": "反亏",
            "replacement": "反馈",
            "reason": "学生、老师、家长的评价语境中为“反馈”的近音字误听",
            "confidence": 0.97,
        }
    ]


@pytest.mark.asyncio
async def test_local_review_corrects_de_before_an_adverbial_verb() -> None:
    reviewer = ContentReviewer(Settings(llm_api_key=None))
    claim = _claim(
        "claim-adverbial-de",
        "看过方法论之后，你就能清醒的知道执行力为什么重要。",
    )

    reviewed = await reviewer.review_claims(_video(), [claim], profile=None)

    assert "清醒地知道" in reviewed[0]["text"]
    assert reviewed[0]["corrections"][0]["replacement"] == "清醒地知道"


@pytest.mark.asyncio
async def test_local_review_hides_incomplete_and_insult_only_fragments() -> None:
    reviewer = ContentReviewer(Settings(llm_api_key=None))
    excerpt_banter = _claim(
        "claim-excerpt-banter",
        "这个视频不只让你获得情绪激励，而是试图提供可执行的方法。",
    )
    excerpt_banter["excerpt"] += " 请让我看到满屏的你真的我哭死。"
    claims = [
        _claim("claim-incomplete", "人要改变不是一直听道理，而是当。"),
        _claim("claim-insult", "难道你不是父母物质生活里的寄生虫吗？"),
        _claim("claim-engagement", "请让我看到满屏的你真的我哭死。"),
        _claim("claim-banter", "做一个小黑子，天天跟钱师傅动态对喷，别爱我没结果。"),
        excerpt_banter,
    ]

    reviewed = await reviewer.review_claims(_video(), claims, profile=None)

    assert reviewed == []


@pytest.mark.asyncio
async def test_ai_review_is_structured_conservative_and_traceable(monkeypatch) -> None:
    reviewer = ContentReviewer(Settings(llm_api_key="test-key"))
    claim = _claim(
        "claim-ai-review",
        "真正决定你成绩上线的，不是你的最强版，而是你的最短板。",
    )
    batch = ReviewBatch(
        items=[
            ReviewItem(
                id=claim["id"],
                topic="补齐最短板决定成绩上限",
                corrected_text="真正决定你成绩上限的，不是你的最强板，而是你的最短板。",
                corrected_excerpt="真正决定你成绩上限的，不是你的最强板，而是你的最短板。",
                corrections=[
                    Correction(
                        source="成绩上线",
                        replacement="成绩上限",
                        reason="上下文表示成绩边界",
                        confidence=0.98,
                    ),
                    Correction(
                        source="最强版",
                        replacement="最强板",
                        reason="与最短板构成对照",
                        confidence=0.97,
                    ),
                ],
                content_type="evergreen_claim",
                temporal_status="evergreen",
                knowledge_value=0.94,
                action="publish",
                reason="最强版与最短板构成可长期使用的学习判断",
                confidence=0.96,
            )
        ]
    )

    async def fake_request(*_args, **_kwargs):
        return batch

    monkeypatch.setattr(reviewer, "_request_review", fake_request)
    reviewed = await reviewer.review_claims(
        _video(),
        [claim],
        profile={"recurring_topics": ["补齐最短板决定成绩上限"]},
    )

    assert reviewed[0]["review_status"] == "ai_reviewed"
    assert reviewed[0]["reviewed_by"] == "qwen-plus"
    assert reviewed[0]["text"].endswith("最短板。")
    assert reviewed[0]["original_text"] == claim["text"]
    assert reviewed[0]["topic"] == "补齐最短板决定成绩上限"
    assert "最强版" not in reviewed[0]["review_reason"]
    assert "最强板" in reviewed[0]["review_reason"]


@pytest.mark.asyncio
async def test_ai_review_does_not_reverse_curated_local_correction(monkeypatch) -> None:
    reviewer = ContentReviewer(Settings(llm_api_key="test-key"))
    claim = _claim(
        "claim-protected-fix",
        "真正决定你成绩上限的，不是你的最强版，而是你的最短板。",
    )
    batch = ReviewBatch(
        items=[
            ReviewItem(
                id=claim["id"],
                corrected_text="真正决定你成绩上限的，不是你的最强项，而是你的最短板。",
                corrected_excerpt="真正决定你成绩上限的，不是你的最强项，而是你的最短板。",
                corrections=[
                    Correction(
                        source="最强板",
                        replacement="最强项",
                        reason="模型提出的风格性改写",
                        confidence=0.98,
                    )
                ],
                content_type="evergreen_claim",
                temporal_status="evergreen",
                knowledge_value=0.92,
                action="publish",
                reason="可长期使用的学习判断",
                confidence=0.96,
            )
        ]
    )

    async def fake_request(*_args, **_kwargs):
        return batch

    monkeypatch.setattr(reviewer, "_request_review", fake_request)
    reviewed = await reviewer.review_claims(_video(), [claim], profile=None)

    assert "最强板" in reviewed[0]["text"]
    assert "最强项" not in reviewed[0]["text"]
    assert reviewed[0]["original_text"] == claim["text"]
    assert any(
        correction["source"] == "最强版"
        and correction["replacement"] == "最强板"
        for correction in reviewed[0]["corrections"]
    )


@pytest.mark.asyncio
async def test_ai_review_falls_back_when_result_is_shifted_to_neighboring_claim(
    monkeypatch,
) -> None:
    reviewer = ContentReviewer(Settings(llm_api_key="test-key"))
    claim = _claim("claim-shifted-id", "学习方法必须匹配个人基础数据。")
    batch = ReviewBatch(
        items=[
            ReviewItem(
                id=claim["id"],
                corrected_text="抄最难的题目，先强制完成三道。",
                corrected_excerpt="抄最难的题目，先强制完成三道。",
                content_type="method",
                temporal_status="evergreen",
                knowledge_value=0.92,
                action="publish",
                reason="可操作的做题方法",
                confidence=0.95,
            )
        ]
    )

    async def fake_request(*_args, **_kwargs):
        return batch

    monkeypatch.setattr(reviewer, "_request_review", fake_request)
    reviewed = await reviewer.review_claims(_video(), [claim], profile=None)

    assert reviewed[0]["text"] == claim["text"]
    assert reviewed[0]["review_status"] == "local_reviewed"
    assert reviewed[0]["reviewed_by"] == "local-review-fallback"


def test_ai_review_normalizes_invalid_model_enums_and_scores_conservatively() -> None:
    claim = _claim(
        "claim-format-slip",
        "真正决定你成绩上线的，不是你的最强版，而是你的最短板。",
    )
    normalized = _normalize_review_payload(
        {
            "items": [
                {
                    "id": claim["id"],
                    "corrected_text": None,
                    "corrected_excerpt": "",
                    "corrections": None,
                    "content_type": "unknown",
                    "temporal_status": "timeless",
                    "knowledge_value": "none",
                    "action": "maybe",
                    "reason": "",
                    "confidence": "0.87",
                }
            ]
        },
        [claim],
    )

    item = ReviewBatch.model_validate(normalized).items[0]
    assert item.corrected_text == claim["text"]
    assert item.corrected_excerpt == claim["excerpt"]
    assert item.content_type == "uncertain"
    assert item.temporal_status == "unknown"
    assert item.knowledge_value == 0
    assert item.action == "review"
    assert item.confidence == 0.87


def test_topic_resolution_stays_inside_confirmed_creator_taxonomy() -> None:
    allowed = [
        "补齐最短板决定成绩上限",
        "睡眠饮食情绪影响学习效率",
    ]

    assert (
        _resolve_topic("补齐最短板决定成绩上限", allowed, "零碎词")
        == "补齐最短板决定成绩上限"
    )
    assert _resolve_topic("人不", allowed, "睡眠饮食情绪影响学习效率") == allowed[1]
    assert _resolve_topic("人不", allowed, "了很") == "核心观点"


@pytest.mark.parametrize(
    ("source", "replacement", "reason", "accepted"),
    [
        ("成绩上线", "成绩上限", "学习语境中的同音字纠错", True),
        ("清醒的知道", "清醒地知道", "副词修饰动词的语法纠错", True),
        ("精力体质", "精力、体质", "并列词语的标点纠错", True),
        ("很牛逼", "很高效", "更专业且符合创作者风格", False),
        (
            "在我教给他们之后",
            "在我的指导下掌握之后",
            "更准确体现学生主体性",
            False,
        ),
        (
            "老师讲课的时候你听都不要听",
            "老师讲课时涉及舍弃题型的知识点就不要听",
            "补充方法适用边界",
            False,
        ),
        (
            "一系列正确的概念",
            "一系列正确概念",
            "口语中‘的’字冗余，删除后更自然",
            False,
        ),
        (
            "定位好自己要补弱的科目",
            "要定位好自己要补弱的科目",
            "补足谓语使语法更完整",
            False,
        ),
    ],
)
def test_model_corrections_must_be_mechanical_not_rewrites(
    source: str,
    replacement: str,
    reason: str,
    accepted: bool,
) -> None:
    correction = Correction(
        source=source,
        replacement=replacement,
        reason=reason,
        confidence=0.98,
    )
    assert _is_conservative_model_correction(correction) is accepted
