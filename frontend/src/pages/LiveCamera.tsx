import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { FacingBadge, StatusBadge } from "../components/StatusBadge";
import { VideoPlayer } from "../components/VideoPlayer";
import { useAuth } from "../hooks/useAuth";
import { usePolling } from "../hooks/usePolling";
import { cameraService } from "../services/cameraService";
import { deg } from "../services/format";

export default function LiveCamera() {
  const { cameraId } = useParams();
  const navigate = useNavigate();
  const { isAdmin } = useAuth();
  const cams = usePolling(() => cameraService.list(), 2000);
  const camera = cams.data?.find((c) => c.id === cameraId) ?? null;
  const tracks = usePolling(
    () => (cameraId ? cameraService.tracks(cameraId) : Promise.resolve({ camera_id: "", tracks: [] })),
    600,
    [cameraId],
  );
  const [msg, setMsg] = useState<{ severity: "success" | "error"; text: string } | null>(null);

  const calibrate = async () => {
    if (!camera) return;
    try {
      const r = await cameraService.calibrate(camera.id);
      setMsg({ severity: "success", text: `${r.message} (yaw ${r.yaw_offset}°, pitch ${r.pitch_offset}°)` });
      void cams.reload();
    } catch (e) {
      setMsg({ severity: "error", text: e instanceof Error ? e.message : String(e) });
    }
  };

  return (
    <Stack spacing={2}>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={2} alignItems={{ sm: "center" }}>
        <Typography variant="h5" sx={{ flexGrow: 1 }}>
          Live view
        </Typography>
        <TextField
          select
          size="small"
          label="Camera"
          value={cameraId && camera ? cameraId : ""}
          onChange={(e) => navigate(`/live/${encodeURIComponent(e.target.value)}`)}
          sx={{ minWidth: 240 }}
        >
          {(cams.data ?? []).map((c) => (
            <MenuItem key={c.id} value={c.id}>
              {c.name} ({c.id})
            </MenuItem>
          ))}
        </TextField>
      </Stack>

      {cams.error && <Alert severity="error">{cams.error}</Alert>}
      {!cameraId && <Alert severity="info">Select a camera to view its processed stream.</Alert>}
      {cameraId && cams.data && !camera && <Alert severity="warning">Camera “{cameraId}” was not found.</Alert>}

      {camera && (
        <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", lg: "2fr 1fr" }, gap: 2 }}>
          <Box>
            <Stack direction="row" spacing={1.5} alignItems="center" mb={1} flexWrap="wrap">
              <Typography variant="subtitle1">
                {camera.name} <Typography component="span" variant="caption" color="text.secondary">({camera.id})</Typography>
              </Typography>
              <StatusBadge state={camera.status.state} />
              {camera.status.resolution && (
                <Typography variant="caption" color="text.secondary">
                  {camera.status.resolution[0]}×{camera.status.resolution[1]}
                </Typography>
              )}
            </Stack>
            <VideoPlayer camera={camera} />
          </Box>

          <Stack spacing={2}>
            <Paper variant="outlined" sx={{ p: 2 }}>
              <Typography variant="subtitle2" gutterBottom>
                Processing
              </Typography>
              <Typography variant="body2">
                {camera.status.capture_fps?.toFixed(1) ?? "–"} fps captured · {camera.status.processing_fps?.toFixed(1) ?? "–"} fps analysed
              </Typography>
              <Typography variant="body2">
                {camera.status.avg_inference_ms?.toFixed(0) ?? "–"} ms per analysed frame · {camera.status.frames_dropped ?? 0} dropped
              </Typography>
              <Typography variant="body2">
                Reconnects: {camera.status.reconnect_count ?? 0} · Snapshots queued: {camera.status.snapshots_queued ?? 0}
              </Typography>
              {isAdmin && (
                <Box mt={1.5}>
                  <Button size="small" variant="outlined" onClick={calibrate} disabled={camera.status.state !== "running"}>
                    Calibrate from face looking at camera
                  </Button>
                  <Typography variant="caption" color="text.secondary" display="block" mt={0.5}>
                    Have one person look straight into the lens, then press. Their head pose becomes this camera&apos;s
                    “facing” direction.
                  </Typography>
                </Box>
              )}
              {msg && (
                <Alert severity={msg.severity} sx={{ mt: 1 }} onClose={() => setMsg(null)}>
                  {msg.text}
                </Alert>
              )}
            </Paper>

            <Paper variant="outlined" sx={{ overflowX: "auto" }}>
              <Typography variant="subtitle2" sx={{ p: 2, pb: 1 }}>
                Detected faces
              </Typography>
              {tracks.data && tracks.data.tracks.length > 0 ? (
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>ID</TableCell>
                      <TableCell>Status</TableCell>
                      <TableCell>Yaw / Pitch / Roll</TableCell>
                      <TableCell align="right">Look</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {tracks.data.tracks.map((t) => (
                      <TableRow key={t.tracking_id}>
                        <TableCell>{t.tracking_id}</TableCell>
                        <TableCell>
                          <FacingBadge state={t.state} />
                          {t.reasons.length > 0 && (
                            <Typography variant="caption" color="text.secondary" display="block">
                              {t.reasons.join(", ").replace(/_/g, " ")}
                            </Typography>
                          )}
                        </TableCell>
                        <TableCell>{t.pose_valid ? `${deg(t.yaw)} / ${deg(t.pitch)} / ${deg(t.roll)}` : "—"}</TableCell>
                        <TableCell align="right">
                          {t.look_duration.toFixed(1)} s{t.cooldown_active ? " ⏳" : ""}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              ) : (
                <Typography variant="body2" color="text.secondary" sx={{ p: 2, pt: 0 }}>
                  {camera.status.state === "running" ? "No faces in view." : "Camera is not running."}
                </Typography>
              )}
            </Paper>
          </Stack>
        </Box>
      )}
    </Stack>
  );
}
