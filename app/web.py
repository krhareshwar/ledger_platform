"""The browser application, served by the API from the same origin.

The files are tiny, so they are read once at startup and served from memory.
That avoids a disk read in a worker thread on every request, and only these exact
paths exist, so nothing else on disk can be requested. Restart to see edits.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, Request, Response

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}
ASSET_PREFIXES = ("/css/", "/js/", "/assets/")
# No inline or third-party scripts, styles or connections.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


@dataclass(frozen=True, slots=True)
class Asset:
    body: bytes
    media_type: str
    etag: str


def load_assets() -> dict[str, Asset]:
    assets = {}
    for file in sorted(FRONTEND_DIR.rglob("*")):
        if file.suffix not in MEDIA_TYPES:
            continue
        body = file.read_bytes()
        name = file.relative_to(FRONTEND_DIR).as_posix()
        url = "/" if name == "index.html" else f"/{name}"
        etag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
        assets[url] = Asset(body, MEDIA_TYPES[file.suffix], etag)
    return assets


def is_frontend_path(path: str) -> bool:
    return path == "/" or path.startswith(ASSET_PREFIXES)


def mount_frontend(app: FastAPI) -> None:
    assets = load_assets()

    async def serve(request: Request) -> Response:
        asset = assets[request.url.path]
        headers = {"ETag": asset.etag}
        if request.headers.get("if-none-match") == asset.etag:
            return Response(status_code=304, headers=headers)
        return Response(asset.body, media_type=asset.media_type, headers=headers)

    for url in assets:
        app.router.add_route(url, serve, methods=["GET", "HEAD"], name="static")
