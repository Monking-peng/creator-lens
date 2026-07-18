from datetime import UTC, datetime

import pytest

from creator_lens.agent_graph import CreatorKnowledgeAgent
from creator_lens.models import ClaimRecord, VideoRecord


def _evidence(text: str, score: float = 0.82):
    video = VideoRecord(
        id="video-citation-test",
        project_id="project-citation-test",
        platform="bilibili",
        platform_video_id="BVCITATIONTEST",
        title="学习方法",
        published_at=datetime(2025, 1, 1, tzinfo=UTC),
    )
    claim = ClaimRecord(
        id="claim-citation-test",
        project_id=video.project_id,
        video_id=video.id,
        topic="学习方法",
        text=text,
        excerpt=text,
        confidence=0.9,
    )
    return score, claim, video


def _agent_without_dependencies() -> CreatorKnowledgeAgent:
    return object.__new__(CreatorKnowledgeAgent)


@pytest.mark.asyncio
async def test_citation_verifier_replaces_out_of_range_citation() -> None:
    evidence_text = "学习时长不是最重要的指标，有效反馈次数更接近真实进步。"

    result = await _agent_without_dependencies()._verify_citations(
        {
            "question": "怎样提高学习效率？",
            "ranked_evidence": [_evidence(evidence_text)],
            "answer": "只要购买昂贵课程就一定能提高成绩。[证据99]",
            "generated_by": "test-model",
            "limitations": [],
            "trace": [],
        }
    )

    assert "[证据99]" not in result["answer"]
    assert evidence_text in result["answer"]
    assert "[证据1]" in result["answer"]
    assert result["generated_by"] == "证据核验回退"
    assert any("未通过" in item for item in result["limitations"])


@pytest.mark.asyncio
async def test_citation_verifier_replaces_unsupported_sentence_with_valid_number() -> None:
    evidence_text = "学习时长不是最重要的指标，有效反馈次数更接近真实进步。"

    result = await _agent_without_dependencies()._verify_citations(
        {
            "question": "怎样提高学习效率？",
            "ranked_evidence": [_evidence(evidence_text)],
            "answer": "这位博主最推荐开放式降噪耳机。[证据1]",
            "generated_by": "test-model",
            "limitations": [],
            "trace": [],
        }
    )

    assert "开放式降噪耳机" not in result["answer"]
    assert evidence_text in result["answer"]
    assert result["generated_by"] == "证据核验回退"


@pytest.mark.asyncio
async def test_citation_verifier_preserves_supported_answer() -> None:
    evidence_text = "学习时长不是最重要的指标，有效反馈次数更接近真实进步。"
    answer = "博主认为学习时长不是最重要的指标，有效反馈次数更接近真实进步。[证据1]"

    result = await _agent_without_dependencies()._verify_citations(
        {
            "question": "怎样提高学习效率？",
            "ranked_evidence": [_evidence(evidence_text)],
            "answer": answer,
            "generated_by": "test-model",
            "limitations": [],
            "trace": [],
        }
    )

    assert result["answer"] == answer
    assert result.get("generated_by") is None
    assert result["confidence"] >= 0.7


@pytest.mark.asyncio
async def test_citation_verifier_rejects_uncited_summary_sentence() -> None:
    evidence_text = "减少内耗时，应把注意力放回自己能控制的行动。"

    result = await _agent_without_dependencies()._verify_citations(
        {
            "question": "如何减少内耗？",
            "ranked_evidence": [_evidence(evidence_text)],
            "answer": (
                "博主认为解决内耗最重要的是彻底停止社交。"
                f"{evidence_text}[证据1]"
            ),
            "generated_by": "test-model",
            "limitations": [],
            "trace": [],
        }
    )

    assert "彻底停止社交" not in result["answer"]
    assert result["generated_by"] == "证据核验回退"


@pytest.mark.asyncio
async def test_citation_verifier_keeps_only_used_evidence_and_renumbers_it() -> None:
    unused = [_evidence(f"无关观点 {index}") for index in range(3)]
    used_text = "处理焦虑时，把计划缩小到今天能完成的一件事。"
    evidence = [*unused, _evidence(used_text)]

    result = await _agent_without_dependencies()._verify_citations(
        {
            "question": "如何处理焦虑？",
            "ranked_evidence": evidence,
            "answer": f"证据4中，{used_text}[证据4]",
            "generated_by": "test-model",
            "limitations": [],
            "trace": [],
        }
    )

    assert result["answer"] == f"证据1中，{used_text}[证据1]"
    assert len(result["ranked_evidence"]) == 1
    assert result["ranked_evidence"][0][1].text == used_text


@pytest.mark.asyncio
async def test_retrieval_falls_back_to_raw_transcript_chunks_when_claims_miss() -> None:
    video = VideoRecord(
        id="video-raw-retrieval",
        project_id="project-raw-retrieval",
        platform="bilibili",
        platform_video_id="BVRAWRETRIEVAL",
        title="如何找到真正的学习瓶颈",
        published_at=datetime(2025, 1, 1, tzinfo=UTC),
        transcript_segments=[
            {
                "id": "segment-1",
                "start_seconds": 12.0,
                "end_seconds": 21.0,
                "text": "真正决定成绩上限的不是最强项，而是长期没有补齐的最短板。",
            }
        ],
    )

    class RepositoryStub:
        async def list_claim_rows(self, _project_id: str):
            return []

        async def list_videos(self, _project_id: str):
            return [video]

    class EmbedderStub:
        async def embed_query(self, _question: str):
            return None

    agent = _agent_without_dependencies()
    agent.repository = RepositoryStub()
    agent.embedder = EmbedderStub()

    result = await agent._retrieve(
        {
            "project_id": video.project_id,
            "question": "什么决定成绩上限？",
            "trace": [],
        }
    )

    ranked = result["ranked_evidence"]
    assert ranked
    assert ranked[0][1].source_kind == "transcript_chunk"
    assert ranked[0][1].start_seconds == 12.0
    assert "最短板" in ranked[0][1].excerpt
