from __future__ import annotations

import mimetypes
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

router = APIRouter()

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _iter_file(path: Path, start: int, length: int, chunk_size: int = 1024 * 1024):
    with path.open("rb") as handle:
        handle.seek(start)
        remaining = length
        while remaining > 0:
            chunk = handle.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _headers(path: Path, row: dict, *, content_length: int, status: int, extra: dict | None = None):
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    filename = path.name.replace('"', "")
    disposition = f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}"
    headers = {
        "Content-Type": content_type,
        "Content-Length": str(content_length),
        "Content-Disposition": disposition,
        "Accept-Ranges": "bytes",
        "Cache-Control": "public, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    }
    if row.get("sha256"):
        headers["ETag"] = f'"{row["sha256"][:32]}"'
        headers["X-Checksum-SHA256"] = row["sha256"]
    if extra:
        headers.update(extra)
    return headers


@router.api_route("/files/{release_id}", methods=["GET", "HEAD"])
async def serve_file(request: Request, release_id: int):
    store = request.app.state.store
    settings = request.app.state.settings
    row = store.get_release(release_id)
    if not row or row["status"] != "ready" or not row.get("local_path"):
        raise HTTPException(404, "Datei nicht im Mirror")
    data_dir = settings.data_dir.resolve()
    path = (data_dir / row["local_path"]).resolve()
    try:
        path.relative_to(data_dir)
    except ValueError:
        raise HTTPException(403, "Ungültiger Dateipfad") from None
    if not path.is_file():
        raise HTTPException(404, "Datei fehlt auf dem Datenträger")
    size = path.stat().st_size

    etag = f'"{row["sha256"][:32]}"' if row.get("sha256") else None
    if etag and request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})

    range_header = request.headers.get("range")
    if range_header:
        match = _RANGE_RE.fullmatch(range_header.strip())
        if not match:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
            )
        start_raw, end_raw = match.groups()
        if start_raw:
            start = int(start_raw)
            end = int(end_raw) if end_raw else size - 1
        else:
            suffix = int(end_raw or "0")
            if suffix <= 0:
                return Response(
                    status_code=416,
                    headers={"Content-Range": f"bytes */{size}"},
                )
            start = max(0, size - suffix)
            end = size - 1
        if start >= size or start > end:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
            )
        end = min(end, size - 1)
        length = end - start + 1
        headers = _headers(
            path,
            row,
            content_length=length,
            status=206,
            extra={"Content-Range": f"bytes {start}-{end}/{size}"},
        )
        if request.method == "HEAD":
            return Response(status_code=206, headers=headers)
        return StreamingResponse(
            _iter_file(path, start, length),
            status_code=206,
            headers=headers,
        )

    headers = _headers(path, row, content_length=size, status=200)
    if request.method == "HEAD":
        return Response(status_code=200, headers=headers)
    return StreamingResponse(_iter_file(path, 0, size), headers=headers)
