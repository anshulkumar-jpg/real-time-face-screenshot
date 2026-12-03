import Chip from "@mui/material/Chip";
import type { CameraState, LiveTrack, VideoJob } from "../types";

type Color = "default" | "success" | "warning" | "error" | "info";

const CAMERA: Record<CameraState, { color: Color; label: string }> = {
  running: { color: "success", label: "Running" },
  starting: { color: "info", label: "Starting" },
  reconnecting: { color: "warning", label: "Reconnecting" },
  error: { color: "error", label: "Error" },
  stopping: { color: "default", label: "Stopping" },
  stopped: { color: "default", label: "Stopped" },
};

export function StatusBadge({ state }: { state: CameraState }) {
  const s = CAMERA[state] ?? CAMERA.stopped;
  return <Chip size="small" color={s.color} label={s.label} variant={state === "stopped" ? "outlined" : "filled"} />;
}

const JOB: Record<VideoJob["status"], Color> = {
  queued: "default",
  running: "info",
  completed: "success",
  failed: "error",
  stopped: "warning",
};

export function JobBadge({ status }: { status: VideoJob["status"] }) {
  return <Chip size="small" color={JOB[status]} label={status} />;
}

const FACING: Record<LiveTrack["state"], { color: Color; label: string }> = {
  facing: { color: "success", label: "Facing camera" },
  not_facing: { color: "warning", label: "Looking away" },
  uncertain: { color: "default", label: "Uncertain" },
};

export function FacingBadge({ state }: { state: LiveTrack["state"] }) {
  const s = FACING[state];
  return <Chip size="small" color={s.color} label={s.label} />;
}
