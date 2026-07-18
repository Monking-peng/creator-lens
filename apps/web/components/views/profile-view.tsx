"use client";

import {
  Check,
  ExternalLink,
  FileVideo2,
  Layers3,
  LoaderCircle,
  MessageSquareText,
  Pencil,
  Save,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
  Timer,
  Users,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { ProfilePayload, ProfileResponse, Project } from "@/lib/types";
import { formatTimestamp, withVideoTimestamp } from "@/lib/video-url";

type ProfileViewProps = {
  project: Project;
  onConfirmed: () => void;
};

export function ProfileView({ project, onConfirmed }: ProfileViewProps) {
  const [response, setResponse] = useState<ProfileResponse | null>(null);
  const [profile, setProfile] = useState<ProfilePayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    api.getProfile(project.id)
      .then((data) => {
        if (!active) return;
        setResponse(data);
        setProfile(data.profile);
        setEditing(data.status !== "confirmed");
      })
      .catch((caught) => active && setError(caught instanceof Error ? caught.message : "画像读取失败"))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [project.id]);

  async function confirm() {
    if (!profile) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await api.confirmProfile(project.id, profile);
      setResponse(saved);
      setProfile(saved.profile);
      setEditing(false);
      onConfirmed();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <ViewLoader label="正在整理博主画像…" />;
  if (!profile) {
    return (
      <div className="empty-state-page">
        <Sparkles size={34} />
        <h1>画像还没有生成</h1>
        <p>系统需要先处理几个代表性视频。回到处理台查看当前进度。</p>
      </div>
    );
  }

  const confirmed = response?.status === "confirmed";
  const visibleEvidence = profileFieldEvidence(response?.evidence ?? []);

  function cancelEditing() {
    if (response?.profile) setProfile(response.profile);
    setEditing(false);
    setError(null);
  }

  return (
    <div className="view-stack profile-view">
      <section className="view-heading compact-heading">
        <div>
          <p className="section-index">02 / 博主画像</p>
          <h1>先看看，我们是否<br />理解对了。</h1>
          <p className="view-lead">这是从代表性视频中概括出的内容方向、受众和表达特点。不准确时可以直接修改。</p>
        </div>
        <div className="profile-heading-actions">
          <span className={`profile-status-pill ${confirmed ? "is-confirmed" : ""}`}>
            <Sparkles size={17} /><strong>{confirmed ? "画像已确认" : `${response?.generated_by ?? "自动草稿"} · 待确认`}</strong>
          </span>
          {confirmed && !editing && (
            <button type="button" className="quiet-action" onClick={() => setEditing(true)}>
              <Pencil size={15} />编辑画像
            </button>
          )}
        </div>
      </section>

      {error && <div className="inline-error" role="alert"><TriangleAlert size={17} />{error}</div>}

      <section className="profile-editor-grid">
        {editing ? (
          <div className="profile-form">
            <ProfileTextArea label="一句话简介" value={profile.one_liner} onChange={(value) => setProfile({ ...profile, one_liner: value })} />
            <ProfileTextArea label="主要受众" value={profile.audience} onChange={(value) => setProfile({ ...profile, audience: value })} />
            <ProfileList label="内容方向" value={profile.domains} onChange={(value) => setProfile({ ...profile, domains: value })} />
            <ProfileList label="经常讨论" value={profile.recurring_topics} onChange={(value) => setProfile({ ...profile, recurring_topics: value })} />
            <ProfileList label="表达风格" value={profile.communication_style} onChange={(value) => setProfile({ ...profile, communication_style: value })} />
          </div>
        ) : (
          <div className="profile-summary" aria-label="博主画像概览">
            <section className="profile-summary-intro">
              <span>一句话简介</span>
              <p>{profile.one_liner}</p>
            </section>
            <section className="profile-summary-block">
              <div><Users size={18} /><strong>主要受众</strong></div>
              <p>{profile.audience}</p>
            </section>
            <ProfileTagSection icon={Layers3} label="内容方向" items={profile.domains} />
            <ProfileTagSection icon={MessageSquareText} label="经常讨论" items={profile.recurring_topics} wide />
            <ProfileTagSection icon={Sparkles} label="表达风格" items={profile.communication_style} wide />
          </div>
        )}

        <aside className="profile-evidence-panel">
          <p className="mini-kicker">参考内容</p>
          <h2>画像来自这些视频</h2>
          <p>从代表性原文中选取依据，帮助你判断这份概括是否准确。</p>
          <div className="profile-evidence-list">
            {visibleEvidence.length ? visibleEvidence.map((item, index) => (
              <article key={`${item.field ?? "sample"}-${item.video_id}-${item.segment_id ?? index}`}>
                <span>{String(index + 1).padStart(2, "0")}</span>
                <FileVideo2 size={18} />
                <div>
                  {item.field && <small className="profile-evidence-field">{profileFieldLabel(item.field)}</small>}
                  {item.excerpt && <p className="profile-evidence-excerpt">“{item.excerpt}”</p>}
                  <strong>{item.title}</strong>
                  {item.source_url && <a href={withVideoTimestamp(item.source_url, item.start_seconds ?? null)} target="_blank" rel="noreferrer">
                    {item.start_seconds !== null && item.start_seconds !== undefined && <><Timer size={12} />{formatTimestamp(item.start_seconds)}</>}
                    查看原视频<ExternalLink size={12} />
                  </a>}
                </div>
              </article>
            )) : <div className="evidence-placeholder">示例画像由内置演示材料生成。</div>}
          </div>
          <div className="trust-note"><ShieldCheck size={18} /><span>画像只做内容概括，不修改原字幕和观点。</span></div>
        </aside>
      </section>

      {editing && (
        <div className="sticky-confirm-bar">
          <div><Check size={18} /><span>{confirmed ? "保存后会重新整理主题，不会重新识别视频。" : "确认无误后，再继续整理全部视频。"}</span></div>
          <div className="profile-save-actions">
            {confirmed && <button type="button" className="quiet-action" onClick={cancelEditing} disabled={saving}><X size={15} />取消</button>}
            <button type="button" className="primary-compact" onClick={() => void confirm()} disabled={saving}>
              {saving ? <LoaderCircle className="spin" size={17} /> : <Save size={17} />}
              {confirmed ? "保存修改" : "确认画像并继续"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function ProfileTextArea({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <label className="profile-field"><span>{label}</span><textarea value={value} onChange={(event) => onChange(event.target.value)} rows={3} /></label>
  );
}

function ProfileList({ label, hint, value, onChange }: { label: string; hint?: string; value: string[]; onChange: (value: string[]) => void }) {
  return (
    <label className="profile-field">
      <span>{label}{hint && <small>{hint}</small>}</span>
      <textarea value={value.join("，")} onChange={(event) => onChange(event.target.value.split(/[，,\n]/).map((item) => item.trim()).filter(Boolean))} rows={2} />
    </label>
  );
}

function ProfileTagSection({
  icon: Icon,
  label,
  items,
  wide = false,
}: {
  icon: typeof Sparkles;
  label: string;
  items: string[];
  wide?: boolean;
}) {
  return (
    <section className={`profile-summary-block ${wide ? "is-wide" : ""}`}>
      <div><Icon size={18} /><strong>{label}</strong></div>
      <div className="profile-summary-tags">{items.map((item) => <span key={item}>{item}</span>)}</div>
    </section>
  );
}

function ViewLoader({ label }: { label: string }) {
  return <div className="view-loader"><LoaderCircle className="spin" size={26} /><span>{label}</span></div>;
}

function profileFieldEvidence(items: ProfileResponse["evidence"]) {
  const seen = new Set<string>();
  return items.filter((item) => {
    const key = item.field ?? item.video_id;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }).slice(0, 5);
}

function profileFieldLabel(field: NonNullable<ProfileResponse["evidence"][number]["field"]>) {
  const labels = {
    one_liner: "一句话简介",
    audience: "主要受众",
    domains: "内容方向",
    recurring_topics: "经常讨论",
    communication_style: "表达风格",
  };
  return labels[field];
}
