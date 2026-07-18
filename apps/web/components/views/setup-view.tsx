"use client";

import {
  ArrowLeft,
  ArrowRight,
  BookOpenText,
  Check,
  FileArchive,
  Link2,
  LoaderCircle,
  MessageSquareText,
  Play,
  ScanSearch,
  Sparkles,
  Video,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";

type SetupViewProps = {
  onSubmit: (payload: { displayName: string; sourceUrl?: string; files?: File[] }) => Promise<void>;
  onDemo: () => Promise<void>;
  busy: boolean;
  onCancel?: () => void;
};

const steps = [
  { icon: ScanSearch, label: "读取往期视频", detail: "自动整理标题、日期和来源" },
  { icon: Sparkles, label: "理解博主", detail: "抽样生成可确认的博主画像" },
  { icon: BookOpenText, label: "建立观点档案", detail: "字幕、观点与时间点相互关联" },
  { icon: MessageSquareText, label: "可追溯问答", detail: "每个结论都能回到原视频" },
];

export function SetupView({ onSubmit, onDemo, busy, onCancel }: SetupViewProps) {
  const [mode, setMode] = useState<"url" | "files">("url");
  const [displayName, setDisplayName] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [authorized, setAuthorized] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const canContinue = useMemo(
    () => Boolean(displayName.trim() && authorized && (mode === "url" ? sourceUrl.trim().length > 8 : files.length)),
    [authorized, displayName, files.length, mode, sourceUrl],
  );

  return (
    <main className="shell setup-shell">
      <aside className="rail" aria-label="产品导航">
        <div className="brand-mark" aria-label="CreatorLens">CL</div>
        <nav className="rail-nav">
          <button className="rail-item is-active" aria-current="page" type="button">
            <Video size={20} aria-hidden="true" /><span>新建</span>
          </button>
          <button className="rail-item" disabled type="button">
            <BookOpenText size={20} aria-hidden="true" /><span>资料库</span>
          </button>
          <button className="rail-item" disabled type="button">
            <MessageSquareText size={20} aria-hidden="true" /><span>问答</span>
          </button>
        </nav>
      </aside>

      <section className="workspace">
        <header className="topbar">
          <div>
            <p className="eyebrow">博主知识档案</p>
            <p className="product-name">CreatorLens</p>
          </div>
          {onCancel ? (
            <button type="button" className="quiet-action" onClick={onCancel}>
              <ArrowLeft size={16} aria-hidden="true" /> 返回当前档案
            </button>
          ) : <div className="local-badge"><span /> 内容仅用于建立档案</div>}
        </header>

        <div className="content-grid">
          <section className="intro-panel" aria-labelledby="page-title">
            <p className="section-index">01 / 建立博主档案</p>
            <h1 id="page-title">把散落的视频，<br />变成可以查证的观点。</h1>
            <p className="lead">交给我们博主的主页或全部素材。系统会先读一小部分，理解这个博主在谈什么、如何表达，再处理完整档案。</p>
            <ol className="step-list" aria-label="处理流程">
              {steps.map(({ icon: Icon, label, detail }, index) => (
                <li key={label}>
                  <span className="step-number">{String(index + 1).padStart(2, "0")}</span>
                  <span className="step-icon"><Icon size={20} aria-hidden="true" /></span>
                  <span className="step-copy"><strong>{label}</strong><small>{detail}</small></span>
                </li>
              ))}
            </ol>
            <div className="promise-note">
              <span className="promise-icon"><Check size={16} aria-hidden="true" /></span>
              <p><strong>不会把博主写死成某个领域。</strong>主题、受众和表达方式都从实际内容中识别。</p>
            </div>
          </section>

          <section className="setup-card" aria-labelledby="setup-title">
            <div className="card-kicker">从这里开始</div>
            <h2 id="setup-title">交给我们内容</h2>
            <p className="card-description">推荐直接连接主页；文件上传可以补充缺失字幕或音频。</p>

            <div className="field-group creator-name-field">
              <label htmlFor="creator-name">博主名称</label>
              <input
                id="creator-name"
                className="text-field"
                value={displayName}
                onChange={(event) => setDisplayName(event.target.value)}
                placeholder="例如：某某的认知笔记"
              />
            </div>

            <div className="mode-switch" role="tablist" aria-label="导入方式">
              <button type="button" role="tab" aria-selected={mode === "url"} className={mode === "url" ? "is-selected" : ""} onClick={() => setMode("url")}>
                <Link2 size={18} aria-hidden="true" />连接平台主页<span>推荐</span>
              </button>
              <button type="button" role="tab" aria-selected={mode === "files"} className={mode === "files" ? "is-selected" : ""} onClick={() => setMode("files")}>
                <FileArchive size={18} aria-hidden="true" />上传全部素材
              </button>
            </div>

            {mode === "url" ? (
              <div className="field-group">
                <label htmlFor="source-url">B站主页、合集或视频链接</label>
                <div className="url-field">
                  <Link2 size={18} aria-hidden="true" />
                  <input id="source-url" type="url" value={sourceUrl} onChange={(event) => setSourceUrl(event.target.value)} placeholder="https://space.bilibili.com/..." autoComplete="url" />
                </div>
                <p className="field-hint">URL导入优先支持B站；其他平台可直接上传文件。</p>
              </div>
            ) : (
              <>
                <input
                  ref={fileInput}
                  className="sr-only"
                  type="file"
                  multiple
                  accept="video/*,audio/*,.srt,.vtt,.ass,.ssa,.lrc,.txt,.md"
                  onChange={(event) => setFiles(Array.from(event.target.files ?? []))}
                />
                <button type="button" className="dropzone" onClick={() => fileInput.current?.click()}>
                  <span><FileArchive size={24} aria-hidden="true" /></span>
                  <strong>{files.length ? `已选择 ${files.length} 个文件` : "选择字幕、音频或多个文件"}</strong>
                  <small>{files.length ? files.map((file) => file.name).slice(0, 2).join("、") : "支持视频、音频和常见字幕格式"}</small>
                </button>
              </>
            )}

            <label className="authorization-check">
              <input type="checkbox" checked={authorized} onChange={(event) => setAuthorized(event.target.checked)} />
              <span className="check-ui"><Check size={14} aria-hidden="true" /></span>
              <span>我确认已获得该博主内容的处理授权</span>
            </label>

            <button
              className="primary-action"
              type="button"
              disabled={!canContinue || busy}
              onClick={() => void onSubmit({ displayName: displayName.trim(), sourceUrl: mode === "url" ? sourceUrl : undefined, files: mode === "files" ? files : undefined })}
            >
              {busy ? <LoaderCircle className="spin" size={19} /> : <ArrowRight size={19} aria-hidden="true" />}
              创建档案并开始读取
            </button>

            <div className="demo-entry">
              <span>还没有准备好素材？</span>
              <button type="button" onClick={() => void onDemo()} disabled={busy}>
                <Play size={14} aria-hidden="true" />载入完整示例
              </button>
            </div>
          </section>
        </div>
      </section>
    </main>
  );
}
