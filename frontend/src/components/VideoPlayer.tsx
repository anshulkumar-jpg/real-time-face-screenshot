import { useCallback, useEffect, useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Typography from "@mui/material/Typography";
import { cameraService } from "../services/cameraService";
import type { Camera } from "../types";

/**
 * Live view of one camera.
 *
 * The backend decodes the camera (RTSP/webcam), draws the face boxes / track IDs / pose / facing state and
 * serves a motion-JPEG stream. The browser never receives the RTSP address. If the camera is not running (or
 * has produced no frame yet) we show its processing status instead of pretending a stream exists.
 */
export function VideoPlayer({ camera }: { camera: Camera }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const live = camera.status.state === "running" && camera.status.live_available;

  useEffect(() => {
    let alive = true;
    setFailed(false);
    setUrl(null);
    if (!live) return;
    cameraService
      .streamUrl(camera.id)
      .then((u) => alive && setUrl(u))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [camera.id, live, attempt]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  if (!live) {
    return (
      <Box sx={{ bgcolor: "#111", color: "grey.400", p: 4, borderRadius: 1, minHeight: 280, display: "grid", placeItems: "center", textAlign: "center" }}>
        <Box>
          <Typography variant="h6" color="grey.300">
            No live video
          </Typography>
          <Typography variant="body2">
            Camera {camera.id} is <b>{camera.status.state}</b>.
          </Typography>
          {camera.status.state === "stopped" && <Typography variant="body2">Start processing on the Cameras page.</Typography>}
          {camera.status.state === "running" && <Typography variant="body2">Waiting for the first frame…</Typography>}
          {camera.status.last_error && (
            <Typography variant="body2" color="error.light" mt={1}>
              {camera.status.last_error}
            </Typography>
          )}
        </Box>
      </Box>
    );
  }
  if (failed) {
    return (
      <Alert severity="warning" action={<Button onClick={retry}>Retry</Button>}>
        The live stream was interrupted.
      </Alert>
    );
  }
  if (!url) return <CircularProgress />;
  return (
    <Box
      component="img"
      src={url}
      alt={`Live view of ${camera.name} with face detections`}
      onError={() => setFailed(true)}
      sx={{ width: "100%", maxHeight: "70vh", objectFit: "contain", bgcolor: "#000", borderRadius: 1, display: "block" }}
    />
  );
}
