import time
from pathlib import Path

from fastapi.testclient import TestClient

from creator_lens.main import app
from creator_lens.settings import get_settings


def test_health_and_runtime_policy() -> None:
    with TestClient(app) as client:
        health = client.get("/health")
        policy = client.get("/runtime-policy")

    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert policy.status_code == 200
    assert policy.json()["max_active_videos"] == 5
    assert policy.json()["max_gpu_asr_jobs"] == 1
    assert policy.json()["primary_asr_model"] == "Qwen/Qwen3-ASR-1.7B"
    assert policy.json()["content_review_enabled"] is True
    assert policy.json()["content_review_mode"] == "local_fallback"


def test_project_import_requires_authorization() -> None:
    with TestClient(app) as client:
        project = client.post("/projects", json={"display_name": "测试博主"}).json()
        response = client.post(
            f"/projects/{project['id']}/imports/url",
            json={
                "authorization_confirmed": False,
                "source_url": "https://space.bilibili.com/123",
            },
        )

    assert response.status_code == 422
    assert response.json()["detail"]


def test_platform_import_rejects_hostname_spoofing() -> None:
    with TestClient(app) as client:
        app.state.tasks.start_import = lambda _: None
        project = client.post("/projects", json={"display_name": "域名校验测试"}).json()
        response = client.post(
            f"/projects/{project['id']}/imports/url",
            json={
                "authorization_confirmed": True,
                "source_url": "https://example.com/?next=bilibili.com",
            },
        )

    assert response.status_code == 422


def test_same_named_uploads_are_saved_to_distinct_files() -> None:
    first = b"1\n00:00:01,000 --> 00:00:05,000\nfirst subtitle\n"
    second = b"1\n00:00:06,000 --> 00:00:10,000\nsecond subtitle\n"
    with TestClient(app) as client:
        app.state.tasks.start_import = lambda _: None
        project = client.post("/projects", json={"display_name": "同名文件测试"}).json()
        response = client.post(
            f"/projects/{project['id']}/imports/files",
            data={"authorization_confirmed": "true"},
            files=[
                ("files", ("same.srt", first, "application/x-subrip")),
                ("files", ("same.srt", second, "application/x-subrip")),
            ],
        )

    assert response.status_code == 202
    upload_dir = (
        Path(get_settings().data_dir)
        / "uploads"
        / project["id"]
        / response.json()["id"]
    )
    saved = list(upload_dir.glob("*.srt"))
    assert len(saved) == 2
    assert {item.read_bytes() for item in saved} == {first, second}


def test_file_upload_count_is_bounded() -> None:
    files = [
        ("files", (f"{index}.txt", b"valid transcript", "text/plain"))
        for index in range(101)
    ]
    with TestClient(app) as client:
        project = client.post("/projects", json={"display_name": "上传数量测试"}).json()
        response = client.post(
            f"/projects/{project['id']}/imports/files",
            data={"authorization_confirmed": "true"},
            files=files,
        )

    assert response.status_code == 413


def test_project_can_be_cancelled_and_deleted() -> None:
    with TestClient(app) as client:
        project = client.post("/projects", json={"display_name": "生命周期测试"}).json()
        cancelled = client.post(f"/projects/{project['id']}/cancel")
        deleted = client.delete(f"/projects/{project['id']}")
        missing = client.get(f"/projects/{project['id']}")

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert deleted.status_code == 204
    assert missing.status_code == 404


def test_oversized_upload_is_rejected_without_leaving_an_import() -> None:
    settings = get_settings()
    original_file_limit = settings.max_upload_file_bytes
    original_total_limit = settings.max_upload_total_bytes
    settings.max_upload_file_bytes = 1024
    settings.max_upload_total_bytes = 2048
    try:
        with TestClient(app) as client:
            project = client.post(
                "/projects",
                json={"display_name": "上传大小测试"},
            ).json()
            response = client.post(
                f"/projects/{project['id']}/imports/files",
                data={"authorization_confirmed": "true"},
                files={"files": ("large.txt", b"x" * 1025, "text/plain")},
            )
            refreshed = client.get(f"/projects/{project['id']}").json()
    finally:
        settings.max_upload_file_bytes = original_file_limit
        settings.max_upload_total_bytes = original_total_limit

    assert response.status_code == 413
    assert refreshed["latest_import"] is None


def test_verified_platform_manifest_creates_deduplicated_video_records() -> None:
    with TestClient(app) as client:
        app.state.tasks.start_import = lambda _: None
        project = client.post("/projects", json={"display_name": "清单导入测试"}).json()
        response = client.post(
            f"/projects/{project['id']}/imports/manifest",
            json={
                "authorization_confirmed": True,
                "source_url": "https://space.bilibili.com/592917289",
                "videos": [
                    {
                        "platform_video_id": "BV1TC4y1E7eV",
                        "title": "测试视频",
                        "source_url": "https://www.bilibili.com/video/BV1TC4y1E7eV",
                        "published_at": "2023-11-12T00:00:00+08:00",
                        "duration_seconds": 1093,
                    }
                ],
            },
        )
        videos = client.get(f"/projects/{project['id']}/videos").json()

    assert response.status_code == 202
    assert response.json()["mode"] == "platform_manifest"
    assert len(videos) == 1
    assert videos[0]["source_url"] == "https://www.bilibili.com/video/BV1TC4y1E7eV"


def _wait_for_status(client: TestClient, project_id: str, expected: str) -> dict:
    deadline = time.time() + 5
    latest = {}
    while time.time() < deadline:
        latest = client.get(f"/projects/{project_id}").json()
        if latest.get("status") == expected:
            return latest
        time.sleep(0.05)
    raise AssertionError(f"Project did not reach {expected}: {latest}")


def test_demo_reaches_grounded_question_answering() -> None:
    with TestClient(app) as client:
        project = client.post("/demo").json()
        _wait_for_status(client, project["id"], "ready")
        library = client.get(f"/projects/{project['id']}/library").json()
        answer = client.post(
            f"/projects/{project['id']}/ask",
            json={"question": "长期主义是什么意思？"},
        ).json()
        unrelated = client.post(
            f"/projects/{project['id']}/ask",
            json={"question": "这个博主推荐哪一种咖啡机？"},
        ).json()
        client.post(
            f"/projects/{project['id']}/ask",
            json={"question": " 这个博主推荐哪一种咖啡机？ "},
        )
        evaluation = client.get(f"/projects/{project['id']}/evaluation").json()

    assert library["total_claims"] > 0
    assert len(library["topics"]) == 5
    assert answer["evidence"]
    assert len(answer["evidence"]) == 3
    assert "证据" in answer["answer"]
    assert unrelated["evidence"] == []
    no_evidence_cases = [
        item for item in evaluation["bad_cases"] if item["category"] == "no_evidence"
    ]
    assert len(no_evidence_cases) == 1
    assert evaluation["overall_score"] > 0.5


def test_subtitle_upload_generates_profile_and_library() -> None:
    subtitle = """1
00:00:01,000 --> 00:00:08,000
学习时间不是最重要的指标，真正重要的是有效反馈。

2
00:00:09,000 --> 00:00:16,000
建议每次做完题以后记录错误原因，而不是只看答案对错。
"""
    with TestClient(app) as client:
        project = client.post("/projects", json={"display_name": "字幕测试"}).json()
        response = client.post(
            f"/projects/{project['id']}/imports/files",
            data={"authorization_confirmed": "true"},
            files={"files": ("学习方法.srt", subtitle.encode("utf-8"), "application/x-subrip")},
        )
        assert response.status_code == 202
        _wait_for_status(client, project["id"], "awaiting_profile_confirmation")
        profile = client.get(f"/projects/{project['id']}/profile").json()
        assert profile["generated_by"] == "规则草稿"
        assert profile["evidence"]
        assert all(item.get("field") and item.get("excerpt") for item in profile["evidence"])
        confirmed = client.put(
            f"/projects/{project['id']}/profile",
            json=profile["profile"],
        )
        assert confirmed.status_code == 200
        _wait_for_status(client, project["id"], "ready")
        library = client.get(f"/projects/{project['id']}/library").json()
        videos = client.get(f"/projects/{project['id']}/videos").json()
        transcript = client.get(f"/videos/{videos[0]['id']}/transcript")
        source = client.get(f"/videos/{videos[0]['id']}/source")

    assert library["ready_videos"] == 1
    assert library["total_claims"] >= 1
    assert transcript.status_code == 200
    assert transcript.json()["segments"]
    assert transcript.json()["segments"][0]["start_seconds"] == 1.0
    assert source.status_code == 200
    assert "学习时间" in source.content.decode("utf-8")
