import pytest

from creator_lens.cloud_asr import (
    CloudASRError,
    QwenCloudASR,
    cloud_asr_configured,
    normalize_qwen_result,
)
from creator_lens.settings import Settings


def test_cloud_asr_requires_private_upload_credentials() -> None:
    with pytest.raises(CloudASRError, match="CREATOR_LENS_LLM_API_KEY"):
        QwenCloudASR(
            Settings(
                llm_api_key=None,
                oss_bucket=None,
                oss_access_key_id=None,
                oss_access_key_secret=None,
            )
        )


def test_cloud_asr_configuration_requires_key_and_private_oss() -> None:
    assert cloud_asr_configured(
        Settings(
            llm_api_key="key",
            oss_bucket="bucket",
            oss_access_key_id="id",
            oss_access_key_secret="secret",
        )
    )
    assert not cloud_asr_configured(Settings(llm_api_key=None))


def test_qwen_result_preserves_sentence_timestamps() -> None:
    text, segments = normalize_qwen_result(
        "video-1",
        {
            "transcripts": [
                {
                    "text": "真正决定成绩上限的是最短板。",
                    "sentences": [
                        {
                            "begin_time": 1250,
                            "end_time": 4860,
                            "text": "真正决定成绩上限的是最短板。",
                        }
                    ],
                }
            ]
        },
    )

    assert text == "真正决定成绩上限的是最短板。"
    assert segments[0]["start_seconds"] == 1.25
    assert segments[0]["end_seconds"] == 4.86
    assert len(segments[0]["id"]) == 24


@pytest.mark.asyncio
async def test_cloud_transcribe_polls_normalizes_and_deletes_remote_audio(
    monkeypatch, tmp_path
) -> None:
    cloud = object.__new__(QwenCloudASR)
    cloud.settings = Settings(
        llm_api_key="key",
        oss_bucket="bucket",
        oss_access_key_id="id",
        oss_access_key_secret="secret",
    )
    deleted: list[str] = []

    async def upload(*_args):
        return {"task_id": "task-1", "object_key": "private/audio.wav"}

    async def query(_task_id):
        return {"output": {"task_status": "SUCCEEDED"}}

    async def download(_payload, _path):
        return {
            "transcripts": [
                {
                    "text": "学习方法要匹配个人基础。",
                    "sentences": [
                        {
                            "begin_time": 0,
                            "end_time": 2100,
                            "text": "学习方法要匹配个人基础。",
                        }
                    ],
                }
            ]
        }

    async def delete(object_key):
        deleted.append(object_key)

    monkeypatch.setattr(cloud, "upload_and_submit", upload)
    monkeypatch.setattr(cloud, "query", query)
    monkeypatch.setattr(cloud, "download_result", download)
    monkeypatch.setattr(cloud, "delete_audio", delete)

    text, segments = await cloud.transcribe(
        "project-1",
        "video-1",
        tmp_path / "audio.wav",
        tmp_path / "result.json",
    )

    assert text == "学习方法要匹配个人基础。"
    assert segments[0]["end_seconds"] == 2.1
    assert deleted == ["private/audio.wav"]


@pytest.mark.asyncio
async def test_cloud_transcribe_deletes_remote_audio_when_job_fails(
    monkeypatch, tmp_path
) -> None:
    cloud = object.__new__(QwenCloudASR)
    cloud.settings = Settings(
        llm_api_key="key",
        oss_bucket="bucket",
        oss_access_key_id="id",
        oss_access_key_secret="secret",
    )
    deleted: list[str] = []

    async def upload(*_args):
        return {"task_id": "task-2", "object_key": "private/failed.wav"}

    async def query(_task_id):
        return {"output": {"task_status": "FAILED", "message": "invalid audio"}}

    async def delete(object_key):
        deleted.append(object_key)

    monkeypatch.setattr(cloud, "upload_and_submit", upload)
    monkeypatch.setattr(cloud, "query", query)
    monkeypatch.setattr(cloud, "delete_audio", delete)

    with pytest.raises(CloudASRError, match="invalid audio"):
        await cloud.transcribe(
            "project-1",
            "video-2",
            tmp_path / "audio.wav",
            tmp_path / "result.json",
        )

    assert deleted == ["private/failed.wav"]
