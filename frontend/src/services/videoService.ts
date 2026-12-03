import { request } from "./api";
import type { ServerConfig, VideoJob, GlobalDefaults } from "../types";

export const videoService = {
  upload: (file: File, cameraId?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (cameraId) form.append("camera_id", cameraId);
    return request<VideoJob>("/api/v1/video/upload", { method: "POST", body: form });
  },
  jobs: () => request<VideoJob[]>("/api/v1/video/jobs"),
  job: (id: string) => request<VideoJob>(`/api/v1/video/jobs/${id}`),
  stop: (id: string) => request<VideoJob>(`/api/v1/video/jobs/${id}/stop`, { method: "POST" }),
};

export const configService = {
  get: () => request<ServerConfig>("/api/v1/config"),
  patch: (changes: Partial<GlobalDefaults>) => request<ServerConfig>("/api/v1/config", { method: "PATCH", json: changes }),
};
