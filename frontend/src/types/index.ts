export type SourceType = "rtsp" | "webcam";
export type CameraState = "stopped" | "starting" | "running" | "reconnecting" | "error" | "stopping";

/** Per-camera overrides; null/undefined = inherit the global default. */
export interface CameraSettings {
  face_confidence_threshold?: number | null;
  max_yaw_angle?: number | null;
  max_pitch_angle?: number | null;
  yaw_offset?: number | null;
  pitch_offset?: number | null;
  min_look_duration_seconds?: number | null;
  snapshot_cooldown_seconds?: number | null;
  processing_fps?: number | null;
  min_face_size_px?: number | null;
  min_pose_reliability?: number | null;
  eye_gaze_enabled?: boolean | null;
}

export interface EffectiveSettings {
  face_confidence_threshold: number;
  max_yaw_angle: number;
  max_pitch_angle: number;
  yaw_offset: number;
  pitch_offset: number;
  min_look_duration_seconds: number;
  snapshot_cooldown_seconds: number;
  processing_fps: number;
  min_face_size_px: number;
  min_pose_reliability: number;
  eye_gaze_enabled: boolean;
}

export interface CameraStatus {
  state: CameraState;
  last_error: string | null;
  live_available: boolean;
  uptime_seconds?: number;
  capture_fps?: number;
  processing_fps?: number;
  avg_inference_ms?: number;
  frames_read?: number;
  frames_processed?: number;
  frames_dropped?: number;
  corrupted_frames?: number;
  reconnect_count?: number;
  snapshots_queued?: number;
  snapshots_dropped?: number;
  faces_in_frame?: number;
  active_tracks?: number;
  seconds_since_last_frame?: number | null;
  resolution?: [number, number] | null;
}

export interface Camera {
  id: string;
  name: string;
  source_type: SourceType;
  source_display: string;
  snapshot_enabled: boolean;
  desired_running: boolean;
  settings: CameraSettings;
  effective_settings: EffectiveSettings;
  status: CameraStatus;
  created_at: string;
  updated_at: string;
}

export interface CameraInput {
  id?: string;
  name: string;
  source_type: SourceType;
  source: string;
  snapshot_enabled: boolean;
  autostart: boolean;
  settings: CameraSettings;
}

export interface ConnectionTest {
  ok: boolean;
  width?: number | null;
  height?: number | null;
  fps?: number | null;
  message: string;
}

export interface Snapshot {
  id: string;
  camera_id: string;
  tracking_id: number;
  event_type: string;
  event_time: string; // UTC ISO
  event_time_local: string; // ISO with the configured timezone offset
  timezone: string;
  face_confidence: number;
  yaw: number;
  pitch: number;
  roll: number;
  look_duration_seconds: number;
  bbox: Record<string, number>;
  camera_config: Record<string, number | boolean>;
  details: Record<string, unknown>;
  face_url: string;
  image_url: string;
  annotated_url: string | null;
}

export interface SnapshotList {
  items: Snapshot[];
  total: number;
  page: number;
  page_size: number;
}

export interface SnapshotFilters {
  camera_id?: string;
  start?: string;
  end?: string;
  tracking_id?: number;
  page: number;
  page_size: number;
}

export interface VideoJob {
  id: string;
  camera_id: string;
  filename: string;
  settings_camera_id: string | null;
  status: "queued" | "running" | "completed" | "failed" | "stopped";
  total_frames: number;
  processed_frames: number;
  progress: number;
  snapshots_count: number;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface Stats {
  total_cameras: number;
  active_cameras: number;
  total_snapshots: number;
  recent_snapshots: Snapshot[];
  camera_states: Record<string, CameraState>;
}

export interface GlobalDefaults {
  face_confidence_threshold: number;
  max_yaw_angle: number;
  max_pitch_angle: number;
  min_look_duration_seconds: number;
  snapshot_cooldown_seconds: number;
  processing_fps: number;
  image_retention_days: number;
  min_face_size_px: number;
  face_padding: number;
  jpeg_quality: number;
  save_annotated: boolean;
  eye_gaze_enabled: boolean;
}

export interface ServerConfig {
  defaults: GlobalDefaults;
  max_cameras: number;
  gpu_device: string;
  detector_device: string;
  face_detector_backend: string;
  display_timezone: string;
  inference_concurrency: number;
}

export interface LiveTrack {
  tracking_id: number;
  bbox: number[];
  face_confidence: number;
  yaw: number;
  pitch: number;
  roll: number;
  pose_valid: boolean;
  state: "facing" | "not_facing" | "uncertain";
  reasons: string[];
  look_duration: number;
  cooldown_active: boolean;
}

export interface AuthUser {
  username: string;
  role: "admin" | "viewer";
}
