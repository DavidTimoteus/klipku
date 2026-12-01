"""Entrypoint web lokal untuk container (single-user local only), dengan origin & cookie hardening."""

import ipaddress
import os
from pathlib import Path
import secrets
import shutil
from tempfile import mkdtemp
from urllib.parse import unquote, urlparse

# Pasang batas thread BLAS/OpenMP/OpenCV sedini mungkin sebelum NumPy/OpenCV/ONNX ter-import
import hardware_profile as hp

hp.apply_thread_env()
hp.apply_cv2_threads()

from fastapi import FastAPI, Header, HTTPException, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402
from starlette.middleware.trustedhost import TrustedHostMiddleware  # noqa: E402

os.environ["KLIPKU_WEB"] = "1"
if int((os.environ.get("WEB_CONCURRENCY") or "1").strip() or "1") > 1:
    raise RuntimeError(
        "Klipku mode web hanya mendukung 1 worker (WEB_CONCURRENCY=1 / --workers 1) "
        "karena token sesi dan antrean pipeline berjalan in-memory."
    )
os.environ["KLIPKU_TOKEN"] = secrets.token_urlsafe(32)

import config  # noqa: E402
import resource_manager  # noqa: E402
import server  # noqa: E402

WEB_SECRET = os.environ.get("KLIPKU_WEB_SECRET", "").strip()
ALLOW_REMOTE = os.environ.get("KLIPKU_WEB_ALLOW_REMOTE", "0") == "1"
ALLOW_DOCKER_BRIDGE = os.environ.get("KLIPKU_WEB_DOCKER_BRIDGE", "0") == "1"
BRIDGE_CIDRS_RAW = os.environ.get("KLIPKU_WEB_BRIDGE_CIDR", "172.16.0.0/12").strip()
LOOPBACK_CLIENTS = {"127.0.0.1", "::1", "localhost", "testclient"}

app = FastAPI(lifespan=server.app.router.lifespan_context, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
UPLOADS = config.DATA / "uploads"


def _parse_bridge_networks(raw: str) -> list:
    nets = []
    for part in (raw or "").split(","):
        s = part.strip()
        if not s:
            continue
        try:
            nets.append(ipaddress.ip_network(s, strict=False))
        except ValueError:
            continue
    return nets


def _is_allowed_client_ip(client_host: str, bridge_cidrs: str | None = None) -> bool:
    if not client_host or client_host in LOOPBACK_CLIENTS:
        return True
    if ALLOW_REMOTE:
        return True
    if ALLOW_DOCKER_BRIDGE:
        try:
            ip = ipaddress.ip_address(client_host)
            if ip.is_loopback:
                return True
            nets = _parse_bridge_networks(BRIDGE_CIDRS_RAW if bridge_cidrs is None else bridge_cidrs)
            return any(ip in net for net in nets)
        except ValueError:
            return False
    return False


def _is_same_origin_local(request: Request) -> bool:
    sec_site = (request.headers.get("sec-fetch-site") or "").lower()
    if sec_site and sec_site not in ("same-origin", "none"):
        return False
    origin = (request.headers.get("origin") or "").strip()
    if origin:
        host = (urlparse(origin).hostname or "").lower()
        if host not in ("127.0.0.1", "localhost", "::1"):
            return False
    client_host = (request.client.host if request.client else "") or ""
    if not _is_allowed_client_ip(client_host):
        return False
    return True


@app.get("/livez")
def livez():
    """Healthcheck ringan untuk Docker/systemd (tanpa auth, tanpa spawn subprocess)."""
    prof = hp.current()
    return {
        "ok": True,
        "profile": prof["name"],
        "cpus": prof["cpus"],
        "visible_cpus": prof["visible_cpus"],
        "cpu_source": prof["cpu_source"],
        "threads": prof["threads"],
        "ram_available_mb": prof["ram_available_mb"],
        "ram_source": prof["ram_source"],
    }


def _check_web_secret(request: Request):
    if not WEB_SECRET:
        return
    got = request.headers.get("x-klipku-access") or request.query_params.get("access") or ""
    if not secrets.compare_digest(got.encode(), WEB_SECRET.encode()):
        raise HTTPException(403, "Akses web lokal ditolak (access secret diperlukan).")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/web-info")
def web_info(request: Request):
    if not _is_same_origin_local(request):
        raise HTTPException(403, "Endpoint /web-info hanya mengizinkan permintaan same-origin lokal.")
    _check_web_secret(request)
    resp = JSONResponse(
        {"url": "/api", "token": config.TOKEN, "mode": "web-local"},
        headers={"Cache-Control": "no-store"},
    )
    resp.set_cookie(
        key="klipku_session",
        value=config.TOKEN,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return resp


def _ensure_upload_disk_space(request: Request, kind: str):
    UPLOADS.mkdir(exist_ok=True)
    try:
        clen_mb = int(request.headers.get("content-length") or 0) // (1024 * 1024)
    except ValueError:
        clen_mb = 0
    min_free_mb = (5120 + clen_mb) if kind == "video" else (256 + clen_mb)
    try:
        resource_manager.require_disk_space(UPLOADS, min_free_mb, f"Unggahan {kind}")
    except RuntimeError as exc:
        raise HTTPException(507, str(exc)) from None


@app.post("/api/web-upload/{kind}")
async def upload(
    kind: str,
    request: Request,
    filename: str,
    x_klipku_token: str = Header(default=""),
    x_klipku_session: str = Header(default=""),
):
    cookie_tok = request.cookies.get("klipku_session") or ""
    tok = x_klipku_token or cookie_tok
    if not secrets.compare_digest(tok.encode(), config.TOKEN.encode()):
        raise HTTPException(401, "token salah")
    filename = Path(filename.replace("\\", "/")).name
    formats = {
        "video": {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"},
        "logo": {".png", ".jpg", ".jpeg", ".webp"},
    }
    if Path(filename).suffix.lower() not in formats.get(kind, set()):
        raise HTTPException(400, "Format file belum didukung")
    if kind == "video":
        try:
            options = server.SessionIn.model_validate_json(unquote(x_klipku_session))
        except ValidationError as exc:
            raise HTTPException(400, "Pengaturan klip tidak valid") from exc

    _ensure_upload_disk_space(request, kind)
    directory = Path(mkdtemp(prefix="upload-", dir=UPLOADS))
    source = directory / filename[-160:]
    keep = False
    try:
        size = 0
        limit = 4 * 1024**3 if kind == "video" else 20 * 1024**2
        with source.open("wb") as target:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "File melebihi batas unggahan")
                target.write(chunk)
        if not size:
            raise HTTPException(400, "File kosong")
        if kind == "logo":
            return await run_in_threadpool(server.put_watermark_image, server.PathIn(path=str(source)))
        options.file_path = str(source)
        options.url = None
        result = await run_in_threadpool(server.create_session, options)
        keep = True
        return result
    finally:
        if not keep:
            shutil.rmtree(directory)


app.mount("/api", server.app)
app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "ui", html=True))
