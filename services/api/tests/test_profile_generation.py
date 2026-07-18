from datetime import UTC, datetime

import pytest

from creator_lens.models import VideoRecord
from creator_lens.profile_generation import CreatorProfileGenerator
from creator_lens.settings import Settings


def _video() -> VideoRecord:
    return VideoRecord(
        id="video-profile-generation",
        project_id="project-profile-generation",
        platform="bilibili",
        platform_video_id="BVPROFILEGENERATION",
        title="高三学生怎样建立有效反馈",
        published_at=datetime(2025, 1, 1, tzinfo=UTC),
        transcript_text="高三学生不要只计算学习时长，要记录有效反馈。",
        transcript_segments=[
            {
                "id": "segment-profile-1",
                "start_seconds": 18.0,
                "end_seconds": 26.0,
                "text": "高三学生不要只计算学习时长，要记录有效反馈。",
            }
        ],
    )


@pytest.mark.asyncio
async def test_ai_profile_uses_structured_output_and_source_owned_evidence(monkeypatch) -> None:
    generator = CreatorProfileGenerator(Settings(llm_api_key="test-key"))

    async def fake_request(_videos):
        return {
            "profile": {
                "one_liner": "面向高三学生讲学习反馈的认知博主",
                "audience": "高三学生",
                "domains": ["学习策略"],
                "recurring_topics": ["有效反馈"],
                "terminology": ["有效反馈"],
                "communication_style": ["直接解释"],
                "answer_boundaries": ["只依据档案回答"],
            },
            "evidence": [
                {
                    "field": "audience",
                    "value": "高三学生",
                    "video_id": "video-profile-generation",
                    "segment_id": "segment-profile-1",
                    "excerpt": "模型不能自行决定公开的原文",
                    "reason": "原文明确提到受众",
                }
            ],
        }

    monkeypatch.setattr(generator, "_request_profile", fake_request)
    profile, evidence, generated_by = await generator.generate([_video()])

    assert generated_by == "ai"
    assert profile["audience"] == "高三学生"
    assert evidence[0]["field"] == "audience"
    assert evidence[0]["excerpt"] == "高三学生不要只计算学习时长，要记录有效反馈。"
    assert evidence[0]["start_seconds"] == 18.0


@pytest.mark.asyncio
async def test_profile_without_api_key_is_honestly_labeled_rule_draft() -> None:
    generator = CreatorProfileGenerator(Settings(llm_api_key=None))

    profile, evidence, generated_by = await generator.generate([_video()])

    assert generated_by == "rules"
    assert profile["one_liner"]
    assert evidence
    assert all(item["field"] and item["excerpt"] for item in evidence)


@pytest.mark.asyncio
async def test_ai_profile_normalizes_minor_schema_drift_without_losing_grounding(
    monkeypatch,
) -> None:
    generator = CreatorProfileGenerator(Settings(llm_api_key="test-key"))

    async def fake_request(_videos):
        return {
            "profile": {
                "one_liner": "面向高三学生讲学习反馈的创作者",
                "audience": ["高三学生", "成绩提升遇到瓶颈的学生"],
                "domains": ["学习策略"],
                "recurring_topics": ["有效反馈"],
                "terminology": ["有效反馈"],
                "communication_style": "直接解释；强调可执行动作",
                "answer_boundaries": "只依据档案回答；不替代专业建议",
            },
            "evidence": [
                {
                    "field": "audience",
                    "video_id": "video-profile-generation",
                    "segment_id": "segment-profile-1",
                    "text": "模型使用了更宽松的字段名",
                },
                {
                    "field": "answer_boundaries",
                    "video_id": "video-profile-generation",
                    "segment_id": "segment-profile-1",
                    "text": "普通用户不展示这个内部字段",
                },
            ],
        }

    monkeypatch.setattr(generator, "_request_profile", fake_request)
    profile, evidence, generated_by = await generator.generate([_video()])

    assert generated_by == "ai"
    assert profile["audience"] == "高三学生；成绩提升遇到瓶颈的学生"
    assert profile["communication_style"] == ["直接解释", "强调可执行动作"]
    assert profile["answer_boundaries"] == ["只依据档案回答", "不替代专业建议"]
    assert len(evidence) == 1
    assert evidence[0]["field"] == "audience"
    assert evidence[0]["excerpt"] == "高三学生不要只计算学习时长，要记录有效反馈。"
