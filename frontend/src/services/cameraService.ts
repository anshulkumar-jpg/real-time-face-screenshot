import { request, withBase } from "./api";
import type { Camera, CameraSettings, ConnectionTest, LiveTrack, SourceType } from "../types";

export const cameraService = {
  list: () => request<Camera[]>("/api/v1/cameras"),
  /** Register a camera from nothing but its stream address (RTSP / RTMP / HLS / HTTP / webcam index). */
  addStream: (url: string, name?: string, start = true) =>
    request<Camera>("/api/v1/streams", { method: "POST", json: { url, ...(name ? { name } : {}), start } }),
  update: (
    id: string,
    body: { name?: string; source_type?: SourceType; source?: string; snapshot_enabled?: boolean; settings?: CameraSettings },
  ) => request<Camera>(`/api/v1/cameras/${encodeURIComponent(id)}`, { method: "PATCH", json: body }),
  remove: (id: string) => request<void>(`/api/v1/cameras/${encodeURIComponent(id)}`, { method: "DELETE" }),
  start: (id: string) => request<Camera>(`/api/v1/cameras/${encodeURIComponent(id)}/start`, { method: "POST" }),
  stop: (id: string) => request<Camera>(`/api/v1/cameras/${encodeURIComponent(id)}/stop`, { method: "POST" }),
  testSource: (source_type: SourceType, source: string) =>
    request<ConnectionTest>("/api/v1/cameras/test", { method: "POST", json: { source_type, source } }),
  testSaved: (id: string) =>
    request<ConnectionTest>(`/api/v1/cameras/${encodeURIComponent(id)}/test`, { method: "POST" }),
  tracks: (id: string) =>
    request<{ camera_id: string; tracks: LiveTrack[] }>(`/api/v1/cameras/${encodeURIComponent(id)}/tracks`),
  calibrate: (id: string) =>
    request<{ yaw_offset: number; pitch_offset: number; message: string }>(
      `/api/v1/cameras/${encodeURIComponent(id)}/calibrate`,
      { method: "POST" },
    ),
  /** Short-lived URL for the MJPEG stream (the RTSP address is never sent to the browser). */
  streamUrl: async (id: string) => {
    const t = await request<{ url: string; expires_in: number }>(
      `/api/v1/cameras/${encodeURIComponent(id)}/stream-token`,
      { method: "POST" },
    );
    return withBase(t.url);
  },
};
