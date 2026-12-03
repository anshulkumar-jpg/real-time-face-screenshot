import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Checkbox from "@mui/material/Checkbox";
import CardActions from "@mui/material/CardActions";
import CardActionArea from "@mui/material/CardActionArea";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { AuthedImage } from "./AuthedImage";
import { deg, formatLocal } from "../services/format";
import type { Snapshot } from "../types";

export function SnapshotCard({
  snapshot: s,
  onOpen,
  onDelete,
  selected,
  onToggle,
}: {
  snapshot: Snapshot;
  onOpen: (s: Snapshot) => void;
  onDelete?: (s: Snapshot) => void;
  selected?: boolean;
  onToggle?: (s: Snapshot) => void;
}) {
  return (
    <Card variant="outlined" sx={{ position: "relative", ...(selected ? { borderColor: "primary.main", borderWidth: 2 } : {}) }}>
      {onToggle && (
        <Checkbox
          checked={!!selected}
          onChange={() => onToggle(s)}
          slotProps={{ input: { "aria-label": `Select snapshot from ${s.camera_id}` } }}
          sx={{ position: "absolute", top: 4, left: 4, zIndex: 1, bgcolor: "background.paper", borderRadius: 1, p: 0.5 }}
        />
      )}
      <CardActionArea onClick={() => onOpen(s)} aria-label={`Open snapshot from ${s.camera_id}`}>
        <AuthedImage path={s.face_url} alt={`Face crop, camera ${s.camera_id}`} height={190} />
        <CardContent sx={{ pb: "12px !important" }}>
          <Stack direction="row" justifyContent="space-between" alignItems="center" mb={0.5}>
            <Typography variant="subtitle2" noWrap title={s.camera_id}>
              {s.camera_id}
            </Typography>
            <Chip size="small" label={`ID ${s.tracking_id}`} />
          </Stack>
          <Typography variant="caption" color="text.secondary" display="block">
            {formatLocal(s)}
          </Typography>
          <Typography variant="caption" display="block" mt={0.5}>
            Yaw {deg(s.yaw)} · Pitch {deg(s.pitch)} · Roll {deg(s.roll)}
          </Typography>
          <Typography variant="caption" color="text.secondary" display="block">
            Confidence {(s.face_confidence * 100).toFixed(0)}% · Looked {s.look_duration_seconds.toFixed(1)} s
          </Typography>
        </CardContent>
      </CardActionArea>
      {onDelete && (
        <CardActions sx={{ pt: 0, justifyContent: "flex-end" }}>
          <Button size="small" color="error" onClick={() => onDelete(s)} aria-label={`Delete snapshot from ${s.camera_id}`}>
            Delete
          </Button>
        </CardActions>
      )}
    </Card>
  );
}
