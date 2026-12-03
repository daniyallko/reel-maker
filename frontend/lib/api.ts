import type { ProjectInput, ProjectSnapshot, ReelDesign, ReelEditorData, ReelExport, ReelNote, ReelStill, SceneDraft, StudioProjectSnapshot } from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    let message = `Request failed with ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) message = body.detail;
    } catch {
      // The status message remains useful when the response is not JSON.
    }
    throw new ApiError(message, response.status);
  }
  return (await response.json()) as T;
}

function reelRequest<T>(id: string, path: string, method?: string, data?: unknown, signal?: AbortSignal) {
  return request<T>(`/api/studio/projects/${encodeURIComponent(id)}/${path}`, {
    cache: "no-store",
    method,
    signal,
    ...(data === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }),
  });
}

export const getReelEditor = (id: string) => reelRequest<ReelEditorData>(id, "edit");
export const resumeReel = (id: string, asDraft = false) =>
  reelRequest<StudioProjectSnapshot>(id, asDraft ? "resume?as_draft=true" : "resume", "POST");
export const cancelReel = (id: string) => reelRequest<StudioProjectSnapshot>(id, "cancel", "POST");
export const saveReelDesign = (id: string, design: ReelDesign, revision: number, action = "edit") =>
  reelRequest<ReelEditorData>(id, `edit?revision=${revision}&action=${action}`, "PUT", design);
export const getReelStills = (id: string, frames: string, font: ReelDesign["font"], signal?: AbortSignal) =>
  reelRequest<ReelStill[]>(id, `stills?frames=${frames}&font=${font}`, undefined, undefined, signal);
export const getReelWaveform = (id: string) => reelRequest<number[]>(id, "waveform");
export const saveReelNote = (id: string, frame: number, text: string) =>
  reelRequest<ReelNote>(id, "notes", "POST", { frame, text });
export const setReelNoteStatus = (id: string, noteId: string, status: "open" | "resolved") =>
  reelRequest<ReelNote>(id, `notes/${encodeURIComponent(noteId)}`, "PATCH", { status });
export const getSceneDraft = (id: string) => reelRequest<SceneDraft | null>(id, "scene-draft");
export const draftScene = (id: string, noteId: string, revision: number) =>
  reelRequest<SceneDraft>(id, `scene-draft?note_id=${encodeURIComponent(noteId)}&revision=${revision}`, "POST");
export const applySceneDraft = (id: string, draftId: string, revision: number) =>
  reelRequest<ReelEditorData>(id, `scene-draft/${encodeURIComponent(draftId)}/apply?revision=${revision}`, "POST");
export const restoreSceneMotion = (id: string, revision: number) =>
  reelRequest<ReelEditorData>(id, `scene-draft/restore?revision=${revision}`, "POST");
export const startReelExport = (id: string, design: ReelDesign, revision: number) =>
  reelRequest<ReelExport>(id, `exports?revision=${revision}`, "POST", design);
export const getReelExport = (id: string, revision: string) => reelRequest<ReelExport>(id, `exports/${revision}`);
export const getStudioCapabilities = () =>
  request<{ provider: string; public_search: boolean; attachments: boolean }>("/api/studio/capabilities", { cache: "no-store" });
export const getRecentStudioProjects = (offset: number) =>
  request<(Pick<StudioProjectSnapshot, "id" | "status"> & { title: string })[]>(
    `/api/studio/projects?offset=${offset}`, { cache: "no-store" });

export function createSampleProject(): Promise<ProjectSnapshot> {
  return request<ProjectSnapshot>("/api/projects/sample", { method: "POST" });
}

export function createProject(input: ProjectInput): Promise<ProjectSnapshot> {
  const form = new FormData();
  input.files.forEach((file) => form.append("files", file, file.name));
  form.append("cast", input.cast.join(","));
  form.append("genre", input.genre);
  form.append("notes", input.notes);
  if (input.voiceNote) {
    const extension = input.voiceNote.type.includes("mp4") ? "mp4" : input.voiceNote.type.includes("ogg") ? "ogg" : input.voiceNote.type.includes("mpeg") ? "mp3" : input.voiceNote.type.includes("wav") ? "wav" : "webm";
    form.append("voice_note", input.voiceNote, `directors-note.${extension}`);
  }
  return request<ProjectSnapshot>("/api/projects", { method: "POST", body: form });
}

export function getProject(id: string): Promise<StudioProjectSnapshot> {
  return request<StudioProjectSnapshot>(`/api/studio/projects/${id}`, { cache: "no-store" });
}

export function getTrailerProject(id: string): Promise<ProjectSnapshot> {
  return request<ProjectSnapshot>(`/api/projects/${encodeURIComponent(id)}`, { cache: "no-store" });
}

export function createStudioProject(input: { url: string; style: string; voice: string }): Promise<StudioProjectSnapshot> {
  return request<StudioProjectSnapshot>("/api/studio/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function createStudioSample(): Promise<StudioProjectSnapshot> {
  return request<StudioProjectSnapshot>("/api/studio/projects/sample", { method: "POST" });
}

export function createStudioInput(input: { source: string; style: string; voice: string; qualityMode?: "strict" | "draft"; files?: File[]; searchPublic?: boolean }): Promise<StudioProjectSnapshot> {
  const form = new FormData();
  form.append("source", input.source);
  form.append("style", input.style);
  form.append("voice", input.voice);
  form.append("quality_mode", input.qualityMode ?? "strict");
  form.append("search_public", String(input.searchPublic ?? true));
  input.files?.forEach((file) => form.append("files", file, file.name));
  return request<StudioProjectSnapshot>("/api/studio/projects/inputs", { method: "POST", body: form });
}
