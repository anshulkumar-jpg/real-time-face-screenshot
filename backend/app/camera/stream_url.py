"""Turn whatever address a user pastes into the list of URLs worth trying.

Supported inputs (all handled by OpenCV's FFmpeg backend):

* ``rtsp://user:pass@host:554/stream1``           RTSP / RTSPS
* ``rtmp://host/live/camera1``                    RTMP / RTMPS
* ``http://host:8888/camera1/index.m3u8``         HLS
* ``http://host/video``  ``http://host/mjpg``     MJPEG / plain HTTP video
* ``http://host:8889/camera1/``                   MediaMTX WebRTC *page* (HTML, not a video). It is
                                                  expanded to the HLS and RTSP URLs of the same path.
"""
from __future__ import annotations

import posixpath
from urllib.parse import urlsplit, urlunsplit

NETWORK_SCHEMES = ("rtsp", "rtsps", "rtmp", "rtmps", "http", "https")
_VIDEO_EXT = (".m3u8", ".mpd", ".mp4", ".mkv", ".flv", ".ts", ".mjpg", ".mjpeg", ".avi", ".sdp", ".cgi", ".asf")
# MediaMTX defaults: WebRTC page 8889, HLS 8888, RTSP 8554, RTMP 1935.
_MEDIAMTX_PAGE_PORTS = (8889, 8888)


def _netloc(parts, port: int | None) -> str:
    """Rebuild host[:port] keeping any ``user:pass@`` part."""
    userinfo = ""
    if parts.username is not None:
        userinfo = parts.username + (f":{parts.password}" if parts.password is not None else "") + "@"
    host = parts.hostname or ""
    if ":" in host:  # IPv6
        host = f"[{host}]"
    return f"{userinfo}{host}" + (f":{port}" if port else "")


def candidates(url: str) -> list[str]:
    """URLs to try, in order. The address as given is always first."""
    url = url.strip()
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    out = [url]
    if scheme not in ("http", "https"):
        return out

    path = parts.path or "/"
    last = posixpath.basename(path.rstrip("/")) if path != "/" else ""
    has_video_ext = path.lower().endswith(_VIDEO_EXT)
    looks_like_page = not has_video_ext and (path.endswith("/") or "." not in last) and path != "/"
    mediamtx_page = parts.port in _MEDIAMTX_PAGE_PORTS and looks_like_page
    if not (mediamtx_page or (looks_like_page and path.endswith("/"))):
        return out  # e.g. http://host/video: just try it as MJPEG / HTTP video

    name = path.strip("/")
    host_hls = _netloc(parts, 8888 if mediamtx_page else parts.port)
    out.append(urlunsplit((scheme, host_hls, f"/{name}/index.m3u8", parts.query, "")))
    out.append(urlunsplit(("rtsp", _netloc(parts, 8554), f"/{name}", "", "")))
    return list(dict.fromkeys(out))
