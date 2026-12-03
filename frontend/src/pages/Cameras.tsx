import { useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Skeleton from "@mui/material/Skeleton";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import AddIcon from "@mui/icons-material/Add";
import { Link as RouterLink } from "react-router-dom";
import Link from "@mui/material/Link";
import { CameraFormDialog } from "../components/CameraFormDialog";
import { StatusBadge } from "../components/StatusBadge";
import { VideoUploadPanel } from "../components/VideoUploadPanel";
import { useAuth } from "../hooks/useAuth";
import { usePolling } from "../hooks/usePolling";
import { cameraService } from "../services/cameraService";
import { configService } from "../services/videoService";
import type { Camera } from "../types";

export default function Cameras() {
  const { isAdmin } = useAuth();
  const cams = usePolling(() => cameraService.list(), 2500);
  const cfg = usePolling(() => configService.get(), 60000);
  const [dialog, setDialog] = useState<{ open: boolean; camera: Camera | null }>({ open: false, camera: null });
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const act = async (id: string, fn: () => Promise<unknown>) => {
    setBusyId(id);
    setError(null);
    setInfo(null);
    try {
      await fn();
      await cams.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const test = (c: Camera) =>
    act(c.id, async () => {
      const r = await cameraService.testSaved(c.id);
      setInfo(`${c.name}: ${r.message}`);
      if (!r.ok) setError(`${c.name}: ${r.message}`);
    });

  const remove = (c: Camera) => {
    if (!window.confirm(`Remove camera "${c.name}" and stop its processing? Existing snapshots are kept.`)) return;
    void act(c.id, () => cameraService.remove(c.id));
  };

  const list = cams.data ?? [];
  return (
    <Stack spacing={3}>
      <Stack direction="row" justifyContent="space-between" alignItems="center">
        <Typography variant="h5">Cameras</Typography>
        {isAdmin && (
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => setDialog({ open: true, camera: null })}>
            Add camera
          </Button>
        )}
      </Stack>
      {error && <Alert severity="error" onClose={() => setError(null)}>{error}</Alert>}
      {info && !error && <Alert severity="success" onClose={() => setInfo(null)}>{info}</Alert>}
      {cfg.data && list.length >= cfg.data.max_cameras && (
        <Alert severity="info">Camera limit reached ({cfg.data.max_cameras}). Remove a camera or raise MAX_CAMERAS.</Alert>
      )}

      <Paper variant="outlined" sx={{ overflowX: "auto" }}>
        {cams.loading && !cams.data ? (
          <Skeleton variant="rectangular" height={140} />
        ) : list.length === 0 ? (
          <Box p={3}>
            <Typography color="text.secondary">No cameras yet. Add an RTSP camera or a USB webcam.</Typography>
          </Box>
        ) : (
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Camera</TableCell>
                <TableCell>Source</TableCell>
                <TableCell>Status</TableCell>
                <TableCell>Thresholds</TableCell>
                <TableCell align="center">Snapshots</TableCell>
                <TableCell align="right">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {list.map((c) => {
                const running = ["running", "starting", "reconnecting"].includes(c.status.state);
                const e = c.effective_settings;
                return (
                  <TableRow key={c.id} hover>
                    <TableCell>
                      <Link component={RouterLink} to={`/live/${encodeURIComponent(c.id)}`} underline="hover">
                        {c.name}
                      </Link>
                      <Typography variant="caption" color="text.secondary" display="block">
                        {c.id}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Typography variant="body2">{c.source_display}</Typography>
                    </TableCell>
                    <TableCell>
                      <StatusBadge state={c.status.state} />
                      {c.status.state === "running" && (
                        <Typography variant="caption" display="block" color="text.secondary">
                          {c.status.capture_fps?.toFixed(1)} fps · {c.status.avg_inference_ms?.toFixed(0)} ms
                        </Typography>
                      )}
                      {c.status.last_error && c.status.state !== "running" && (
                        <Typography variant="caption" color="error" display="block" sx={{ maxWidth: 260 }}>
                          {c.status.last_error}
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell>
                      <Typography variant="caption" display="block">
                        yaw ±{e.max_yaw_angle}° (≙{e.yaw_offset}°) · pitch ±{e.max_pitch_angle}° (≙{e.pitch_offset}°)
                      </Typography>
                      <Typography variant="caption" color="text.secondary" display="block">
                        look ≥ {e.min_look_duration_seconds}s · cooldown {e.snapshot_cooldown_seconds}s
                      </Typography>
                    </TableCell>
                    <TableCell align="center">
                      <Tooltip title={isAdmin ? "Enable or disable snapshot capture" : "Snapshot capture"}>
                        <span>
                          <Switch
                            size="small"
                            checked={c.snapshot_enabled}
                            disabled={!isAdmin || busyId === c.id}
                            onChange={(ev) => act(c.id, () => cameraService.update(c.id, { snapshot_enabled: ev.target.checked }))}
                            inputProps={{ "aria-label": `Capture snapshots for ${c.name}` }}
                          />
                        </span>
                      </Tooltip>
                    </TableCell>
                    <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                      {isAdmin ? (
                        <>
                          {running ? (
                            <Button size="small" color="warning" disabled={busyId === c.id} onClick={() => act(c.id, () => cameraService.stop(c.id))}>
                              Stop
                            </Button>
                          ) : (
                            <Button size="small" color="success" disabled={busyId === c.id} onClick={() => act(c.id, () => cameraService.start(c.id))}>
                              Start
                            </Button>
                          )}
                          <Button size="small" disabled={busyId === c.id} onClick={() => test(c)}>
                            Test
                          </Button>
                          <Button size="small" onClick={() => setDialog({ open: true, camera: c })}>
                            Edit
                          </Button>
                          <Button size="small" color="error" disabled={busyId === c.id} onClick={() => remove(c)}>
                            Remove
                          </Button>
                        </>
                      ) : (
                        <Typography variant="caption" color="text.secondary">
                          read-only
                        </Typography>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </Paper>

      <VideoUploadPanel cameras={list} canUpload={isAdmin} />

      <CameraFormDialog
        open={dialog.open}
        camera={dialog.camera}
        defaults={cfg.data?.defaults ?? null}
        onClose={() => setDialog({ open: false, camera: null })}
        onSaved={() => {
          setDialog({ open: false, camera: null });
          void cams.reload();
        }}
      />
    </Stack>
  );
}
