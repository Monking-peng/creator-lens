import asyncio
import hashlib
import shutil
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

from creator_lens.adapters.sources import is_supported_bilibili_url
from creator_lens.agent_graph import CreatorKnowledgeAgent
from creator_lens.cloud_asr import cloud_asr_configured
from creator_lens.database import create_engine, create_session_factory, initialize_database
from creator_lens.domain import (
    AskRequest,
    AskResponse,
    ClaimRead,
    CreatorProjectCreate,
    CreatorProjectDetail,
    CreatorProjectSummary,
    EvaluationCheck,
    EvaluationReport,
    EvidenceCard,
    HealthResponse,
    ImportRequest,
    ImportRunRead,
    LibraryRead,
    ManifestImportRequest,
    ProfilePayload,
    ProfileRead,
    RuntimePolicy,
    TranscriptRead,
    TranscriptSegmentRead,
    VideoRead,
)
from creator_lens.intelligence import GroundedAnswerer, evaluate_project
from creator_lens.models import ImportRecord, ProjectRecord, VideoRecord
from creator_lens.queue import VideoCapacityController
from creator_lens.repository import Repository
from creator_lens.semantic_retrieval import SemanticEmbedder
from creator_lens.settings import get_settings
from creator_lens.task_manager import TaskManager

SUPPORTED_UPLOAD_SUFFIXES = {
    ".mp4",
    ".mov",
    ".mkv",
    ".webm",
    ".mp3",
    ".wav",
    ".m4a",
    ".flac",
    ".srt",
    ".vtt",
    ".ass",
    ".ssa",
    ".lrc",
    ".txt",
    ".md",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    engine = create_engine(settings)
    await initialize_database(engine)
    repository = Repository(create_session_factory(engine))
    capacity = VideoCapacityController(
        max_active_videos=settings.max_active_videos,
        max_gpu_asr_jobs=settings.max_gpu_asr_jobs,
    )
    app.state.engine = engine
    app.state.repository = repository
    app.state.capacity = capacity
    app.state.tasks = TaskManager(repository, settings, capacity)
    app.state.answerer = GroundedAnswerer(settings)
    app.state.embedder = SemanticEmbedder(settings)
    app.state.agent = CreatorKnowledgeAgent(
        repository, app.state.answerer, app.state.embedder
    )
    await app.state.tasks.recover_interrupted_tasks()
    yield
    await app.state.tasks.shutdown()
    await engine.dispose()


app = FastAPI(
    title="CreatorLens API",
    version="0.2.0",
    description="Authorized creator archive ingestion and traceable knowledge agent.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3020", "http://127.0.0.1:3020"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def repo() -> Repository:
    return app.state.repository


@app.get("/health", response_model=HealthResponse, tags=["system"])
async def health() -> HealthResponse:
    return HealthResponse()


@app.get("/runtime-policy", response_model=RuntimePolicy, tags=["system"])
async def runtime_policy() -> RuntimePolicy:
    settings = get_settings()
    return RuntimePolicy(
        max_active_videos=settings.max_active_videos,
        max_gpu_asr_jobs=settings.max_gpu_asr_jobs,
        primary_asr_model=settings.asr_model,
        aligner_model=settings.aligner_model,
        fallback_asr_model=settings.asr_fallback_model,
        llm_model=settings.llm_model,
        llm_configured=bool(settings.llm_api_key),
        cloud_asr_model=settings.cloud_asr_model,
        cloud_asr_configured=cloud_asr_configured(settings),
        embedding_model=settings.embedding_model,
        semantic_retrieval_enabled=bool(settings.llm_api_key),
        content_review_enabled=settings.content_review_enabled,
        content_review_mode="qwen_api" if settings.llm_api_key else "local_fallback",
    )


@app.get("/capacity", tags=["system"])
async def capacity() -> dict:
    snapshot = await app.state.capacity.snapshot()
    return {
        "active_videos": snapshot.active_videos,
        "active_gpu_asr_jobs": snapshot.active_gpu_asr_jobs,
        "max_active_videos": snapshot.max_active_videos,
        "max_gpu_asr_jobs": snapshot.max_gpu_asr_jobs,
    }


@app.get("/projects", response_model=list[CreatorProjectSummary], tags=["projects"])
async def list_projects() -> list[CreatorProjectSummary]:
    projects = await repo().list_projects()
    return [await _project_summary(project) for project in projects]


@app.post(
    "/projects",
    response_model=CreatorProjectSummary,
    status_code=status.HTTP_201_CREATED,
    tags=["projects"],
)
async def create_project(payload: CreatorProjectCreate) -> CreatorProjectSummary:
    project = await repo().create_project(payload.display_name)
    return await _project_summary(project)


@app.post(
    "/demo",
    response_model=CreatorProjectSummary,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["projects"],
)
async def create_demo() -> CreatorProjectSummary:
    project = await repo().create_project("认知博主示例档案")
    app.state.tasks.start_demo(project.id)
    return await _project_summary(project)


@app.get("/projects/{project_id}", response_model=CreatorProjectDetail, tags=["projects"])
async def get_project(project_id: str) -> CreatorProjectDetail:
    project = await _require_project(project_id)
    summary = await _project_summary(project)
    latest = await repo().latest_import(project_id)
    return CreatorProjectDetail(
        **summary.model_dump(), latest_import=_import_read(latest) if latest else None
    )


@app.post(
    "/projects/{project_id}/cancel",
    response_model=CreatorProjectSummary,
    tags=["projects"],
)
async def cancel_project(project_id: str) -> CreatorProjectSummary:
    await _require_project(project_id)
    await app.state.tasks.cancel_project(project_id)
    project = await _require_project(project_id)
    return await _project_summary(project)


@app.post(
    "/projects/{project_id}/resume",
    response_model=CreatorProjectSummary,
    tags=["projects"],
)
async def resume_project(project_id: str) -> CreatorProjectSummary:
    await _require_project(project_id)
    await app.state.tasks.resume_project(project_id)
    project = await repo().update_project(
        project_id,
        status="processing",
        current_step="正在恢复处理",
    )
    return await _project_summary(project)


@app.delete(
    "/projects/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["projects"],
)
async def delete_project(project_id: str) -> Response:
    await _require_project(project_id)
    await app.state.tasks.cancel_project(project_id)
    await repo().delete_project(project_id)
    settings = get_settings()
    for directory in (
        Path(settings.data_dir) / "uploads" / project_id,
        Path(settings.data_dir) / "imports" / project_id,
        Path(settings.data_dir) / "cloud-asr" / project_id,
    ):
        await asyncio.to_thread(shutil.rmtree, directory, ignore_errors=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post(
    "/projects/{project_id}/imports/url",
    response_model=ImportRunRead,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["imports"],
)
async def import_url(project_id: str, payload: ImportRequest) -> ImportRunRead:
    await _require_project(project_id)
    if not payload.authorization_confirmed:
        raise HTTPException(status_code=422, detail="请先确认已获得博主内容处理授权")
    source_url = str(payload.source_url)
    if not is_supported_bilibili_url(source_url):
        raise HTTPException(status_code=422, detail="第一版URL导入仅支持B站，请改用文件上传")
    import_run = await repo().create_import(
        project_id,
        mode="platform_url",
        source_url=source_url,
        authorization_confirmed=True,
    )
    app.state.tasks.start_import(import_run.id)
    return _import_read(import_run)


@app.post(
    "/projects/{project_id}/imports/manifest",
    response_model=ImportRunRead,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["imports"],
)
async def import_manifest(project_id: str, payload: ManifestImportRequest) -> ImportRunRead:
    await _require_project(project_id)
    if not payload.authorization_confirmed:
        raise HTTPException(status_code=422, detail="请先确认已获得博主内容处理授权")

    source_url = str(payload.source_url)
    if not is_supported_bilibili_url(source_url):
        raise HTTPException(status_code=422, detail="第一版导入清单仅支持B站视频")

    unique_videos = {item.platform_video_id: item for item in payload.videos}
    if len(unique_videos) != len(payload.videos):
        raise HTTPException(status_code=422, detail="视频清单中存在重复的BV号")
    if any(
        not is_supported_bilibili_url(str(item.source_url))
        for item in payload.videos
    ):
        raise HTTPException(status_code=422, detail="视频清单中包含非B站链接")

    import_run = await repo().create_import(
        project_id,
        mode="platform_manifest",
        source_url=source_url,
        authorization_confirmed=True,
    )
    for item in payload.videos:
        await repo().add_video(
            project_id=project_id,
            import_id=import_run.id,
            platform="bilibili",
            platform_video_id=item.platform_video_id,
            title=item.title,
            source_url=str(item.source_url),
            published_at=item.published_at,
            duration_seconds=item.duration_seconds,
            thumbnail_url=str(item.thumbnail_url) if item.thumbnail_url else None,
        )
    app.state.tasks.start_import(import_run.id)
    return _import_read(import_run)


@app.post(
    "/projects/{project_id}/imports/files",
    response_model=ImportRunRead,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["imports"],
)
async def import_files(
    project_id: str,
    authorization_confirmed: Annotated[bool, Form()],
    files: Annotated[list[UploadFile], File()],
) -> ImportRunRead:
    await _require_project(project_id)
    if not authorization_confirmed:
        raise HTTPException(status_code=422, detail="请先确认已获得博主内容处理授权")
    settings = get_settings()
    if len(files) > settings.max_upload_files:
        raise HTTPException(
            status_code=413,
            detail=f"一次最多上传 {settings.max_upload_files} 个文件，请分批上传",
        )
    valid_files = [
        file
        for file in files
        if Path(file.filename or "").suffix.lower() in SUPPORTED_UPLOAD_SUFFIXES
    ]
    if not valid_files:
        raise HTTPException(status_code=422, detail="没有识别到支持的视频、音频或字幕文件")
    import_run = await repo().create_import(
        project_id,
        mode="file_upload",
        source_url=None,
        authorization_confirmed=True,
    )
    upload_dir = Path(settings.data_dir) / "uploads" / project_id / import_run.id
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored: list[dict] = []
    total_bytes = 0
    try:
        for index, upload in enumerate(valid_files, start=1):
            filename = Path(upload.filename or "未命名文件").name
            destination = upload_dir / f"{index:03d}-{filename}"
            remaining_total = settings.max_upload_total_bytes - total_bytes
            maximum_bytes = min(settings.max_upload_file_bytes, remaining_total)
            digest, size = await _store_upload(upload, destination, maximum_bytes)
            total_bytes += size
            stored.append(
                {
                    "digest": digest,
                    "filename": filename,
                    "destination": destination,
                }
            )
    except UploadLimitExceeded as exc:
        shutil.rmtree(upload_dir, ignore_errors=True)
        await repo().delete_import(import_run.id)
        raise HTTPException(status_code=413, detail=str(exc)) from exc

    for item in stored:
        await repo().add_video(
            project_id=project_id,
            import_id=import_run.id,
            platform="upload",
            platform_video_id=item["digest"][:32],
            title=Path(item["filename"]).stem,
            source_url=None,
            local_path=str(item["destination"].resolve()),
        )
    app.state.tasks.start_import(import_run.id)
    return _import_read(import_run)


class UploadLimitExceeded(RuntimeError):
    pass


async def _store_upload(
    upload: UploadFile,
    destination: Path,
    maximum_bytes: int,
) -> tuple[str, int]:
    if maximum_bytes <= 0:
        raise UploadLimitExceeded("本次上传文件总大小超过限制，请分批上传")
    digest = hashlib.sha256()
    size = 0
    try:
        with destination.open("wb") as output:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > maximum_bytes:
                    raise UploadLimitExceeded("单个文件或本次上传总大小超过限制")
                digest.update(chunk)
                output.write(chunk)
    except Exception:
        await asyncio.to_thread(destination.unlink, missing_ok=True)
        raise
    finally:
        await upload.close()
    return digest.hexdigest(), size


@app.get("/imports/{import_id}", response_model=ImportRunRead, tags=["imports"])
async def get_import(import_id: str) -> ImportRunRead:
    import_run = await repo().get_import(import_id)
    if import_run is None:
        raise HTTPException(status_code=404, detail="导入任务不存在")
    return _import_read(import_run)


@app.get("/projects/{project_id}/videos", response_model=list[VideoRead], tags=["library"])
async def list_videos(project_id: str) -> list[VideoRead]:
    await _require_project(project_id)
    return [_video_read(video) for video in await repo().list_videos(project_id)]


@app.get("/videos/{video_id}/transcript", response_model=TranscriptRead, tags=["library"])
async def get_video_transcript(video_id: str) -> TranscriptRead:
    video = await repo().get_video(video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="视频不存在")
    local_path = Path(video.local_path) if video.local_path else None
    return TranscriptRead(
        video_id=video.id,
        video_title=video.title,
        source_url=video.source_url,
        source_available=bool(local_path and local_path.is_file()),
        transcript_source=video.transcript_source,
        segments=[
            TranscriptSegmentRead.model_validate(segment)
            for segment in video.transcript_segments or []
        ],
    )


@app.get("/videos/{video_id}/source", tags=["library"])
async def get_video_source(video_id: str):
    video = await repo().get_video(video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="视频不存在")
    path = Path(video.local_path) if video.local_path else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="这条内容没有可直接打开的本地原文件")
    return FileResponse(path, filename=path.name)


@app.post("/videos/{video_id}/retry", response_model=VideoRead, tags=["imports"])
async def retry_video(video_id: str) -> VideoRead:
    video = await repo().get_video(video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="视频不存在")
    video = await repo().update_video(
        video_id,
        status="queued",
        stage="acquire",
        progress=0,
        error_message=None,
    )
    app.state.tasks.start_video(video_id)
    return _video_read(video)


@app.get("/projects/{project_id}/profile", response_model=ProfileRead, tags=["profile"])
async def get_profile(project_id: str) -> ProfileRead:
    project = await _require_project(project_id)
    return ProfileRead(
        project_id=project.id,
        status=project.profile_status,
        profile=ProfilePayload.model_validate(project.profile_data)
        if project.profile_data
        else None,
        evidence=project.profile_evidence or [],
        generated_by=_profile_generation_label(project.profile_generated_by),
    )


@app.put("/projects/{project_id}/profile", response_model=ProfileRead, tags=["profile"])
async def confirm_profile(project_id: str, payload: ProfilePayload) -> ProfileRead:
    await _require_project(project_id)
    project = await repo().save_profile(
        project_id,
        profile_data=payload.model_dump(),
        evidence=(await repo().get_project(project_id)).profile_evidence or [],
        status="confirmed",
    )
    app.state.tasks.start_remaining(project_id)
    return ProfileRead(
        project_id=project.id,
        status="confirmed",
        profile=payload,
        evidence=project.profile_evidence or [],
        generated_by=_profile_generation_label(project.profile_generated_by),
    )


@app.get("/projects/{project_id}/library", response_model=LibraryRead, tags=["library"])
async def get_library(project_id: str) -> LibraryRead:
    await _require_project(project_id)
    rows = await repo().list_claim_rows(project_id)
    claims = [_claim_read(claim, video) for claim, video in rows]
    topic_counts = Counter(claim.topic for claim, _ in rows)
    videos = await repo().list_videos(project_id)
    return LibraryRead(
        topics=[{"name": name, "count": count} for name, count in topic_counts.most_common()],
        claims=claims,
        total_claims=len(claims),
        ready_videos=sum(video.status == "ready" for video in videos),
    )


@app.post(
    "/projects/{project_id}/content-review",
    status_code=status.HTTP_202_ACCEPTED,
    tags=["library"],
)
async def run_content_review(project_id: str) -> dict:
    await _require_project(project_id)
    settings = get_settings()
    app.state.tasks.start_review(project_id)
    return {
        "status": "queued",
        "mode": "qwen_api" if settings.llm_api_key else "local_fallback",
        "message": "已开始重新审查完成视频；原始转录不会被修改",
    }


@app.get("/projects/{project_id}/content-review", tags=["library"])
async def content_review_status(project_id: str) -> dict:
    await _require_project(project_id)
    running = app.state.tasks.is_running(f"review:{project_id}")
    return {"status": "running" if running else "idle"}


@app.post("/projects/{project_id}/ask", response_model=AskResponse, tags=["agent"])
async def ask(project_id: str, payload: AskRequest) -> AskResponse:
    await _require_project(project_id)
    result = await app.state.agent.ask(project_id, payload.question)
    ranked = result.get("ranked_evidence", [])
    evidence = [
        EvidenceCard(
            evidence_id=claim.id,
            claim_id=(
                claim.id
                if getattr(claim, "source_kind", "claim") == "claim"
                else None
            ),
            source_kind=getattr(claim, "source_kind", "claim"),
            video_id=video.id,
            video_title=video.title,
            source_url=video.source_url,
            excerpt=claim.excerpt,
            start_seconds=claim.start_seconds,
            end_seconds=claim.end_seconds,
            published_at=video.published_at,
            relevance=round(score, 3),
        )
        for score, claim, video in ranked
    ]
    confidence = result.get("confidence", 0.0)
    record = await repo().save_answer(
        project_id,
        payload.question,
        result["answer"],
        [item.model_dump(mode="json") for item in evidence],
        confidence,
        result.get("trace", []),
    )
    return AskResponse(
        id=record.id,
        question=payload.question,
        answer=result["answer"],
        confidence=confidence,
        evidence=evidence,
        limitations=result.get("limitations", []),
        generated_by=result.get("generated_by", "证据编排器"),
    )


@app.get("/projects/{project_id}/evaluation", response_model=EvaluationReport, tags=["evaluation"])
async def evaluation(project_id: str) -> EvaluationReport:
    await _require_project(project_id)
    videos = await repo().list_videos(project_id)
    claims = await repo().list_claim_rows(project_id)
    answers = await repo().list_answers(project_id)
    result = evaluate_project(
        videos,
        claims,
        answers,
        semantic_expected=bool(get_settings().llm_api_key),
    )
    return EvaluationReport(
        overall_score=result["overall_score"],
        checks=[EvaluationCheck(**check) for check in result["checks"]],
        bad_cases=result["bad_cases"],
        generated_at=datetime.now(UTC),
    )


async def _require_project(project_id: str) -> ProjectRecord:
    project = await repo().get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="博主档案不存在")
    return project


async def _project_summary(project: ProjectRecord) -> CreatorProjectSummary:
    counts = await repo().video_counts(project.id)
    return CreatorProjectSummary(
        id=project.id,
        display_name=project.display_name,
        status=project.status,
        current_step=project.current_step,
        profile_status=project.profile_status,
        total_videos=counts.get("total", 0),
        ready_videos=counts.get("ready", 0),
        failed_videos=counts.get("failed", 0),
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _import_read(record: ImportRecord) -> ImportRunRead:
    return ImportRunRead(
        id=record.id,
        project_id=record.project_id,
        mode=record.mode,
        source_url=record.source_url,
        status=record.status,
        stage=record.stage,
        message=record.message,
        total_videos=record.total_videos,
        processed_videos=record.processed_videos,
        failed_videos=record.failed_videos,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _video_read(record: VideoRecord) -> VideoRead:
    return VideoRead(
        id=record.id,
        platform=record.platform,
        title=record.title,
        source_url=record.source_url,
        thumbnail_url=record.thumbnail_url,
        published_at=record.published_at,
        duration_seconds=record.duration_seconds,
        status=record.status,
        stage=record.stage,
        progress=record.progress,
        transcript_source=record.transcript_source,
        transcript_preview=(record.transcript_text or "")[:180] or None,
        error_message=record.error_message,
        is_profile_sample=record.is_profile_sample,
    )


def _claim_read(claim, video: VideoRecord) -> ClaimRead:
    return ClaimRead(
        id=claim.id,
        topic=claim.topic,
        text=claim.text,
        excerpt=claim.excerpt,
        original_text=claim.original_text,
        original_excerpt=claim.original_excerpt,
        content_type=claim.content_type or "evergreen_claim",
        temporal_status=claim.temporal_status or "unknown",
        knowledge_value=(
            claim.knowledge_value if claim.knowledge_value is not None else claim.confidence
        ),
        review_status=claim.review_status or "unreviewed",
        review_reason=claim.review_reason,
        corrections=claim.corrections or [],
        reviewed_by=claim.reviewed_by,
        confidence=claim.confidence,
        video_id=video.id,
        video_title=video.title,
        source_url=video.source_url,
        start_seconds=claim.start_seconds,
        end_seconds=claim.end_seconds,
        published_at=video.published_at,
    )


def _profile_generation_label(value: str | None) -> str:
    labels = {
        "ai": "AI 概括",
        "rules": "规则草稿",
        "demo": "内置示例",
    }
    return labels.get(value, "自动草稿")
