import { useEffect, useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import FormControlLabel from "@mui/material/FormControlLabel";
import Paper from "@mui/material/Paper";
import Skeleton from "@mui/material/Skeleton";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useAuth } from "../hooks/useAuth";
import { configService } from "../services/videoService";
import type { GlobalDefaults, ServerConfig } from "../types";

type NumKey = Exclude<keyof GlobalDefaults, "save_annotated" | "eye_gaze_enabled">;
const FIELDS: { key: NumKey; label: string; help: string; step: number }[] = [
  { key: "face_confidence_threshold", label: "Face confidence threshold", help: "0–1", step: 0.05 },
  { key: "max_yaw_angle", label: "Max yaw angle (°)", help: "Default left/right tolerance", step: 1 },
  { key: "max_pitch_angle", label: "Max pitch angle (°)", help: "Default up/down tolerance", step: 1 },
  { key: "min_look_duration_seconds", label: "Min look duration (s)", help: "Continuous time before a snapshot", step: 0.05 },
  { key: "snapshot_cooldown_seconds", label: "Snapshot cooldown (s)", help: "Minimum gap between snapshots of one person", step: 1 },
  { key: "processing_fps", label: "Processing FPS", help: "Frames analysed per second per camera", step: 1 },
  { key: "min_face_size_px", label: "Min face size (px)", help: "Smaller faces are ignored", step: 1 },
  { key: "face_padding", label: "Face crop padding", help: "Fraction of face size added on each side", step: 0.05 },
  { key: "jpeg_quality", label: "JPEG quality", help: "30–100", step: 1 },
  { key: "image_retention_days", label: "Image retention (days)", help: "Older snapshots are deleted automatically", step: 1 },
];

export default function Settings() {
  const { isAdmin } = useAuth();
  const [cfg, setCfg] = useState<ServerConfig | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [annotated, setAnnotated] = useState(true);
  const [gaze, setGaze] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const apply = (c: ServerConfig) => {
    setCfg(c);
    setForm(Object.fromEntries(FIELDS.map((f) => [f.key, String(c.defaults[f.key])])));
    setAnnotated(c.defaults.save_annotated);
    setGaze(c.defaults.eye_gaze_enabled);
  };

  useEffect(() => {
    configService.get().then(apply).catch((e) => setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) }));
  }, []);

  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const changes: Record<string, number | boolean> = {};
      for (const f of FIELDS) changes[f.key] = Number(form[f.key]);
      changes.save_annotated = annotated;
      changes.eye_gaze_enabled = gaze;
      apply(await configService.patch(changes as Partial<GlobalDefaults>));
      setMsg({ ok: true, text: "Saved. Running cameras use the new defaults immediately." });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Stack spacing={3}>
      <Typography variant="h5">Settings</Typography>
      <Alert severity="info">
        These are global defaults. Each camera can override thresholds on the Cameras page — the angle limits in
        particular depend on how the camera is mounted, so validate them against real footage.
      </Alert>
      {!cfg ? (
        <Skeleton variant="rounded" height={300} />
      ) : (
        <Paper variant="outlined" sx={{ p: 3 }}>
          <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr", lg: "1fr 1fr 1fr" }, gap: 2 }}>
            {FIELDS.map((f) => (
              <TextField
                key={f.key}
                size="small"
                type="number"
                label={f.label}
                helperText={f.help}
                value={form[f.key] ?? ""}
                disabled={!isAdmin}
                onChange={(e) => setForm((p) => ({ ...p, [f.key]: e.target.value }))}
                slotProps={{ htmlInput: { step: f.step } }}
              />
            ))}
          </Box>
          <Stack direction="row" spacing={3} mt={2} flexWrap="wrap">
            <FormControlLabel control={<Switch checked={annotated} disabled={!isAdmin} onChange={(e) => setAnnotated(e.target.checked)} />} label="Save annotated frame" />
            <FormControlLabel control={<Switch checked={gaze} disabled={!isAdmin} onChange={(e) => setGaze(e.target.checked)} />} label="Require eye gaze (experimental)" />
          </Stack>
          {msg && (
            <Alert severity={msg.ok ? "success" : "error"} sx={{ mt: 2 }}>
              {msg.text}
            </Alert>
          )}
          {isAdmin ? (
            <Button variant="contained" sx={{ mt: 2 }} onClick={save} disabled={busy}>
              Save settings
            </Button>
          ) : (
            <Typography variant="caption" color="text.secondary" display="block" mt={2}>
              Read-only: administrator role required to change settings.
            </Typography>
          )}
        </Paper>
      )}
      {cfg && (
        <Paper variant="outlined" sx={{ p: 3 }}>
          <Typography variant="subtitle1" gutterBottom>
            Deployment (set via environment variables)
          </Typography>
          <Typography variant="body2">Max cameras: {cfg.max_cameras}</Typography>
          <Typography variant="body2">Face detector: {cfg.face_detector_backend} on {cfg.detector_device} (GPU_DEVICE={cfg.gpu_device})</Typography>
          <Typography variant="body2">Concurrent inference slots: {cfg.inference_concurrency}</Typography>
          <Typography variant="body2">Display timezone: {cfg.display_timezone} (timestamps are stored in UTC)</Typography>
        </Paper>
      )}
    </Stack>
  );
}
