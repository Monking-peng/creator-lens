"use client";

import { LoaderCircle, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { api, ApiError } from "@/lib/api";
import type { Project, VideoItem, ViewName } from "@/lib/types";
import { AskView } from "@/components/views/ask-view";
import { EvaluationView } from "@/components/views/evaluation-view";
import { LibraryView } from "@/components/views/library-view";
import { ProcessingView } from "@/components/views/processing-view";
import { ProfileView } from "@/components/views/profile-view";
import { SetupView } from "@/components/views/setup-view";
import { StudioShell } from "@/components/studio-shell";

const TRANSIENT_STATUSES = new Set([
  "draft",
  "discovering",
  "profiling",
  "awaiting_profile_confirmation",
  "processing",
]);

export function CreatorStudio() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState<Project | null>(null);
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [view, setView] = useState<ViewName>("processing");
  const [showSetup, setShowSetup] = useState(false);
  const [loading, setLoading] = useState(true);
  const [online, setOnline] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refreshProject = useCallback(async (projectId: string) => {
    const [freshProject, freshVideos] = await Promise.all([
      api.getProject(projectId),
      api.listVideos(projectId),
    ]);
    setProject(freshProject);
    setVideos(freshVideos);
    setOnline(true);
    setProjects((current) => current.map((item) => item.id === freshProject.id ? freshProject : item));
    if (freshProject.status === "awaiting_profile_confirmation") {
      setView((current) => current === "processing" ? "profile" : current);
    }
    return freshProject;
  }, []);

  useEffect(() => {
    let active = true;
    async function bootstrap() {
      try {
        const projectList = await api.listProjects();
        if (!active) return;
        setOnline(true);
        setProjects(projectList);
        const remembered = window.localStorage.getItem("creator-lens-project");
        const selected = projectList.find((item) => item.id === remembered) ?? projectList[0];
        if (selected) {
          const fresh = await refreshProject(selected.id);
          if (!active) return;
          setView(fresh.status === "ready" ? "ask" : fresh.status === "awaiting_profile_confirmation" ? "profile" : "processing");
        } else {
          setShowSetup(true);
        }
      } catch (caught) {
        if (!active) return;
        setOnline(false);
        setShowSetup(true);
        setError(errorMessage(caught));
      } finally {
        if (active) setLoading(false);
      }
    }
    void bootstrap();
    return () => { active = false; };
  }, [refreshProject]);

  useEffect(() => {
    if (!project || !TRANSIENT_STATUSES.has(project.status)) return;
    const timer = window.setInterval(() => {
      void refreshProject(project.id).catch((caught) => {
        setOnline(false);
        setError(errorMessage(caught));
      });
    }, 1400);
    return () => window.clearInterval(timer);
  }, [project, refreshProject]);

  useEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: "auto" });
  }, [project?.id, showSetup, view]);

  const selectProject = useCallback(async (projectId: string) => {
    try {
      setError(null);
      window.localStorage.setItem("creator-lens-project", projectId);
      const selected = await refreshProject(projectId);
      setShowSetup(false);
      setView(selected.status === "ready" ? "ask" : selected.status === "awaiting_profile_confirmation" ? "profile" : "processing");
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, [refreshProject]);

  const beginImport = useCallback(async (payload: {
    displayName: string;
    sourceUrl?: string;
    files?: File[];
  }) => {
    setLoading(true);
    setError(null);
    let created: Project | null = null;
    let importAccepted = false;
    try {
      created = await api.createProject(payload.displayName);
      if (payload.files?.length) await api.importFiles(created.id, payload.files);
      else if (payload.sourceUrl) await api.importUrl(created.id, payload.sourceUrl);
      importAccepted = true;
      const projectList = await api.listProjects();
      setProjects(projectList);
      window.localStorage.setItem("creator-lens-project", created.id);
      await refreshProject(created.id);
      setShowSetup(false);
      setView("processing");
      setOnline(true);
    } catch (caught) {
      if (created && !importAccepted) {
        await api.deleteProject(created.id).catch(() => undefined);
      }
      setError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  }, [refreshProject]);

  const cancelProcessing = useCallback(async () => {
    if (!project) return;
    try {
      setError(null);
      await api.cancelProject(project.id);
      await refreshProject(project.id);
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, [project, refreshProject]);

  const resumeProcessing = useCallback(async () => {
    if (!project) return;
    try {
      setError(null);
      await api.resumeProject(project.id);
      await refreshProject(project.id);
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, [project, refreshProject]);

  const deleteCurrentProject = useCallback(async () => {
    if (!project || !window.confirm(`确定删除“${project.display_name}”及其本地档案吗？此操作无法撤销。`)) return;
    try {
      setLoading(true);
      setError(null);
      await api.deleteProject(project.id);
      const remaining = await api.listProjects();
      setProjects(remaining);
      const next = remaining[0] ?? null;
      setProject(next);
      setVideos([]);
      if (next) {
        window.localStorage.setItem("creator-lens-project", next.id);
        await refreshProject(next.id);
        setView(next.status === "ready" ? "ask" : "processing");
      } else {
        window.localStorage.removeItem("creator-lens-project");
        setShowSetup(true);
      }
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  }, [project, refreshProject]);

  const loadDemo = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const created = await api.createDemo();
      const projectList = await api.listProjects();
      setProjects(projectList);
      window.localStorage.setItem("creator-lens-project", created.id);
      await refreshProject(created.id);
      setShowSetup(false);
      setView("processing");
      setOnline(true);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  }, [refreshProject]);

  const content = useMemo(() => {
    if (!project) return null;
    if (view === "profile") return <ProfileView key={project.id} project={project} onConfirmed={() => { setView("processing"); void refreshProject(project.id); }} />;
    if (view === "library") return <LibraryView key={project.id} project={project} />;
    if (view === "ask") return <AskView key={project.id} project={project} />;
    if (view === "evaluation") return <EvaluationView key={project.id} project={project} />;
    return (
      <ProcessingView
        project={project}
        videos={videos}
        onRefresh={() => void refreshProject(project.id)}
        onOpenProfile={() => setView("profile")}
        onOpenAsk={() => setView("ask")}
        onCancelProcessing={() => void cancelProcessing()}
        onResumeProcessing={() => void resumeProcessing()}
      />
    );
  }, [cancelProcessing, project, refreshProject, resumeProcessing, videos, view]);

  if (loading && !project) {
    return <div className="full-loader"><LoaderCircle className="spin" size={28} /><span>正在打开CreatorLens…</span></div>;
  }

  if (showSetup || !project) {
    return (
      <>
        <SetupView
          onSubmit={beginImport}
          onDemo={loadDemo}
          busy={loading}
          onCancel={project ? () => setShowSetup(false) : undefined}
        />
        {error && <ErrorToast message={error} onClose={() => setError(null)} />}
      </>
    );
  }

  return (
    <>
      <StudioShell
        project={project}
        projects={projects}
        view={view}
        online={online}
        onViewChange={setView}
        onProjectChange={(projectId) => void selectProject(projectId)}
        onNewProject={() => setShowSetup(true)}
        onDeleteProject={() => void deleteCurrentProject()}
      >
        {content}
      </StudioShell>
      {error && <ErrorToast message={error} onClose={() => setError(null)} />}
    </>
  );
}

function ErrorToast({ message, onClose }: { message: string; onClose: () => void }) {
  return (
    <div className="error-toast" role="alert">
      <TriangleAlert size={18} aria-hidden="true" />
      <span>{message}</span>
      <button type="button" onClick={onClose}>关闭</button>
    </div>
  );
}

function errorMessage(error: unknown) {
  return error instanceof ApiError || error instanceof Error ? error.message : "发生未知错误，请重试。";
}
