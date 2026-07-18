from datetime import UTC, datetime
from math import sqrt

from creator_lens.intelligence import retrieve_claims
from creator_lens.models import ClaimRecord, VideoRecord
from creator_lens.semantic_retrieval import cosine_similarity


def _row(identifier: str, text: str, embedding: list[float]):
    video = VideoRecord(
        id=f"video-{identifier}",
        project_id="project-semantic",
        platform="bilibili",
        platform_video_id=f"BV{identifier}",
        title="高考学习方法",
        published_at=datetime(2023, 11, 12, tzinfo=UTC),
    )
    claim = ClaimRecord(
        id=f"claim-{identifier}",
        project_id="project-semantic",
        video_id=video.id,
        topic="学习方法",
        text=text,
        excerpt=text,
        confidence=0.9,
        embedding=embedding,
        embedding_model="qwen3.7-text-embedding",
    )
    return claim, video


def test_cosine_similarity_handles_matching_and_invalid_vectors() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine_similarity([1.0], [1.0, 0.0]) == 0.0


def test_hybrid_retrieval_uses_semantics_to_remove_keyword_noise() -> None:
    relevant = _row("relevant", "学习时间投入不足会限制成绩上限。", [1.0, 0.0])
    noise = _row("noise", "商人应该怎样理解成绩与商业回报。", [0.0, 1.0])

    ranked = retrieve_claims(
        "提高成绩最关键的是什么？",
        [noise, relevant],
        query_embedding=[1.0, 0.0],
    )

    assert ranked
    assert ranked[0][1].id == "claim-relevant"


def test_hybrid_retrieval_abstains_when_domain_is_unrelated() -> None:
    unrelated = _row("unrelated", "商人应该怎样理解商业回报。", [0.4, 0.9165])

    ranked = retrieve_claims(
        "这个博主推荐哪款耳机？",
        [unrelated],
        query_embedding=[1.0, 0.0],
    )

    assert ranked == []


def test_hybrid_retrieval_prioritizes_specific_question_terms() -> None:
    generic = _row(
        "generic-high-school",
        "高三学生要警惕两个可能影响学习的动作。",
        [0.70, sqrt(1 - 0.70**2)],
    )
    direct = _row(
        "direct-anxiety",
        "处理焦虑和内耗时，应把任务缩小到当下能完成的一件事。",
        [0.67, sqrt(1 - 0.67**2)],
    )

    ranked = retrieve_claims(
        "高三学生应该如何处理焦虑和内耗？",
        [generic, direct],
        query_embedding=[1.0, 0.0],
    )

    assert ranked
    assert ranked[0][1].id == "claim-direct-anxiety"
