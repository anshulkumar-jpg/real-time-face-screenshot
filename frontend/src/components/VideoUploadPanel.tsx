import { useRef, useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import LinearProgress from "@mui/material/LinearProgress";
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
import UploadFileIcon from "@mui/icons-material/UploadFile";
import { Link as RouterLink } from "react-router-dom";
import Link from "@mui/material/Link";
import { JobBadge } from "./StatusBadge";
import { videoService } from "../services/videoService";
import { usePolling } from "../hooks/usePolling";
import type { Camera } from "../types";

export function VideoUploadPanel({ cameras, canUpload }: { cameras: Camera[]; canUpload: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [cameraId, setCameraId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const jobs = usePolling(() => videoService.jobs(), 2000);

  const upload = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      await videoService.upload(file, cameraId || undefined);
      setFile(null);
      if (input.current) input.current.value = "";
      await jobs.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const stop = async (id: string) => {
    try {
      await videoService.stop(id);
      await jobs.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Typography variant="h6" gutterBottom>
        Uploaded video files
      </Typography>
      <Typography variant="body2" color="text.secondary" gutterBottom>
        Process a recorded video with the same detection pipeline. Snapshots appear in the gallery under the
        camera ID <code>upload_…</code>. Upload time, not recording time, is used for the snapshot timestamp.
      </Typography>
      {canUpload && (
        <Stack direction={{ xs: "column", sm: "row" }} spacing={2} alignItems={{ sm: "center" }} my={2}>
          <Button component="label" variant="outlined" startIcon={<UploadFileIcon />}>
            {file ? file.name : "Choose video…"}
            <input
              ref={input}
              hidden
              type="file"
              accept=".mp4,.avi,.mov,.mkv,.webm,.m4v,video/*"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </Button>
          <TextField
            select
            size="small"
            label="Use thresholds of camera"
            value={cameraId}
            onChange={(e) => setCameraId(e.target.value)}
            sx={{ minWidth: 220 }}
          >
            <MenuItem value="">Global defaults</MenuItem>
            {cameras.map((c) => (
              <MenuItem key={c.id} value={c.id}>
                {c.name} ({c.id})
              </MenuItem>
            ))}
          </TextField>
          <Button variant="contained" onClick={upload} disabled={!file || busy}>
            {busy ? "Uploading…" : "Upload & process"}
          </Button>
        </Stack>
      )}
      {busy && <LinearProgress />}
      {error && (
        <Alert severity="error" sx={{ my: 1 }}>
          {error}
        </Alert>
      )}
      {jobs.data && jobs.data.length > 0 && (
        <Box sx={{ overflowX: "auto" }}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>File</TableCell>
                <TableCell>Status</TableCell>
                <TableCell sx={{ minWidth: 140 }}>Progress</TableCell>
                <TableCell align="right">Snapshots</TableCell>
                <TableCell />
              </TableRow>
            </TableHead>
            <TableBody>
              {jobs.data.slice(0, 8).map((j) => (
                <TableRow key={j.id}>
                  <TableCell>
                    {j.filename}
                    {j.error && (
                      <Typography variant="caption" color="error" display="block">
                        {j.error}
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell>
                    <JobBadge status={j.status} />
                  </TableCell>
                  <TableCell>
                    <LinearProgress variant="determinate" value={Math.round(j.progress * 100)} />
                  </TableCell>
                  <TableCell align="right">
                    {j.snapshots_count > 0 ? (
                      <Link component={RouterLink} to={`/snapshots?camera=${j.camera_id}`}>
                        {j.snapshots_count}
                      </Link>
                    ) : (
                      0
                    )}
                  </TableCell>
                  <TableCell align="right">
                    {canUpload && (j.status === "running" || j.status === "queued") && (
                      <Button size="small" color="warning" onClick={() => stop(j.id)}>
                        Stop
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Box>
      )}
    </Paper>
  );
}
