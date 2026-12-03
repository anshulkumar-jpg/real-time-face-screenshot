import { useEffect, useState } from "react";
import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import TextField from "@mui/material/TextField";
import { cameraService } from "../services/cameraService";
import type { Camera } from "../types";

interface Props {
  open: boolean;
  camera: Camera | null; // null = add
  onClose: () => void;
  onSaved: () => void;
}

const WEBCAM_RE = /^(\d{1,2}|\/dev\/video\d+)$/;

/** Add a camera from nothing but its stream address (RTSP / RTMP / HLS / HTTP / webcam index). */
export function CameraFormDialog({ open, camera, onClose, onSaved }: Props) {
  const editing = camera !== null;
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setUrl("");
    setError(null);
  }, [open, camera]);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const value = url.trim();
      if (editing) {
        await cameraService.update(camera!.id, {
          source: value,
          source_type: WEBCAM_RE.test(value) ? "webcam" : "rtsp",
        });
      } else {
        await cameraService.addStream(value);
      }
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={busy ? undefined : onClose} maxWidth="sm" fullWidth>
      <DialogTitle>{editing ? `Change stream · ${camera!.name}` : "Add camera"}</DialogTitle>
      <DialogContent>
        <TextField
          autoFocus
          fullWidth
          margin="dense"
          label="Camera stream URL"
          placeholder="rtsp://… · rtmp://… · http://…/index.m3u8 · http://…/video"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && url.trim() && !busy) void save();
          }}
          autoComplete="off"
          helperText={
            editing
              ? "New stream address for this camera. Saved encrypted, never shown again."
              : "Paste any stream link: RTSP, RTMP, HLS (.m3u8), MJPEG/HTTP or a MediaMTX page."
          }
        />
        {error && (
          <Alert severity="error" sx={{ mt: 2 }}>
            {error}
          </Alert>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        <Button variant="contained" onClick={save} disabled={busy || url.trim() === ""}>
          {editing ? "Save" : "Add camera"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
