import { useEffect, useState } from "react";
import { fetchBlob } from "../services/api";

/** Loads a protected image with the bearer token and returns an object URL (revoked on unmount). */
export function useAuthedImage(path: string | null | undefined) {
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!path) return;
    let alive = true;
    let url: string | null = null;
    setSrc(null);
    setError(false);
    fetchBlob(path)
      .then((b) => {
        if (!alive) return;
        url = URL.createObjectURL(b);
        setSrc(url);
      })
      .catch(() => alive && setError(true));
    return () => {
      alive = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [path]);

  return { src, error, loading: !!path && !src && !error };
}
