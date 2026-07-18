"use client";

import { ArrowUp, BotMessageSquare, ExternalLink, FileSearch, LoaderCircle, MessageCircleQuestion, ShieldCheck, Sparkles, Timer, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { EvidenceDrawer } from "@/components/evidence-drawer";
import type { AskResponse, Evidence, Project } from "@/lib/types";
import { formatTimestamp, withVideoTimestamp } from "@/lib/video-url";

const fallbackSuggestions = [
  "这个博主反复强调哪些观点？",
  "哪些建议有明确的原视频证据？",
  "他的观点在不同视频里有变化吗？",
];

export function AskView({ project }: { project: Project }) {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<AskResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState(fallbackSuggestions);
  const [selectedEvidence, setSelectedEvidence] = useState<Evidence | null>(null);

  useEffect(() => {
    let active = true;
    api.getProfile(project.id)
      .then((response) => {
        if (!active) return;
        const topics = response.profile?.recurring_topics.filter(Boolean).slice(0, 3) ?? [];
        if (topics.length) {
          setSuggestions(topics.map((topic) => `这个博主如何理解“${topic}”？`));
        }
      })
      .catch(() => undefined);
    return () => { active = false; };
  }, [project.id]);

  async function submit(value = question) {
    const clean = value.trim();
    if (clean.length < 2) return;
    setQuestion(clean);
    setLoading(true);
    setError(null);
    try {
      setResult(await api.ask(project.id, clean));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "问答失败，请重试");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="view-stack ask-view">
      <section className="ask-hero">
        <p className="section-index">04 / 有出处的问答</p>
        <h1>不是问万能AI，<br />是查这个博主说过什么。</h1>
        <p className="view-lead">CreatorLens不会冒充博主。回答只使用档案中的观点，并把每个结论连接回原视频。</p>
        <div className="question-composer">
          <textarea
            aria-label="向博主档案提问"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if ((event.ctrlKey || event.metaKey) && event.key === "Enter") void submit();
            }}
            placeholder="例如：这个博主怎么看待高三阶段的焦虑？"
            rows={3}
          />
          <button type="button" aria-label="发送问题" onClick={() => void submit()} disabled={loading || question.trim().length < 2}>
            {loading ? <LoaderCircle className="spin" size={20} /> : <ArrowUp size={20} />}
          </button>
        </div>
        <div className="question-suggestions">
          <span>可以这样问</span>
          {suggestions.map((item) => <button type="button" key={item} onClick={() => void submit(item)}>{item}</button>)}
        </div>
      </section>

      {error && <div className="inline-error" role="alert"><TriangleAlert size={17} />{error}</div>}

      {result ? (
        <section className="answer-layout" aria-live="polite">
          <article className="answer-paper">
            <header>
              <span><Sparkles size={17} />档案回答</span>
              <span>{evidenceStrengthLabel(result.confidence)}</span>
            </header>
            <h2>{result.question}</h2>
            <div className="answer-copy">{result.answer}</div>
            <footer>
              <div><ShieldCheck size={16} /><span>AI 根据右侧证据整理，请结合原视频判断。</span></div>
              {result.evidence.length === 0 && result.limitations.length > 0 && (
                <p>现有资料没有找到足够依据，可以换一种问法或补充相关视频。</p>
              )}
            </footer>
          </article>

          <aside className="answer-evidence">
            <div className="section-heading-row"><h2>回答依据</h2><span>{result.evidence.length}条</span></div>
            {result.evidence.map((item, index) => (
              <article key={item.evidence_id}>
                <div className="evidence-rank">证据 {index + 1} · {item.source_kind === "transcript_chunk" ? "原始字幕片段" : "审查观点"}</div>
                <blockquote>{item.excerpt}</blockquote>
                <div className="evidence-source">
                  <strong>{item.video_title}</strong>
                  {item.start_seconds !== null && <span><Timer size={13} />{formatTimestamp(item.start_seconds)}</span>}
                </div>
                <div className="answer-evidence-actions">
                  <button type="button" onClick={() => setSelectedEvidence(item)}><FileSearch size={14} />查看上下文</button>
                  {item.source_url && <a href={withVideoTimestamp(item.source_url, item.start_seconds)} target="_blank" rel="noreferrer">原视频<ExternalLink size={14} /></a>}
                </div>
              </article>
            ))}
          </aside>
        </section>
      ) : !loading && (
        <section className="ask-empty">
          <span><MessageCircleQuestion size={30} /></span>
          <h2>从一个真实问题开始</h2>
          <p>输入你真正想了解的问题，我们会用博主说过的话作答。</p>
          <div><BotMessageSquare size={16} />资料里没有依据时，会明确告诉你“没有找到”。</div>
        </section>
      )}
      {selectedEvidence && (
        <EvidenceDrawer
          videoId={selectedEvidence.video_id}
          videoTitle={selectedEvidence.video_title}
          sourceUrl={selectedEvidence.source_url}
          startSeconds={selectedEvidence.start_seconds}
          onClose={() => setSelectedEvidence(null)}
        />
      )}
    </div>
  );
}

function evidenceStrengthLabel(confidence: number) {
  if (confidence >= 0.75) return "证据较充分";
  if (confidence >= 0.55) return "证据可参考";
  return "证据较有限";
}
