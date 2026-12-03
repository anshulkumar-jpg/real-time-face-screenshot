import { useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Typography from "@mui/material/Typography";
import { AuthedImage } from "./AuthedImage";
import { snapshotService } from "../services/snapshotService";
import { deg, formatLocal } from "../services/format";
import { useAuth } from "../hooks/useAuth";
import type { Snapshot } from "../types";

interface Props {
  snapshot: Snapshot | null;
  onClose: () => void;
  onDeleted: () => void;
}

export function SnapshotDialog({ snapshot: s, onClose, onDeleted }: Props) {
  const [tab, setTab] = useState<"original" | "annotated" | "face">("original");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { isAdmin } = useAuth();
  if (!s) return null;

  const path = tab === "original" ? s.image_url : tab === "annotated" ? s.annotated_url : s.face_url;

  const remove = async () => {
    if (!window.confirm("Delete this snapshot and its image files? This cannot be undone.")) return;
    setBusy(true);
    try {
      await snapshotService.remove(s.id);
      onDeleted();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>
        Snapshot · {s.camera_id} · track {s.tracking_id}
      </DialogTitle>
      <DialogContent>
        <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 1 }}>
          <Tab value="original" label="Original frame" />
          <Tab value="annotated" label="Annotated frame" disabled={!s.annotated_url} />
          <Tab value="face" label="Face crop" />
        </Tabs>
        <AuthedImage path={path} alt={`${tab} image`} height={420} fit="contain" />
        <Box mt={2} sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, gap: 0.5 }}>
          <Typography variant="body2">
            <b>Time:</b> {formatLocal(s)} ({s.timezone})
          </Typography>
          <Typography variant="body2">
            <b>UTC:</b> {s.event_time}
          </Typography>
          <Typography variant="body2">
            <b>Head pose:</b> yaw {deg(s.yaw)}, pitch {deg(s.pitch)}, roll {deg(s.roll)}
          </Typography>
          <Typography variant="body2">
            <b>Face confidence:</b> {(s.face_confidence * 100).toFixed(1)}%
          </Typography>
          <Typography variant="body2">
            <b>Camera-facing duration:</b> {s.look_duration_seconds.toFixed(2)} s
          </Typography>
          <Typography variant="body2">
            <b>Thresholds used:</b> yaw ±{String(s.camera_config.max_yaw_angle)}°, pitch ±
            {String(s.camera_config.max_pitch_angle)}° (offset {String(s.camera_config.yaw_offset)}° /{" "}
            {String(s.camera_config.pitch_offset)}°)
          </Typography>
          <Typography variant="caption" color="text.secondary" sx={{ gridColumn: "1 / -1" }}>
            Snapshot ID {s.id}
          </Typography>
        </Box>
        {error && (
          <Alert severity="error" sx={{ mt: 2 }}>
            {error}
          </Alert>
        )}
      </DialogContent>
      <DialogActions>
        {isAdmin && (
          <Button color="error" onClick={remove} disabled={busy}>
            Delete
          </Button>
        )}
        <Box flexGrow={1} />
        <Button onClick={onClose}>Close</Button>
      </DialogActions>
    </Dialog>
  );
}
