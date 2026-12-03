import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Pagination from "@mui/material/Pagination";
import Skeleton from "@mui/material/Skeleton";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { SnapshotCard } from "../components/SnapshotCard";
import { SnapshotDialog } from "../components/SnapshotDialog";
import { cameraService } from "../services/cameraService";
import { localInputToIso } from "../services/format";
import { snapshotService } from "../services/snapshotService";
import type { Snapshot, SnapshotList } from "../types";

const PAGE_SIZE = 24;

export default function Snapshots() {
  const [params, setParams] = useSearchParams();
  const [camera, setCamera] = useState(params.get("camera") ?? "");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<SnapshotList | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cameraOptions, setCameraOptions] = useState<string[]>([]);
  const [open, setOpen] = useState<Snapshot | null>(null);
  const [nonce, setNonce] = useState(0);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkBusy, setBulkBusy] = useState(false);

  useEffect(() => {
    cameraService.list().then((cs) => setCameraOptions(cs.map((c) => c.id))).catch(() => undefined);
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(
        await snapshotService.list({
          camera_id: camera.trim() || undefined,
          start: localInputToIso(start),
          end: localInputToIso(end),
          page,
          page_size: PAGE_SIZE,
        }),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [camera, start, end, page, nonce]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    void load();
  }, [load]);

  // Reset to the first page whenever a filter changes.
  useEffect(() => setPage(1), [camera, start, end]);
  useEffect(() => setSelected(new Set()), [camera, start, end, page]);

  const remove = async (s: Snapshot) => {
    if (!window.confirm("Delete this snapshot and its image files? This cannot be undone.")) return;
    try {
      await snapshotService.remove(s.id);
      setNonce((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const pageIds = data ? data.items.map((s) => s.id) : [];
  const allSelected = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const toggle = (s: Snapshot) =>
    setSelected((p) => {
      const n = new Set(p);
      if (n.has(s.id)) n.delete(s.id);
      else n.add(s.id);
      return n;
    });
  const toggleAll = () => setSelected(allSelected ? new Set() : new Set(pageIds));
  const removeSelected = async () => {
    const ids = Array.from(selected);
    if (!window.confirm(`Delete ${ids.length} snapshot${ids.length === 1 ? "" : "s"} and their image files? This cannot be undone.`)) return;
    setBulkBusy(true);
    const results = await Promise.allSettled(ids.map((id) => snapshotService.remove(id)));
    const failed = results.filter((r) => r.status === "rejected").length;
    setBulkBusy(false);
    setSelected(new Set());
    if (failed > 0) setError(`${failed} of ${ids.length} snapshots could not be deleted.`);
    setNonce((n) => n + 1);
  };

  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const clear = () => {
    setCamera("");
    setStart("");
    setEnd("");
    setParams({});
  };

  return (
    <Stack spacing={2}>
      <Typography variant="h5">Snapshot gallery</Typography>
      <Stack direction={{ xs: "column", md: "row" }} spacing={2} alignItems={{ md: "center" }}>
        <Autocomplete
          freeSolo
          size="small"
          options={cameraOptions}
          inputValue={camera}
          onInputChange={(_, v) => setCamera(v)}
          sx={{ minWidth: 240 }}
          renderInput={(p) => <TextField {...p} label="Camera ID" />}
        />
        <TextField size="small" type="datetime-local" label="From" value={start} onChange={(e) => setStart(e.target.value)} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField size="small" type="datetime-local" label="To" value={end} onChange={(e) => setEnd(e.target.value)} slotProps={{ inputLabel: { shrink: true } }} />
        <Button onClick={clear}>Clear</Button>
        <Box flexGrow={1} />
        <Button onClick={() => setNonce((n) => n + 1)}>Refresh</Button>
      </Stack>
      {error && <Alert severity="error">{error}</Alert>}

      {data && data.items.length > 0 && (
        <Stack direction="row" spacing={2} alignItems="center">
          <FormControlLabel
            control={
              <Checkbox
                checked={allSelected}
                indeterminate={selected.size > 0 && !allSelected}
                onChange={toggleAll}
              />
            }
            label={selected.size > 0 ? `${selected.size} selected` : "Select all"}
          />
          {selected.size > 0 && (
            <>
              <Button color="error" variant="contained" size="small" onClick={removeSelected} disabled={bulkBusy}>
                {bulkBusy ? "Deleting…" : `Delete selected (${selected.size})`}
              </Button>
              <Button size="small" onClick={() => setSelected(new Set())} disabled={bulkBusy}>
                Clear selection
              </Button>
            </>
          )}
        </Stack>
      )}

      {loading && !data ? (
        <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))", gap: 2 }}>
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} variant="rounded" height={280} />
          ))}
        </Box>
      ) : data && data.items.length > 0 ? (
        <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))", gap: 2, opacity: loading ? 0.5 : 1 }}>
          {data.items.map((s) => (
            <SnapshotCard
              key={s.id}
              snapshot={s}
              onOpen={setOpen}
              onDelete={remove}
              selected={selected.has(s.id)}
              onToggle={toggle}
            />
          ))}
        </Box>
      ) : (
        !error && <Alert severity="info">No snapshots match these filters.</Alert>
      )}

      <Stack direction="row" justifyContent="space-between" alignItems="center">
        <Typography variant="body2" color="text.secondary">
          {data ? `${data.total} snapshot${data.total === 1 ? "" : "s"}` : ""}
        </Typography>
        <Pagination count={pages} page={page} onChange={(_, p) => setPage(p)} disabled={loading} />
      </Stack>

      <SnapshotDialog
        snapshot={open}
        onClose={() => setOpen(null)}
        onDeleted={() => {
          setOpen(null);
          setNonce((n) => n + 1);
        }}
      />
    </Stack>
  );
}
