import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from creator_lens.database import create_engine, create_session_factory, initialize_database
from creator_lens.main import app
from creator_lens.repository import Repository
from creator_lens.settings import get_settings
from creator_lens.task_manager import TaskManager, _actionable_error


class _ImmediateCapacity:
    async def run_video(self, operation):
        return await operation()


def test_internal_paths_are_not_returned_as_user_facing_errors() -> None:
    message = _actionable_error(
        RuntimeError(r"failed at D:\private\creator\audio.wav with internal payload")
    )

    assert "D:\\private" not in message
    assert "internal payload" not in message
    assert "处理失败" in message


class _RemainingRepository:
    def __init__(self, videos):
        self.videos = videos
        self.project_updates: list[dict] = []
        self.import_updates: list[dict] = []
        self.project = SimpleNamespace(profile_data=None)
        self.import_run = SimpleNamespace(id="import-recovery")

    async def update_project(self, _project_id: str, **values):
        self.project_updates.append(values)

    async def latest_import(self, _project_id: str):
        return self.import_run

    async def get_import(self, _import_id: str):
        return SimpleNamespace(id=self.import_run.id, project_id="project-recovery")

    async def update_import(self, _import_id: str, **values):
        self.import_updates.append(values)

    async def list_videos(self, _project_id: str):
        return self.videos

    async def get_project(self, _project_id: str):
        return self.project


def _manager_for_remaining(repository: _RemainingRepository) -> TaskManager:
    manager = object.__new__(TaskManager)
    manager.repository = repository
    manager.capacity = _ImmediateCapacity()
    manager.tasks = {}
    manager._replace_reviewed_claims = AsyncMock(return_value=0)
    return manager


@pytest.mark.asyncio
async def test_remaining_work_resumes_video_left_in_processing_state() -> None:
    video = SimpleNamespace(
        id="video-interrupted",
        status="processing",
        project_id="project-recovery",
        import_id="import-recovery",
    )
    repository = _RemainingRepository([video])
    manager = _manager_for_remaining(repository)

    async def complete_video(_video_id: str) -> None:
        video.status = "ready"

    manager._process_video = AsyncMock(side_effect=complete_video)

    await manager._run_remaining("project-recovery")

    manager._process_video.assert_awaited_once_with(video.id)


@pytest.mark.asyncio
async def test_remaining_work_reports_partial_completion_when_a_video_fails() -> None:
    failed_video = SimpleNamespace(
        id="video-failed",
        status="failed",
        project_id="project-partial",
        import_id="import-recovery",
    )
    ready_video = SimpleNamespace(
        id="video-ready",
        status="ready",
        project_id="project-partial",
        import_id="import-recovery",
    )
    repository = _RemainingRepository([failed_video, ready_video])
    manager = _manager_for_remaining(repository)
    manager._process_video = AsyncMock(return_value=None)

    await manager._run_remaining("project-partial")

    assert repository.project_updates[-1]["status"] == "ready_with_errors"
    assert repository.import_updates[-1]["status"] == "completed_with_errors"


async def _seed_interrupted_project(subtitle_path: Path) -> tuple[str, str]:
    engine = create_engine(get_settings())
    await initialize_database(engine)
    repository = Repository(create_session_factory(engine))
    project = await repository.create_project("重启恢复测试")
    import_run = await repository.create_import(
        project.id,
        mode="file_upload",
        source_url=None,
        authorization_confirmed=True,
    )
    video = await repository.add_video(
        project_id=project.id,
        import_id=import_run.id,
        platform="upload",
        platform_video_id="restart-recovery-subtitle",
        title="重启恢复字幕",
        local_path=str(subtitle_path),
        status="processing",
        stage="transcribe",
        progress=42,
    )
    profile = {
        "one_liner": "用于验证任务恢复的测试档案",
        "audience": "测试用户",
        "domains": ["学习方法"],
        "recurring_topics": ["学习方法"],
        "terminology": [],
        "communication_style": ["直接解释"],
        "answer_boundaries": [],
    }
    await repository.save_profile(project.id, profile, [], status="confirmed")
    await repository.update_project(
        project.id,
        status="processing",
        current_step="处理完整视频档案",
    )
    await repository.update_import(import_run.id, status="processing_all", stage="transcribe")
    await engine.dispose()
    return project.id, video.id


def test_application_startup_recovers_interrupted_processing(tmp_path: Path) -> None:
    subtitle = tmp_path / "restart.srt"
    subtitle.write_text(
        "1\n00:00:01,000 --> 00:00:08,000\n"
        "学习时间不是最重要的指标，真正重要的是有效反馈。\n",
        encoding="utf-8",
    )
    project_id, video_id = asyncio.run(_seed_interrupted_project(subtitle))

    with TestClient(app) as client:
        deadline = time.time() + 5
        project = {}
        while time.time() < deadline:
            project = client.get(f"/projects/{project_id}").json()
            if project.get("status") == "ready":
                break
            time.sleep(0.05)
        video = client.get(f"/projects/{project_id}/videos").json()[0]

    assert project["status"] == "ready"
    assert video["id"] == video_id
    assert video["status"] == "ready"
