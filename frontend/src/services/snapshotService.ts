import { request } from "./api";
import type { Snapshot, SnapshotFilters, SnapshotList, Stats } from "../types";

export const snapshotService = {
  list: (f: SnapshotFilters) => {
    const q = new URLSearchParams({ page: String(f.page), page_size: String(f.page_size) });
    if (f.camera_id) q.set("camera_id", f.camera_id);
    if (f.start) q.set("start", f.start);
    if (f.end) q.set("end", f.end);
    if (f.tracking_id !== undefined) q.set("tracking_id", String(f.tracking_id));
    return request<SnapshotList>(`/api/v1/snapshots?${q.toString()}`);
  },
  get: (id: string) => request<Snapshot>(`/api/v1/snapshots/${id}`),
  remove: (id: string) => request<void>(`/api/v1/snapshots/${id}`, { method: "DELETE" }),
  stats: () => request<Stats>("/api/v1/stats"),
};
