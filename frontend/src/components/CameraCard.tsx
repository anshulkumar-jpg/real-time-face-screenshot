import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Link as RouterLink } from "react-router-dom";
import Link from "@mui/material/Link";
import { StatusBadge } from "./StatusBadge";
import type { Camera } from "../types";

/** Compact camera status card used on the dashboard. */
export function CameraCard({ camera: c }: { camera: Camera }) {
  const st = c.status;
  return (
    <Card variant="outlined">
      <CardContent>
        <Stack direction="row" justifyContent="space-between" alignItems="center">
          <Link component={RouterLink} to={`/live/${encodeURIComponent(c.id)}`} underline="hover" variant="subtitle1">
            {c.name}
          </Link>
          <StatusBadge state={st.state} />
        </Stack>
        <Typography variant="caption" color="text.secondary" display="block">
          {c.id} · {c.source_display}
        </Typography>
        {st.state === "running" ? (
          <Typography variant="caption" display="block" mt={1}>
            {st.capture_fps?.toFixed(1)} fps in · {st.processing_fps?.toFixed(1)} fps analysed ·{" "}
            {st.avg_inference_ms?.toFixed(0)} ms/frame · {st.faces_in_frame ?? 0} face(s)
          </Typography>
        ) : st.last_error ? (
          <Typography variant="caption" color="error" display="block" mt={1}>
            {st.last_error}
          </Typography>
        ) : null}
        {!c.snapshot_enabled && (
          <Typography variant="caption" color="warning.main" display="block">
            Snapshot capture disabled for this camera
          </Typography>
        )}
      </CardContent>
    </Card>
  );
}
