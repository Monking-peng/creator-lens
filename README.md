# CreatorLens

CreatorLens turns an authorized creator's video archive into a traceable knowledge agent.

The first product path is intentionally narrow:

1. The creator pastes a Bilibili profile, collection, or video URL, or uploads files.
2. The system discovers the archive and prefers existing subtitles over ASR.
3. Missing transcripts use Alibaba Model Studio Qwen3-ASR when cloud credentials are configured, with local Qwen3-ASR as an offline fallback.
4. A representative sample is sent to Qwen for a structured Creator Profile; a clearly labelled rule draft is used when the API is unavailable.
5. Qwen reviews candidate claims for ASR mistakes, knowledge value, and expired notices without changing the raw transcript.
6. Both reviewed claims and larger raw-transcript passages are embedded with `qwen3.7-text-embedding` and stored with stable evidence IDs.
7. A LangGraph agent performs hybrid retrieval, answer synthesis, and paragraph-level citation verification.
8. Every answer opens an in-app evidence reader with surrounding raw transcript, timestamp, and original source.

## Workspace

- `apps/web`: creator-facing Next.js application.
- `services/api`: FastAPI API, ingestion pipeline, agents, and workers.
- `infra`: optional PostgreSQL/pgvector, Redis, and MinIO production topology.
- `docs`: product, architecture, workflow, and decision records.

## Fixed constraints for v1

- No end-user login.
- Bilibili is the first source adapter.
- Batch upload and authorized URL import are both supported.
- At most five videos are active at once.
- Cloud ASR may process up to five active videos; the optional local fallback still permits only one GPU ASR job.
- Existing subtitles always take priority over ASR.
- The foundation model is not trained on creator videos; the product builds a private retrieval index.

See `docs/ARCHITECTURE.md` for the system design.

## Run on this computer

Double-click `打开CreatorLens.cmd`. It starts the local API and website in the background, waits for both services, and opens `http://localhost:3020`.

Double-click `关闭CreatorLens.cmd` when you want to stop the two local services.

Double-click `安装本地AI模型.cmd` once before processing audio without subtitles. The CUDA runtime is about 2.6 GB and the model weights are downloaded lazily on first use, so this is deliberately separate from ordinary website startup.

The complete example workspace is available from the first screen through “载入完整示例”. It exercises processing, Creator Profile, evidence library, grounded Q&A, and archive-quality checks without requiring model downloads.

Real URL and file imports use this order:

1. creator/platform subtitles;
2. uploaded text files;
3. cloud `qwen3-asr-flash-filetrans` for audio without text when configured;
4. local Qwen3-ASR only when cloud ASR is unavailable.

Cloud audio is uploaded to a private OSS object through a short-lived signed URL and deleted after the transcription succeeds or fails. The local SQLite database remains the source of truth for the demo; raw transcripts, sentence timestamps, review traces, claims, and compact semantic vectors are stored together so evidence can be inspected without a separate managed knowledge-base product.

## AI content review

The raw ASR transcript is immutable evidence. Before a claim enters the visible library,
CreatorLens can send one small batch of claim candidates per video to Qwen through Alibaba
Cloud Model Studio's OpenAI-compatible endpoint. The reviewer:

1. conservatively corrects only approved homophones, `的/地/得`, and punctuation; whole-sentence model rewrites are never published;
2. hides expired live-stream notices, promotions, filler, and incomplete noise;
3. assigns each retained claim to a creator-confirmed topic taxonomy;
4. preserves the original text, correction list, reason, model, and timestamp linkage;
5. stores a 256-dimensional semantic vector for hybrid RAG;
6. falls back to local conservative rules when the API is unavailable.

Copy `.env.example` to `.env` and set `CREATOR_LENS_LLM_API_KEY` to enable the Qwen API.
The configured default is `qwen-plus`. After changing the key, restart CreatorLens once.
Existing completed videos can then be reviewed through
`POST /projects/{project_id}/content-review`.

## Grounded agent workflow

The Ask page is backed by a three-node LangGraph workflow:

1. `retrieve`: search both reviewed claims and timestamped raw-transcript passages using Chinese lexical overlap, creator topic signals, recency, and Qwen semantic-vector similarity;
2. `synthesize`: ask `qwen-plus` for a short answer constrained to the retrieved evidence;
3. `verify_citations`: reject missing, out-of-range, or lexically unsupported paragraph citations; unsafe generations fall back to direct source-claim assembly.

The public quality page reports processing completeness, available claims, timestamp coverage, and failures. Internal evaluation additionally records content-review coverage, semantic-index coverage, real-question evidence strength, and bad cases; those engineering details are intentionally not shown to ordinary users.
