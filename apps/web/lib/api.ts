import type {
  AskResponse,
  EvaluationReport,
  ImportRun,
  LibraryResponse,
  ProfilePayload,
  ProfileResponse,
  Project,
  RuntimePolicy,
  TranscriptResponse,
  VideoItem,
} from "@/lib/types";

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8020";

export class ApiError extends Error {
  constructor(message: string, public status?: number) {
    super(message);
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: options?.body instanceof FormData
        ? options.headers
        : { "Content-Type": "application/json", ...options?.headers },
    });
  } catch {
    throw new ApiError("无法连接本地服务。请使用项目的一键启动入口重新打开。")
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const message = payload?.detail ?? `请求失败（${response.status}）`;
    throw new ApiError(
      typeof message === "string" ? message : "提交内容格式不正确，请检查后重试。",
      response.status,
    );
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string }>("/health"),
  runtimePolicy: () => request<RuntimePolicy>("/runtime-policy"),
  listProjects: () => request<Project[]>("/projects"),
  getProject: (projectId: string) => request<Project>(`/projects/${projectId}`),
  cancelProject: (projectId: string) => request<Project>(`/projects/${projectId}/cancel`, { method: "POST" }),
  resumeProject: (projectId: string) => request<Project>(`/projects/${projectId}/resume`, { method: "POST" }),
  deleteProject: (projectId: string) => request<void>(`/projects/${projectId}`, { method: "DELETE" }),
  createProject: (displayName: string) => request<Project>("/projects", {
    method: "POST",
    body: JSON.stringify({ display_name: displayName }),
  }),
  createDemo: () => request<Project>("/demo", { method: "POST" }),
  importUrl: (projectId: string, sourceUrl: string) => request<ImportRun>(
    `/projects/${projectId}/imports/url`,
    {
      method: "POST",
      body: JSON.stringify({ source_url: sourceUrl, authorization_confirmed: true }),
    },
  ),
  importFiles: (projectId: string, files: File[]) => {
    const body = new FormData();
    body.append("authorization_confirmed", "true");
    files.forEach((file) => body.append("files", file));
    return request<ImportRun>(`/projects/${projectId}/imports/files`, { method: "POST", body });
  },
  listVideos: (projectId: string) => request<VideoItem[]>(`/projects/${projectId}/videos`),
  getTranscript: (videoId: string) => request<TranscriptResponse>(`/videos/${videoId}/transcript`),
  retryVideo: (videoId: string) => request<VideoItem>(`/videos/${videoId}/retry`, { method: "POST" }),
  getProfile: (projectId: string) => request<ProfileResponse>(`/projects/${projectId}/profile`),
  confirmProfile: (projectId: string, profile: ProfilePayload) => request<ProfileResponse>(
    `/projects/${projectId}/profile`,
    { method: "PUT", body: JSON.stringify(profile) },
  ),
  getLibrary: (projectId: string) => request<LibraryResponse>(`/projects/${projectId}/library`),
  ask: (projectId: string, question: string) => request<AskResponse>(`/projects/${projectId}/ask`, {
    method: "POST",
    body: JSON.stringify({ question }),
  }),
  evaluation: (projectId: string) => request<EvaluationReport>(`/projects/${projectId}/evaluation`),
};
