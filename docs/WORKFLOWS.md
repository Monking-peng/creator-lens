# Workflows

## Import

1. Validate the parsed platform hostname or a bounded batch of uploaded files.
2. Create an import run after authorization confirmation.
3. Discover video entries and deduplicate platform items by platform ID and uploads by content hash.
4. Prefer subtitles; acquire audio only when text is unavailable.
5. Put videos into the bounded processing queue.

## Creator Profile

1. Cluster inventory titles and metadata.
2. Select up to three time-distributed samples.
3. Process sample transcripts.
4. Infer audience, themes, entities, vocabulary, response style, and uncertainty rules.
5. Show evidence behind every profile field.
6. Accept creator edits and store the confirmed profile version.

## Ask

1. Classify question and identify constraints.
2. Retrieve reviewed claims and larger raw-transcript passages.
3. Rank by semantic similarity, lexical signals, source quality, and recency.
4. Draft an answer only from retrieved evidence.
5. Verify citation ranges and paragraph-level lexical support; fall back to extractive assembly on failure.
6. Return answer, evidence cards, confidence, and an in-app raw-context reader.

## Evaluation

The current runtime evaluation reports processing coverage, claim availability, timestamp coverage, review/index coverage, real-question evidence confidence, and saved bad cases. Unit and integration tests cover unsupported-answer refusal, semantic-noise rejection, citation fallback, ASR correction, queue limits, restart recovery, and upload boundaries. A larger curated golden-question benchmark remains future work.
