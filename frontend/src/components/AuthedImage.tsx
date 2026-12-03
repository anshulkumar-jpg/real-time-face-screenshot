import Box from "@mui/material/Box";
import Skeleton from "@mui/material/Skeleton";
import ImageNotSupportedIcon from "@mui/icons-material/ImageNotSupported";
import { useAuthedImage } from "../hooks/useAuthedImage";

interface Props {
  path: string | null | undefined;
  alt: string;
  height?: number | string;
  fit?: "cover" | "contain";
}

export function AuthedImage({ path, alt, height = 180, fit = "cover" }: Props) {
  const { src, error, loading } = useAuthedImage(path);
  if (loading) return <Skeleton variant="rectangular" height={height} />;
  if (error || !src)
    return (
      <Box sx={{ height, display: "grid", placeItems: "center", bgcolor: "action.hover", color: "text.disabled" }}>
        <ImageNotSupportedIcon />
      </Box>
    );
  return (
    <Box
      component="img"
      src={src}
      alt={alt}
      sx={{ width: "100%", height, objectFit: fit, display: "block", bgcolor: "#111" }}
    />
  );
}
