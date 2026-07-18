from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, HttpUrl


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    DISCOVERING = "discovering"
    PROFILING = "profiling"
    AWAITING_PROFILE_CONFIRMATION = "awaiting_profile_confirmation"
    PROCESSING = "processing"
    READY = "ready"
    READY_WITH_ERRORS = "ready_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ImportMode(StrEnum):
    PLATFORM_URL = "platform_url"
    PLATFORM_MANIFEST = "platform_manifest"
    FILE_UPLOAD = "file_upload"
    DEMO = "demo"


class PipelineStage(StrEnum):
    DISCOVER = "discover"
    ACQUIRE = "acquire"
    NORMALIZE = "normalize"
    TRANSCRIBE = "transcribe"
    SEGMENT = "segment"
    EXTRACT = "extract"
    INDEX = "index"
    READY = "ready"


class CreatorProjectCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)


class CreatorProjectSummary(BaseModel):
    id: str
    display_name: str
    status: ProjectStatus
    current_step: str
    profile_status: str
    total_videos: int = 0
    ready_videos: int = 0
    failed_videos: int = 0
    created_at: datetime
    updated_at: datetime


class CreatorProjectDetail(CreatorProjectSummary):
    latest_import: "ImportRunRead | None" = None


class ImportRequest(BaseModel):
    authorization_confirmed: bool
    source_url: HttpUrl


class PlatformVideoManifestItem(BaseModel):
    platform_video_id: str = Field(min_length=3, max_length=64)
    title: str = Field(min_length=1, max_length=300)
    source_url: HttpUrl
    published_at: datetime | None = None
    duration_seconds: int | None = Field(default=None, ge=0)
    thumbnail_url: HttpUrl | None = None


class ManifestImportRequest(BaseModel):
    authorization_confirmed: bool
    source_url: HttpUrl
    videos: list[PlatformVideoManifestItem] = Field(min_length=1, max_length=500)


class ImportRunRead(BaseModel):
    id: str
    project_id: str
    mode: ImportMode
    source_url: str | None
    status: str
    stage: PipelineStage
    message: str
    total_videos: int
    processed_videos: int
    failed_videos: int
    created_at: datetime
    updated_at: datetime


class VideoRead(BaseModel):
    id: str
    platform: str
    title: str
    source_url: str | None
    thumbnail_url: str | None
    published_at: datetime | None
    duration_seconds: int | None
    status: str
    stage: PipelineStage
    progress: int
    transcript_source: str | None
    transcript_preview: str | None
    error_message: str | None
    is_profile_sample: bool


class TranscriptSegmentRead(BaseModel):
    id: str
    start_seconds: float | None
    end_seconds: float | None
    text: str


class TranscriptRead(BaseModel):
    video_id: str
    video_title: str
    source_url: str | None
    source_available: bool
    transcript_source: str | None
    segments: list[TranscriptSegmentRead]


class ProfilePayload(BaseModel):
    one_liner: str = Field(min_length=1, max_length=300)
    audience: str = Field(min_length=1, max_length=300)
    domains: list[str] = Field(default_factory=list, max_length=12)
    recurring_topics: list[str] = Field(default_factory=list, max_length=20)
    terminology: list[str] = Field(default_factory=list, max_length=30)
    communication_style: list[str] = Field(default_factory=list, max_length=12)
    answer_boundaries: list[str] = Field(default_factory=list, max_length=12)


class ProfileRead(BaseModel):
    project_id: str
    status: str
    profile: ProfilePayload | None
    evidence: list[dict] = Field(default_factory=list)
    generated_by: str = "自动草稿"


class ClaimRead(BaseModel):
    id: str
    topic: str
    text: str
    excerpt: str
    original_text: str | None = None
    original_excerpt: str | None = None
    content_type: str = "evergreen_claim"
    temporal_status: str = "unknown"
    knowledge_value: float = 0.0
    review_status: str = "unreviewed"
    review_reason: str | None = None
    corrections: list[dict] = Field(default_factory=list)
    reviewed_by: str | None = None
    confidence: float
    video_id: str
    video_title: str
    source_url: str | None
    start_seconds: float | None
    end_seconds: float | None
    published_at: datetime | None


class LibraryRead(BaseModel):
    topics: list[dict]
    claims: list[ClaimRead]
    total_claims: int
    ready_videos: int


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)


class EvidenceCard(BaseModel):
    evidence_id: str
    claim_id: str | None = None
    source_kind: str = "claim"
    video_id: str
    video_title: str
    source_url: str | None
    excerpt: str
    start_seconds: float | None
    end_seconds: float | None
    published_at: datetime | None
    relevance: float


class AskResponse(BaseModel):
    id: str
    question: str
    answer: str
    confidence: float
    evidence: list[EvidenceCard]
    limitations: list[str]
    generated_by: str


class EvaluationCheck(BaseModel):
    name: str
    status: str
    score: float
    detail: str


class EvaluationReport(BaseModel):
    overall_score: float
    checks: list[EvaluationCheck]
    bad_cases: list[dict]
    generated_at: datetime


class RuntimePolicy(BaseModel):
    max_active_videos: int
    max_gpu_asr_jobs: int
    primary_asr_model: str
    aligner_model: str
    fallback_asr_model: str
    subtitle_preferred: bool = True
    llm_model: str
    llm_configured: bool
    cloud_asr_model: str
    cloud_asr_configured: bool
    embedding_model: str
    semantic_retrieval_enabled: bool
    content_review_enabled: bool = True
    content_review_mode: str = "local_fallback"


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "creator-lens-api"
    database: str = "connected"


CreatorProjectDetail.model_rebuild()
