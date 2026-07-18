export type ProjectStatus =
  | "draft"
  | "discovering"
  | "profiling"
  | "awaiting_profile_confirmation"
  | "processing"
  | "ready"
  | "ready_with_errors"
  | "failed"
  | "cancelled";

export type ImportRun = {
  id: string;
  project_id: string;
  mode: "platform_url" | "platform_manifest" | "file_upload" | "demo";
  source_url: string | null;
  status: string;
  stage: string;
  message: string;
  total_videos: number;
  processed_videos: number;
  failed_videos: number;
  created_at: string;
  updated_at: string;
};

export type Project = {
  id: string;
  display_name: string;
  status: ProjectStatus;
  current_step: string;
  profile_status: "missing" | "draft" | "confirmed";
  total_videos: number;
  ready_videos: number;
  failed_videos: number;
  created_at: string;
  updated_at: string;
  latest_import?: ImportRun | null;
};

export type VideoItem = {
  id: string;
  platform: string;
  title: string;
  source_url: string | null;
  thumbnail_url: string | null;
  published_at: string | null;
  duration_seconds: number | null;
  status: string;
  stage: string;
  progress: number;
  transcript_source: string | null;
  transcript_preview: string | null;
  error_message: string | null;
  is_profile_sample: boolean;
};

export type TranscriptResponse = {
  video_id: string;
  video_title: string;
  source_url: string | null;
  source_available: boolean;
  transcript_source: string | null;
  segments: Array<{
    id: string;
    start_seconds: number | null;
    end_seconds: number | null;
    text: string;
  }>;
};

export type ProfilePayload = {
  one_liner: string;
  audience: string;
  domains: string[];
  recurring_topics: string[];
  terminology: string[];
  communication_style: string[];
  answer_boundaries: string[];
};

export type ProfileResponse = {
  project_id: string;
  status: "missing" | "draft" | "confirmed";
  profile: ProfilePayload | null;
  evidence: Array<{
    video_id: string;
    title: string;
    source_url?: string | null;
    reason: string;
    field?: "one_liner" | "audience" | "domains" | "recurring_topics" | "communication_style";
    value?: string;
    segment_id?: string;
    excerpt?: string;
    start_seconds?: number | null;
    end_seconds?: number | null;
  }>;
  generated_by: string;
};

export type Claim = {
  id: string;
  topic: string;
  text: string;
  excerpt: string;
  original_text: string | null;
  original_excerpt: string | null;
  content_type: string;
  temporal_status: string;
  knowledge_value: number;
  review_status: "ai_reviewed" | "local_reviewed" | "unreviewed";
  review_reason: string | null;
  corrections: Array<{
    source: string;
    replacement: string;
    reason: string;
    confidence: number;
  }>;
  reviewed_by: string | null;
  confidence: number;
  video_id: string;
  video_title: string;
  source_url: string | null;
  start_seconds: number | null;
  end_seconds: number | null;
  published_at: string | null;
};

export type LibraryResponse = {
  topics: Array<{ name: string; count: number }>;
  claims: Claim[];
  total_claims: number;
  ready_videos: number;
};

export type Evidence = {
  evidence_id: string;
  claim_id: string | null;
  source_kind: "claim" | "transcript_chunk";
  video_id: string;
  video_title: string;
  source_url: string | null;
  excerpt: string;
  start_seconds: number | null;
  end_seconds: number | null;
  published_at: string | null;
  relevance: number;
};

export type AskResponse = {
  id: string;
  question: string;
  answer: string;
  confidence: number;
  evidence: Evidence[];
  limitations: string[];
  generated_by: string;
};

export type EvaluationReport = {
  overall_score: number;
  checks: Array<{
    name: string;
    status: "passed" | "warning" | "failed";
    score: number;
    detail: string;
  }>;
  bad_cases: Array<{
    category: string;
    video_id: string;
    title: string;
    detail: string;
  }>;
  generated_at: string;
};

export type RuntimePolicy = {
  max_active_videos: number;
  max_gpu_asr_jobs: number;
  primary_asr_model: string;
  aligner_model: string;
  fallback_asr_model: string;
  subtitle_preferred: boolean;
  llm_model: string;
  llm_configured: boolean;
  cloud_asr_model: string;
  cloud_asr_configured: boolean;
  embedding_model: string;
  semantic_retrieval_enabled: boolean;
};

export type ViewName = "processing" | "profile" | "library" | "ask" | "evaluation";
