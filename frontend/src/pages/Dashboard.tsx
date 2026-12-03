import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Skeleton from "@mui/material/Skeleton";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import { Link as RouterLink } from "react-router-dom";
import { CameraCard } from "../components/CameraCard";
import { SnapshotCard } from "../components/SnapshotCard";
import { SnapshotDialog } from "../components/SnapshotDialog";
import { usePolling } from "../hooks/usePolling";
import { cameraService } from "../services/cameraService";
import { snapshotService } from "../services/snapshotService";
import type { Snapshot } from "../types";

function Stat({ label, value, loading }: { label: string; value: number | string; loading: boolean }) {
  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Typography variant="body2" color="text.secondary">
        {label}
      </Typography>
      {loading ? <Skeleton width={60} height={44} /> : <Typography variant="h4">{value}</Typography>}
    </Paper>
  );
}

export default function Dashboard() {
  const stats = usePolling(() => snapshotService.stats(), 5000);
  const cams = usePolling(() => cameraService.list(), 3000);
  const [open, setOpen] = useState<Snapshot | null>(null);
  const s = stats.data;

  return (
    <Stack spacing={3}>
      <Typography variant="h5">Dashboard</Typography>
      {(stats.error || cams.error) && <Alert severity="error">{stats.error ?? cams.error}</Alert>}

      <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr 1fr", md: "repeat(3, 1fr)" }, gap: 2 }}>
        <Stat label="Registered cameras" value={s?.total_cameras ?? 0} loading={stats.loading && !s} />
        <Stat label="Active cameras" value={s?.active_cameras ?? 0} loading={stats.loading && !s} />
        <Stat label="Total snapshots" value={s?.total_snapshots ?? 0} loading={stats.loading && !s} />
      </Box>

      <Box>
        <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
          <Typography variant="h6">Camera processing status</Typography>
          <Button component={RouterLink} to="/cameras" size="small">
            Manage cameras
          </Button>
        </Stack>
        {cams.loading && !cams.data ? (
          <Skeleton variant="rounded" height={90} />
        ) : cams.data && cams.data.length > 0 ? (
          <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", md: "1fr 1fr", xl: "repeat(3, 1fr)" }, gap: 2 }}>
            {cams.data.map((c) => (
              <CameraCard key={c.id} camera={c} />
            ))}
          </Box>
        ) : (
          <Alert severity="info">No cameras registered yet. Add one on the Cameras page.</Alert>
        )}
      </Box>

      <Box>
        <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
          <Typography variant="h6">Recent snapshot events</Typography>
          <Button component={RouterLink} to="/snapshots" size="small">
            Open gallery
          </Button>
        </Stack>
        {stats.loading && !s ? (
          <Skeleton variant="rounded" height={200} />
        ) : s && s.recent_snapshots.length > 0 ? (
          <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr 1fr", md: "repeat(4, 1fr)", xl: "repeat(6, 1fr)" }, gap: 2 }}>
            {s.recent_snapshots.map((sn) => (
              <SnapshotCard key={sn.id} snapshot={sn} onOpen={setOpen} />
            ))}
          </Box>
        ) : (
          <Alert severity="info">No snapshots captured yet.</Alert>
        )}
      </Box>
      <SnapshotDialog
        snapshot={open}
        onClose={() => setOpen(null)}
        onDeleted={() => {
          setOpen(null);
          stats.reload();
        }}
      />
    </Stack>
  );
}
