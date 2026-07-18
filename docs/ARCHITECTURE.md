# Architecture

## Product boundary

CreatorLens is domain-neutral. Creator category, audience, recurring themes, vocabulary, tone, and evidence boundaries are inferred from a sample of that creator's own archive, then shown as an editable profile for confirmation.

## System layers

### 1. Product interface

The Next.js application exposes five work areas: processing, Creator Profile, evidence library, Ask, and archive quality. Correction history and raw transcript context use progressive disclosure so the primary pages remain readable.

### 2. Deterministic ingestion pipeline

The conceptual video pipeline is explicit and retryable:

DISCOVER -> ACQUIRE -> NORMALIZE -> TRANSCRIBE -> SEGMENT -> EXTRACT -> INDEX -> READY

Deterministic stages do not use an agent. The current demo records status, progress, transcript source/model, timestamped output, and actionable failure reason for each video.

### 3. Agent workflows

LangGraph currently owns the question-answer workflow:

- hybrid evidence retrieval;
- answer synthesis;
- citation verification and confidence calculation.

Sampling, transcript normalization, stable-ID generation, and queue control remain deterministic Python stages. Qwen API calls are bounded tools inside those stages rather than an unconstrained autonomous agent.

### 4. Evidence and runtime layer

- The rapid demo uses SQLite for projects, imports, videos, timestamped transcript JSON, claims, review traces, answers, and 256-dimensional embeddings.
- The repository and `infra` topology preserve a migration path to PostgreSQL/pgvector, Redis, and MinIO; those services are not required by the current demo runtime.
- Local storage keeps uploaded artifacts and cloud transcription results.
- Private Alibaba OSS is only a temporary handoff layer for cloud ASR; remote audio is deleted after each terminal job.
- A Python task manager owns the global five-video semaphore, persists progress in SQLite, and resumes interrupted database work after service restart.
- A separate GPU semaphore permits one local Qwen3-ASR job at a time.

## Two-phase processing

### Phase A: understand the creator

The system discovers the full inventory and selects up to three time-distributed samples (oldest, middle, newest). Qwen returns a structured draft whose visible fields cite source segment IDs; invalid evidence references are discarded. If the API is unavailable, the system produces an editable draft explicitly labelled as rule-generated.

### Phase B: process the archive

After profile confirmation, the remaining videos are processed and reviewed against the confirmed terminology and topic taxonomy. The profile guides grouping and review but never changes the raw transcript or suppresses contradictory source evidence.

## Retrieval and answer path

QUESTION -> HYBRID RETRIEVAL -> SYNTHESIZE -> CITATION CHECK -> ANSWER

Hybrid retrieval combines `qwen3.7-text-embedding` cosine similarity, Chinese lexical overlap, topic match, title signals, and recency across two layers: reviewed claims and larger timestamped raw-transcript passages. This prevents long videos from becoming invisible when the curated claim list is deliberately small.

## Core records

- ProjectRecord: one creator workspace plus editable profile JSON and evidence samples.
- ImportRecord: one authorized URL, manifest, file, or demo import run.
- VideoRecord: original URL/platform metadata, local artifact, progress, raw transcript, timestamped segments, and embedded retrieval passages.
- ClaimRecord: reviewed statement, original text, correction trace, topic, source timestamps, and semantic vector.
- AnswerRecord: question, answer, evidence cards, confidence, and LangGraph retrieval trace.
- EvaluationReport: computed on demand from videos, claims, and saved real questions.

## Model policy

- Preferred missing-subtitle ASR: Alibaba Model Studio `qwen3-asr-flash-filetrans`.
- Offline ASR fallback: Qwen/Qwen3-ASR-1.7B.
- Offline timestamp alignment: Qwen/Qwen3-ForcedAligner-0.6B.
- Offline low-memory fallback: Qwen/Qwen3-ASR-0.6B.
- Content review and answer synthesis: `qwen-plus`.
- Semantic index: `qwen3.7-text-embedding`, 256 dimensions.
- Existing creator-provided or platform-provided subtitles take precedence.
- Raw transcripts are immutable evidence. Published claim corrections must pass deterministic conservative guards even when proposed by Qwen.
- Citation verification checks valid evidence numbers and paragraph-level lexical support. Failed generations are replaced with direct source-claim assembly rather than receiving a fabricated citation.

## Concurrency

No more than five video pipelines are active. Download, cloud ASR, parsing, review, and indexing may overlap. If the cloud path is unavailable, local GPU ASR is serialized to one job so five active videos never mean five model copies.
