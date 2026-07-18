"use client";

import { BookOpenText, CalendarDays, ExternalLink, FileSearch, Filter, LoaderCircle, Quote, Search, Timer, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { api } from "@/lib/api";
import { EvidenceDrawer } from "@/components/evidence-drawer";
import type { Claim, LibraryResponse, Project } from "@/lib/types";
import { formatTimestamp, withVideoTimestamp } from "@/lib/video-url";

const PAGE_SIZE = 8;

export function LibraryView({ project }: { project: Project }) {
  const [library, setLibrary] = useState<LibraryResponse | null>(null);
  const [topic, setTopic] = useState("全部");
  const [query, setQuery] = useState("");
  const [visibleCount, setVisibleCount] = useState(PAGE_SIZE);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedEvidence, setSelectedEvidence] = useState<Claim | null>(null);

  useEffect(() => {
    let active = true;
    api.getLibrary(project.id)
      .then((data) => {
        if (!active) return;
        setLibrary(data);
        setVisibleCount(PAGE_SIZE);
      })
      .catch((caught) => active && setError(caught instanceof Error ? caught.message : "资料库读取失败，请重试"))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [project.id]);

  const filtered = useMemo(() => {
    if (!library) return [];
    const normalized = query.trim().toLowerCase();
    return library.claims.filter((claim) => {
      const topicMatch = topic === "全部" || claim.topic === topic;
      const correctionText = claim.corrections
        .map((item) => `${item.source} ${item.replacement} ${item.reason}`)
        .join(" ");
      const searchableText = [
        claim.text,
        claim.excerpt,
        claim.original_text,
        claim.original_excerpt,
        claim.video_title,
        correctionText,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      const textMatch = !normalized || searchableText.includes(normalized);
      return topicMatch && textMatch;
    });
  }, [library, query, topic]);

  const visibleClaims = filtered.slice(0, visibleCount);
  const remainingClaims = Math.max(filtered.length - visibleClaims.length, 0);

  function updateQuery(value: string) {
    setQuery(value);
    setVisibleCount(PAGE_SIZE);
  }

  function updateTopic(value: string) {
    setTopic(value);
    setVisibleCount(PAGE_SIZE);
  }

  if (loading) return <div className="view-loader"><LoaderCircle className="spin" size={26} /><span>正在打开观点资料库…</span></div>;
  if (error) return <div className="empty-state-page"><TriangleAlert size={34} /><h1>资料库读取失败</h1><p>{error}</p></div>;
  if (!library) return <div className="empty-state-page"><BookOpenText size={34} /><h1>资料库暂时不可用</h1></div>;

  return (
    <div className="view-stack library-view">
      <section className="view-heading compact-heading">
        <div>
          <p className="section-index">03 / 观点资料库</p>
          <h1>不是一堆字幕，<br />而是一张观点地图。</h1>
          <p className="view-lead">按主题浏览博主说过什么，点击原视频可以直接跳到对应时间。</p>
        </div>
        <div className="library-stats">
          <span><strong>{library.ready_videos}</strong>已处理视频</span>
          <span><strong>{library.total_claims}</strong>可追溯观点</span>
          <span><strong>{library.topics.length}</strong>内容主题</span>
        </div>
      </section>

      <section className="library-toolbar">
        <div className="search-field"><Search size={17} aria-hidden="true" /><input aria-label="搜索观点或视频" value={query} onChange={(event) => updateQuery(event.target.value)} placeholder="搜索观点或视频" /></div>
        <div className="filter-label"><Filter size={15} />主题</div>
        <div className="topic-pills" aria-label="按主题筛选">
          <button type="button" className={topic === "全部" ? "is-selected" : ""} aria-pressed={topic === "全部"} onClick={() => updateTopic("全部")}>全部 <span>{library.total_claims}</span></button>
          {library.topics.map((item) => (
            <button type="button" key={item.name} className={topic === item.name ? "is-selected" : ""} aria-pressed={topic === item.name} onClick={() => updateTopic(item.name)}>{item.name} <span>{item.count}</span></button>
          ))}
        </div>
      </section>

      <section className="library-results" aria-labelledby="library-results-heading">
        <h2 className="sr-only" id="library-results-heading">观点搜索结果</h2>
        <div className="library-results-head">
          <p className="library-results-count" aria-live="polite" aria-atomic="true">
            <strong>{filtered.length} 条匹配</strong>
            <span>当前显示 {visibleClaims.length} 条</span>
          </p>
          <p className="trust-key">
            <span>每条观点都可以回到<strong>原视频核对</strong></span>
          </p>
        </div>

        <div className="claims-grid" id="library-claims">
          {visibleClaims.map((claim, index) => (
            <article className="claim-card" key={claim.id}>
              <div className="claim-card-top">
                <span className="claim-number">{String(index + 1).padStart(2, "0")}</span>
                <span className="topic-tag">{claim.topic}</span>
              </div>
              <Quote size={23} className="quote-mark" aria-hidden="true" />
              <h2>{claim.text}</h2>
              {shouldShowExcerpt(claim) && <blockquote>{claim.excerpt}</blockquote>}

              <dl className="claim-trust-metadata" aria-label="观点说明">
                <div className="trust-metric is-evidence">
                  <dt>出处定位</dt>
                  <dd>{claim.start_seconds !== null ? "有视频时间点" : "仅文本出处"}</dd>
                </div>
                <div className="trust-metric">
                  <dt>内容类型</dt>
                  <dd>{formatContentType(claim.content_type)}</dd>
                </div>
                <div className="trust-metric">
                  <dt>时效状态</dt>
                  <dd>{formatTemporalStatus(claim.temporal_status)}</dd>
                </div>
              </dl>

              {claim.corrections.length > 0 && (
                <details className="correction-note">
                  <summary>查看原始识别与 {claim.corrections.length} 处纠错</summary>
                  <p className="original-recognition">
                    <strong>原始识别</strong>
                    <span>{claim.original_text ?? "未保留原始识别文本"}</span>
                  </p>
                  <ul>
                    {claim.corrections.map((item, correctionIndex) => (
                      <li key={`${item.source}-${item.replacement}-${correctionIndex}`}>
                        <span className="correction-change">
                          <del>{item.source}</del>
                          <span aria-hidden="true">→</span>
                          <ins>{item.replacement}</ins>
                        </span>
                        <span className="correction-detail">
                          <span>{item.reason}</span>
                        </span>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              <footer>
                <div><strong>{claim.video_title}</strong><span>{claim.published_at && <><CalendarDays size={13} />{formatDate(claim.published_at)}</>}{claim.start_seconds !== null && <><Timer size={13} />{formatTimestamp(claim.start_seconds)}</>}</span></div>
                <div className="claim-source-actions">
                  <button type="button" onClick={() => setSelectedEvidence(claim)}><FileSearch size={14} />查看上下文</button>
                  {claim.source_url ? <a href={withVideoTimestamp(claim.source_url, claim.start_seconds)} target="_blank" rel="noreferrer">原视频<ExternalLink size={14} /></a> : <span className="uploaded-source">上传素材</span>}
                </div>
              </footer>
            </article>
          ))}
          {!filtered.length && <div className="empty-panel"><Search size={26} /><strong>没有找到匹配观点</strong><span>换一个关键词或切换到“全部”主题。</span></div>}
        </div>

        {remainingClaims > 0 && (
          <div className="library-load-more">
            <button
              type="button"
              aria-controls="library-claims"
              aria-label={`加载更多观点，还有 ${remainingClaims} 条`}
              onClick={() => setVisibleCount((count) => Math.min(count + PAGE_SIZE, filtered.length))}
            >
              <span>加载更多</span>
              <small>还有 {remainingClaims} 条</small>
            </button>
          </div>
        )}
      </section>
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

function shouldShowExcerpt(claim: Claim) {
  const excerpt = claim.excerpt.trim();
  return Boolean(excerpt && normalizeText(excerpt) !== normalizeText(claim.text));
}

function normalizeText(value: string) {
  return value.trim().replace(/\s+/g, " ");
}

function formatContentType(value: string) {
  const labels: Record<string, string> = {
    evergreen_claim: "长期观点",
    method: "方法",
    personal_experience: "个人经验",
    temporary_notice: "临时通知",
    promotion: "推广",
    filler: "过渡内容",
    noise: "噪声",
    uncertain: "待确认",
  };
  return labels[value] ?? "待确认";
}

function formatTemporalStatus(value: string) {
  const labels: Record<string, string> = {
    evergreen: "长期有效",
    current: "当前有效",
    expired: "已过期",
    unknown: "时效未知",
  };
  return labels[value] ?? "时效未知";
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "short", day: "numeric" }).format(new Date(value));
}
