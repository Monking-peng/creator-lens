# Product definition

## One sentence

CreatorLens is a creator-authorized archive assistant that reads past videos, learns how the creator's views are organized, and lets an audience retrieve those views with verifiable citations.

## Primary user journey

1. Create a creator workspace.
2. Confirm authorization and paste a platform URL, or upload a batch of supported files.
3. Watch the discovered inventory enter a bounded processing queue.
4. Let the system process a small representative sample.
5. Confirm or edit the generated Creator Profile.
6. Process the remaining archive.
7. Ask questions and inspect the exact supporting moments.

## The answer contract

Every substantive answer must include:

- the answer in plain language;
- the creator's relevant position, without impersonating the creator;
- source video and original URL;
- timestamp range when available;
- a short transcript excerpt;
- confidence and any disagreement or time-related caveat.
- an in-app view of the surrounding raw transcript for context.

If the archive does not contain enough evidence, the agent says so instead of filling the gap from general model knowledge.

## Explicit non-goals for v1

- Social login and multi-tenant billing.
- User comments and Bilibili danmaku.
- Automatic publishing back to platforms.
- Fine-tuning a foundation model on creator content.
- Complex authorization withdrawal workflows.
- Hard-coded assumptions about education, headphones, or any other creator category.
