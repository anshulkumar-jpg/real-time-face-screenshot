import { useEffect, useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { cameraService } from "../services/cameraService";
import type { Camera, CameraSettings, GlobalDefaults, SourceType } from "../types";

interface NumField {
  key: keyof CameraSettings;
  label: string;
  help: string;
  defaultKey?: keyof GlobalDefaults;
  step?: number;
}

const FIELDS: NumField[] = [
  { key: "max_yaw_angle", label: "Max yaw (°)", help: "Left/right head turn still counted as facing", defaultKey: "max_yaw_angle", step: 1 },
  { key: "max_pitch_angle", label: "Max pitch (°)", help: "Up/down head tilt still counted as facing", defaultKey: "max_pitch_angle", step: 1 },
  { key: "yaw_offset", label: "Facing yaw offset (°)", help: "Yaw measured when someone looks into THIS camera", step: 1 },
  { key: "pitch_offset", label: "Facing pitch offset (°)", help: "Pitch measured when someone looks into THIS camera (negative for ceiling cameras)", step: 1 },
  { key: "min_look_duration_seconds", label: "Min look duration (s)", help: "Continuous time required before a snapshot", defaultKey: "min_look_duration_seconds", step: 0.05 },
  { key: "snapshot_cooldown_seconds", label: "Snapshot cooldown (s)", help: "Minimum time between snapshots of the same person", defaultKey: "snapshot_cooldown_seconds", step: 1 },
  { key: "face_confidence_threshold", label: "Face confidence (0–1)", help: "Minimum detector confidence", defaultKey: "face_confidence_threshold", step: 0.05 },
  { key: "min_face_size_px", label: "Min face size (px)", help: "Smaller faces are ignored (pose unreliable)", defaultKey: "min_face_size_px", step: 1 },
  { key: "processing_fps", label: "Processing FPS", help: "Frames per second analysed (the stream itself is not limited)", defaultKey: "processing_fps", step: 1 },
];

const FACE_HEIGHT_M = 1.6;

function buildRtspUrl(p: {
  ip: string;
  port: string;
  username: string;
  password: string;
  channel: string;
  brand: "hikvision" | "dahua";
}): string {
  const ch = Math.max(1, parseInt(p.channel, 10) || 1);
  const auth = p.username
    ? `${encodeURIComponent(p.username)}${p.password ? ":" + encodeURIComponent(p.password) : ""}@`
    : "";
  const host = p.ip.trim() + (p.port.trim() ? `:${p.port.trim()}` : "");
  const path = p.brand === "hikvision" ? `/Streaming/Channels/${ch}01` : `/cam/realmonitor?channel=${ch}&subtype=0`;
  return `rtsp://${auth}${host}${path}`;
}

interface Props {
  open: boolean;
  camera: Camera | null; // null = add
  defaults: GlobalDefaults | null;
  onClose: () => void;
  onSaved: () => void;
}

export function CameraFormDialog({ open, camera, defaults, onClose, onSaved }: Props) {
  const editing = camera !== null;
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [sourceType, setSourceType] = useState<SourceType>("rtsp");
  const [camHeight, setCamHeight] = useState("");
  const [distance, setDistance] = useState("");
  const [webcamSource, setWebcamSource] = useState("");
  const [ip, setIp] = useState("");
  const [port, setPort] = useState("554");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [channel, setChannel] = useState("1");
  const [brand, setBrand] = useState<"hikvision" | "dahua">("hikvision");
  const source =
    sourceType === "webcam"
      ? webcamSource
      : ip.trim()
        ? buildRtspUrl({ ip, port, username, password, channel, brand })
        : "";
  const [snapshotEnabled, setSnapshotEnabled] = useState(true);
  const [autostart, setAutostart] = useState(false);
  const [eyeGaze, setEyeGaze] = useState<boolean | null>(null);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [test, setTest] = useState<{ ok: boolean; message: string } | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setTest(null);
    setWebcamSource("");
    setCamHeight("");
    setDistance("");
    setIp("");
    setPort("554");
    setUsername("");
    setPassword("");
    setChannel("1");
    setBrand("hikvision");
    setId("");
    setName(camera?.name ?? "");
    setSourceType(camera?.source_type ?? "rtsp");
    setSnapshotEnabled(camera?.snapshot_enabled ?? true);
    setAutostart(false);
    setEyeGaze(camera?.settings.eye_gaze_enabled ?? null);
    const v: Record<string, string> = {};
    for (const f of FIELDS) {
      const cur = camera?.settings[f.key];
      v[f.key] = cur === null || cur === undefined ? "" : String(cur);
    }
    setVals(v);
  }, [open, camera]);

  // A camera mounted above face height sees "looking at the lens" as a downward pitch (negative offset).
  const updateGeometry = (h: string, d: string) => {
    setCamHeight(h);
    setDistance(d);
    const hv = parseFloat(h);
    const dv = parseFloat(d);
    if (hv > 0 && dv > 0) {
      const deg = -(Math.atan((hv - FACE_HEIGHT_M) / dv) * 180) / Math.PI;
      setVals((p) => ({ ...p, pitch_offset: (Math.round(deg * 10) / 10).toString() }));
    }
  };

  const buildSettings =(): CameraSettings => {
    const s: Record<string, number | boolean | null> = {};
    for (const f of FIELDS) {
      const raw = (vals[f.key] ?? "").trim();
      s[f.key] = raw === "" ? null : Number(raw);
    }
    s.eye_gaze_enabled = eyeGaze;
    return s as CameraSettings;
  };

  const runTest = async () => {
    setTest(null);
    setBusy(true);
    try {
      const res =
        editing && source.trim() === ""
          ? await cameraService.testSaved(camera!.id)
          : await cameraService.testSource(sourceType, source.trim());
      setTest(res);
    } catch (e) {
      setTest({ ok: false, message: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const settings = buildSettings();
      if (editing) {
        await cameraService.update(camera!.id, {
          name: name.trim(),
          snapshot_enabled: snapshotEnabled,
          settings,
          ...(source.trim() ? { source: source.trim(), source_type: sourceType } : {}),
        });
      } else {
        await cameraService.create({
          ...(id.trim() ? { id: id.trim() } : {}),
          name: name.trim(),
          source_type: sourceType,
          source: source.trim(),
          snapshot_enabled: snapshotEnabled,
          autostart,
          settings,
        });
      }
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const canSave = name.trim() !== "" && (editing || source.trim() !== "");

  return (
    <Dialog open={open} onClose={busy ? undefined : onClose} maxWidth="md" fullWidth>
      <DialogTitle>{editing ? `Edit camera · ${camera!.id}` : "Add camera"}</DialogTitle>
      <DialogContent dividers>
        <Stack spacing={2} mt={0.5}>
          {!editing && (
            <TextField
              label="Camera ID (optional)"
              value={id}
              onChange={(e) => setId(e.target.value)}
              helperText="Letters, digits, - and _. Leave empty to generate camera_01, camera_02, …"
              size="small"
            />
          )}
          <TextField label="Name" value={name} onChange={(e) => setName(e.target.value)} size="small" required />
          <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
            <TextField
              select
              label="Source type"
              value={sourceType}
              onChange={(e) => setSourceType(e.target.value as SourceType)}
              size="small"
              sx={{ minWidth: 180 }}
            >
              <MenuItem value="rtsp">RTSP CCTV camera</MenuItem>
              <MenuItem value="webcam">USB webcam</MenuItem>
            </TextField>
            {sourceType === "webcam" && (
              <TextField
                fullWidth
                label="Device index or /dev/videoN"
                placeholder="0"
                value={webcamSource}
                onChange={(e) => setWebcamSource(e.target.value)}
                size="small"
                autoComplete="off"
              />
            )}
          </Stack>
          {sourceType === "rtsp" && (
            <>
              <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                <TextField
                  fullWidth
                  label="IP address"
                  placeholder="192.168.1.20"
                  value={ip}
                  onChange={(e) => setIp(e.target.value)}
                  size="small"
                  autoComplete="off"
                />
                <TextField label="Port" value={port} onChange={(e) => setPort(e.target.value)} size="small" sx={{ width: 110 }} />
              </Stack>
              <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                <TextField fullWidth label="Username" value={username} onChange={(e) => setUsername(e.target.value)} size="small" autoComplete="off" />
                <TextField
                  fullWidth
                  label="Password"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  size="small"
                  autoComplete="new-password"
                />
              </Stack>
              <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                <TextField
                  label="Channel no."
                  type="number"
                  value={channel}
                  onChange={(e) => setChannel(e.target.value)}
                  size="small"
                  sx={{ minWidth: 140 }}
                />
                <TextField select label="Camera / NVR brand" value={brand} onChange={(e) => setBrand(e.target.value as "hikvision" | "dahua")} size="small" fullWidth>
                  <MenuItem value="hikvision">Hikvision (/Streaming/Channels/N01)</MenuItem>
                  <MenuItem value="dahua">Dahua / CP Plus (/cam/realmonitor?channel=N)</MenuItem>
                </TextField>
              </Stack>
              <Typography variant="caption" color="text.secondary" mt="-8px !important">
                {editing
                  ? "Leave IP empty to keep the stored address. "
                  : ""}
                Saved encrypted on the server; credentials are never displayed or logged.
              </Typography>
            </>
          )}
          <Stack direction="row" spacing={2} alignItems="center">
            <Button variant="outlined" onClick={runTest} disabled={busy || (!editing && !source.trim())}>
              Test connectivity
            </Button>
            {test && (
              <Alert severity={test.ok ? "success" : "error"} sx={{ flexGrow: 1, py: 0 }}>
                {test.message}
              </Alert>
            )}
          </Stack>

          <Stack direction="row" spacing={3} flexWrap="wrap">
            <FormControlLabel
              control={<Switch checked={snapshotEnabled} onChange={(e) => setSnapshotEnabled(e.target.checked)} />}
              label="Capture snapshots"
            />
            {!editing && (
              <FormControlLabel
                control={<Switch checked={autostart} onChange={(e) => setAutostart(e.target.checked)} />}
                label="Start processing now"
              />
            )}
            <FormControlLabel
              control={
                <Switch
                  checked={eyeGaze ?? defaults?.eye_gaze_enabled ?? false}
                  onChange={(e) => setEyeGaze(e.target.checked)}
                />
              }
              label="Require eye gaze (experimental)"
            />
          </Stack>

          <Typography variant="subtitle2" mt={1}>
            Camera mounting height
          </Typography>
          <Stack direction={{ xs: "column", sm: "row" }} spacing={2} alignItems={{ sm: "flex-start" }}>
            <TextField
              size="small"
              type="number"
              label="Camera height (m)"
              value={camHeight}
              onChange={(e) => updateGeometry(e.target.value, distance)}
              slotProps={{ htmlInput: { step: 0.1, min: 0 } }}
              helperText="Height of the camera from the floor"
            />
            <TextField
              size="small"
              type="number"
              label="Distance to people (m)"
              value={distance}
              onChange={(e) => updateGeometry(camHeight, e.target.value)}
              slotProps={{ htmlInput: { step: 0.5, min: 0.5 } }}
              helperText={`Horizontal distance from the camera to where people stand (face height assumed ${FACE_HEIGHT_M} m)`}
            />
            <Typography variant="caption" color="text.secondary" sx={{ pt: 1 }}>
              {camHeight && distance
                ? `→ Facing pitch offset set to ${vals.pitch_offset ?? "0"}° (you can still edit it below or use Calibrate)`
                : "Enter both to set the facing pitch offset automatically."}
            </Typography>
          </Stack>

          <Typography variant="subtitle2" mt={1}>
            Camera-facing thresholds &amp; timing
          </Typography>
          <Typography variant="caption" color="text.secondary" mt="-8px !important">
            Leave a field empty to use the global default (shown as placeholder). Defaults are only starting values —
            validate them against this camera&apos;s real footage, or use “Calibrate” on the Live page.
          </Typography>
          <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr 1fr" }, gap: 2 }}>
            {FIELDS.map((f) => (
              <TextField
                key={f.key}
                size="small"
                type="number"
                label={f.label}
                value={vals[f.key] ?? ""}
                onChange={(e) => setVals((p) => ({ ...p, [f.key]: e.target.value }))}
                placeholder={f.defaultKey && defaults ? String(defaults[f.defaultKey]) : "0"}
                helperText={f.help}
                slotProps={{ htmlInput: { step: f.step } }}
              />
            ))}
          </Box>
          {error && <Alert severity="error">{error}</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        <Button variant="contained" onClick={save} disabled={busy || !canSave}>
          {editing ? "Save changes" : "Add camera"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
