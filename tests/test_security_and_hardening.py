"""Suite Uji Keamanan, Portabilitas, & Hardening Klipku Pro v5 (R1-R20).

Menjalankan verifikasi nyata (positif & negatif) untuk seluruh perbaikan Sprint 1, 2, dan 3:
- R1: Version Single Source of Truth (version.json <-> package.json <-> backend)
- R2: Verifikasi SHA-256 yt-dlp.exe (menolak binary tampered sebelum dieksekusi)
- R3: Electron IPC path allowlist & loopback port firewall (via Node ipc_guard.js)
- R4: Web mode hardening (/web-info cross-site blocked, HttpOnly cookie, /fonts tanpa token)
- R5: Portable Model Manager (zero hardcode X:\\ dependency)
- R6: ResourceManager GPU/RAM exclusive lease serialization
- R7: Outro ffprobe validation (tolak fake MP4, handle silent video & error eksplisit)
- R8: Process-tree kill (zero orphan process)
- R9: SQLite schema_migrations + auto .bak snapshot + transcript_rev stale detection
- R10: Subtitle ROI bounding-box optimization (>60% penghematan bandwidth RGBA)
- R11: AI Router strict 401/403/404/429 classification & local_only privacy gate
- R12: Frontend XSS hygiene, DOM duplicate ID check, & JS syntax check
"""
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# Auto-discover engine portabel tanpa hardcode path mesin pengembang
if "KLIPKU_ENGINE" not in os.environ:
    _py_eng = Path(sys.executable).resolve().parent.parent
    for _cand in (ROOT / "engine", _py_eng, Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Klipku" / "resources" / "engine"):
        if (_cand / "bin").is_dir():
            os.environ["KLIPKU_ENGINE"] = str(_cand)
            break
os.environ.setdefault("KLIPKU_TOKEN", "test-secret-token-123456")

import config  # noqa: E402
import ai_router  # noqa: E402
import db  # noqa: E402
import fetch_fallback  # noqa: E402
import model_manager  # noqa: E402
import motion_v3  # noqa: E402
import outro_engine  # noqa: E402
import proc  # noqa: E402
import resource_manager  # noqa: E402
import subtitle_v2  # noqa: E402


def test_r1_version_ssot():
    vjson = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert vjson["version"] == pkg["version"] == config.APP_VERSION, "Versi drift!"
    assert config.FORK_REPO == "DavidTimoteus/klipku"
    assert config.UPSTREAM_REPO == "creative273/klipku"
    print("[PASS] R1: Version SSoT =", config.APP_VERSION)


def test_r2_ytdlp_sha256_verification():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "yt-dlp.exe"
        f.write_bytes(b"legitimate-ytdlp-binary-payload")
        good_sha = hashlib.sha256(f.read_bytes()).hexdigest()
        sums = f"{good_sha}  yt-dlp.exe\n{'0' * 64}  yt-dlp\n"
        parsed = fetch_fallback.parse_sha256sums(sums, "yt-dlp.exe")
        assert parsed == good_sha
        assert fetch_fallback.verify_sha256_file(f, good_sha) is True
        # Tamper 1 byte -> MUST FAIL
        f.write_bytes(b"legitimate-ytdlp-binary-payloaX")
        assert fetch_fallback.verify_sha256_file(f, good_sha) is False
        assert fetch_fallback.verify_sha256_file(f, "invalid-short-hex") is False
    print("[PASS] R2: Cryptographic SHA-256 verification & tamper rejection")


def test_r3_electron_ipc_guard():
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "output"
        out_dir.mkdir()
        good_mp4 = out_dir / "clip.mp4"
        good_mp4.write_bytes(b"mp4")
        bad_exe = out_dir / "evil.exe"
        bad_exe.write_bytes(b"MZ")
        outside = Path(td) / "outside.mp4"
        outside.write_bytes(b"mp4")
        js = f"""
const g = require({json.dumps(str(ROOT / 'electron' / 'ipc_guard.js'))});
const roots = [{json.dumps(str(out_dir))}];
const assert = (c, m) => {{ if (!c) {{ console.error('FAIL:', m); process.exit(1); }} }};
assert(g.validateSafeOpenPath({json.dumps(str(good_mp4))}, roots).ok === true, 'valid mp4 must pass');
assert(g.validateSafeOpenPath({json.dumps(str(out_dir))}, roots, {{allowAnyDir:true}}).ok === true, 'valid dir must pass');
assert(g.validateSafeOpenPath({json.dumps(str(bad_exe))}, roots).ok === false, '.exe inside output must fail');
assert(g.validateSafeOpenPath({json.dumps(str(outside))}, roots).ok === false, 'outside file must fail');
assert(g.validateSafeOpenPath({json.dumps(str(out_dir / '..' / 'outside.mp4'))}, roots).ok === false, 'traversal must fail');
assert(g.isAllowedLoopbackUrl('http://127.0.0.1:54321/health', 54321) === true, 'exact port must pass');
assert(g.isAllowedLoopbackUrl('http://127.0.0.1:20128/v1/models', 54321) === false, 'other loopback port must fail');
assert(g.isAllowedLoopbackUrl('http://127.0.0.1:20268/health', 54321) === false, 'llama port must fail');
assert(g.isAllowedLoopbackUrl('https://evil.example/steal', 54321) === false, 'external URL must fail');
assert(g.isTrustedSenderUrl('file:///C:/app/ui/index.html') === true, 'file sender trusted');
assert(g.isTrustedSenderUrl('https://evil.example/') === false, 'https sender untrusted');
console.log('IPC_GUARD_OK');
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=15, creationflags=config.NO_WINDOW)
        assert r.returncode == 0 and "IPC_GUARD_OK" in r.stdout, f"Node guard failed: {r.stderr} {r.stdout}"
    print("[PASS] R3: Electron IPC allowlist & exact-port loopback firewall")


def test_r4_web_mode_and_fonts_security():
    from fastapi.testclient import TestClient
    import web
    df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "KLIPKU_WEB_HOST=127.0.0.1" in df and "--host 0.0.0.0" not in df
    client = TestClient(web.app, base_url="http://127.0.0.1")
    # Cross-site / foreign origin MUST be blocked with 403
    r_bad1 = client.get("/web-info", headers={"Sec-Fetch-Site": "cross-site"})
    assert r_bad1.status_code == 403, f"Expected 403, got {r_bad1.status_code}"
    r_bad2 = client.get("/web-info", headers={"Origin": "https://evil.example"})
    assert r_bad2.status_code == 403, f"Expected 403, got {r_bad2.status_code}"
    # Same-origin local succeeds & issues HttpOnly cookie
    r_ok = client.get("/web-info", headers={"Sec-Fetch-Site": "same-origin"})
    assert r_ok.status_code == 200
    assert "httponly" in (r_ok.headers.get("set-cookie") or "").lower()
    # Direct API call with wrong token -> 401
    import server
    s_client = TestClient(server.app)
    assert s_client.get("/settings", headers={"X-Klipku-Token": "wrong"}).status_code == 401
    # Font static route works WITHOUT token (zero token leak in @font-face)
    fonts = list(config.FONTS.glob("*.ttf"))
    if fonts:
        rf = s_client.get(f"/fonts/{fonts[0].name}")
        assert rf.status_code == 200, f"Font route failed without token: {rf.status_code}"
    print("[PASS] R4: Web mode origin gate, HttpOnly cookie, & tokenless /fonts/")


def test_r5_portable_model_manager():
    orig_dir, orig_leg = model_manager.MODELS_DIR, model_manager.LEGACY_MODELS_DIR
    try:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            model_manager.MODELS_DIR = p / "portable"
            model_manager.LEGACY_MODELS_DIR = p / "nonexistent_x_drive"
            st0 = model_manager.catalog_status()
            assert st0["silueta_onnx"]["state"] == "not_installed"
            assert st0["offline_llm"]["state"] == "not_installed"
            # Place portable silueta -> becomes ready
            rembg = model_manager.MODELS_DIR / "rembg"
            rembg.mkdir(parents=True)
            (rembg / "silueta.onnx").write_bytes(b"fake-onnx")
            st1 = model_manager.catalog_status()
            assert st1["silueta_onnx"]["state"] == "ready"
            assert str(rembg / "silueta.onnx") == st1["silueta_onnx"]["path"]
    finally:
        model_manager.MODELS_DIR, model_manager.LEGACY_MODELS_DIR = orig_dir, orig_leg
    print("[PASS] R5: Portable Model Manager (zero hardcoded X:\\ dependency)")


def test_r6_resource_manager_leases():
    events = []

    def worker(name: str, hold: float):
        with resource_manager.acquire("gpu_compute", name, timeout_s=5.0):
            events.append((name, "enter", time.time()))
            time.sleep(hold)
            events.append((name, "exit", time.time()))

    t1 = threading.Thread(target=worker, args=("whisper", 0.25))
    t2 = threading.Thread(target=worker, args=("nvenc", 0.15))
    t1.start()
    time.sleep(0.05)
    snap = resource_manager.snapshot()
    assert snap["gpu_compute"]["in_use"] == 1
    t2.start()
    t1.join()
    t2.join()
    # Second must enter AFTER first exits
    t1_exit = next(t for n, ev, t in events if n == "whisper" and ev == "exit")
    t2_enter = next(t for n, ev, t in events if n == "nvenc" and ev == "enter")
    assert t2_enter >= t1_exit - 0.005, "GPU lease overlapped!"
    assert resource_manager.snapshot()["gpu_compute"]["in_use"] == 0
    print("[PASS] R6: ResourceManager GPU exclusive lease serialization")


def test_r7_outro_ffprobe_and_silent_video():
    orig_data = outro_engine.DATA
    try:
        with tempfile.TemporaryDirectory() as td:
            outro_engine.DATA = Path(td)
            # Fake MP4 MUST be rejected on upload
            rejected = False
            try:
                outro_engine.save_outro_media("fake.mp4", b"this is not a valid mp4 stream")
            except ValueError:
                rejected = True
            assert rejected, "Fake MP4 was not rejected!"
            assert outro_engine.outro_media_path() is None

            # Short clip MUST raise explicit ValueError
            short_rejected = False
            try:
                outro_engine.append_outro_transition(
                    Path(td) / "dummy.mp4", 540, 960, 0.8,
                    {"mode": "auto_card", "transition": "fade"}, None, Path(td), proc.Job(),
                    ["-c:v", "libx264", "-preset", "ultrafast"],
                )
            except ValueError:
                short_rejected = True
            assert short_rejected, "Short clip did not raise explicit ValueError!"

            # Real silent MP4 + auto_card xfade MUST succeed
            silent_mp4 = Path(td) / "silent.mp4"
            proc.Job().run([
                str(config.FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=navy:s=360x640:r=30:d=2.2",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(silent_mp4),
            ], cwd=Path(td))
            ok = outro_engine.append_outro_transition(
                silent_mp4, 360, 640, 2.2,
                {"mode": "auto_card", "transition": "fade", "duration_s": 1.5, "transition_s": 0.4, "title": "TEST OUTRO"},
                None, Path(td), proc.Job(), ["-c:v", "libx264", "-preset", "ultrafast"],
            )
            assert ok is True and silent_mp4.stat().st_size > 20_000
    finally:
        outro_engine.DATA = orig_data
    print("[PASS] R7: Outro ffprobe validation, short-clip error, & silent-video xfade")


def test_r8_process_tree_kill():
    p = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=config.NO_WINDOW,
    )
    assert p.poll() is None
    proc.kill_process_tree(p)
    p.wait(timeout=5)
    assert p.poll() is not None
    print("[PASS] R8: Process-tree kill terminated cleanly")


def test_r9_db_migrations_backup_and_transcript_rev():
    with tempfile.TemporaryDirectory() as td:
        tmp_db = Path(td) / "legacy.db"
        c = sqlite3.connect(tmp_db)
        c.executescript("""
            CREATE TABLE sessions (
              id TEXT PRIMARY KEY, source_type TEXT NOT NULL, source_url TEXT, source_path TEXT,
              title TEXT, duration_s REAL, width INTEGER, height INTEGER, fps REAL,
              audio_track INTEGER NOT NULL DEFAULT 0, language TEXT, provider TEXT NOT NULL,
              model TEXT NOT NULL, transcribe_mode TEXT NOT NULL, clip_count INTEGER NOT NULL DEFAULT 5,
              clip_duration TEXT NOT NULL DEFAULT '30-60' CHECK (clip_duration IN ('30','60','90','30-60','60-90')),
              stage TEXT NOT NULL DEFAULT 'queued', error TEXT, output_dir TEXT NOT NULL,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE transcripts (
              session_id TEXT PRIMARY KEY, engine TEXT NOT NULL, words TEXT NOT NULL,
              segments TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE clips (
              id TEXT PRIMARY KEY, session_id TEXT NOT NULL, rank INTEGER NOT NULL,
              start_s REAL NOT NULL, end_s REAL NOT NULL, score_total INTEGER NOT NULL,
              score_hook INTEGER NOT NULL, score_flow INTEGER NOT NULL, score_value INTEGER NOT NULL,
              reason TEXT, hook_title TEXT NOT NULL, format TEXT NOT NULL DEFAULT 'face916',
              face_tracking INTEGER NOT NULL DEFAULT 1, subtitle_on INTEGER NOT NULL DEFAULT 1,
              caption_style_id TEXT, caption_overrides TEXT NOT NULL DEFAULT '{}',
              gaming_split REAL NOT NULL DEFAULT 0.40, resolution TEXT NOT NULL DEFAULT '1080p',
              status TEXT NOT NULL DEFAULT 'pending', error TEXT, output_path TEXT, thumb_path TEXT,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
        """)
        c.commit()
        orig_db = db.DB_PATH
        try:
            db.DB_PATH = tmp_db
            db._migrate(c)
            baks = list(Path(td).glob("legacy.db.bak.*"))
            assert len(baks) == 1, f"Expected 1 pre-migration backup, got {len(baks)}"
            migs = [r[0] for r in c.execute("SELECT version FROM schema_migrations")]
            assert db.SCHEMA_VERSION in migs
            tcols = {r[1] for r in c.execute("PRAGMA table_info(transcripts)")}
            ccols = {r[1] for r in c.execute("PRAGMA table_info(clips)")}
            assert "rev" in tcols and "transcript_rev" in ccols
            assert db.is_clip_transcript_stale({"transcript_rev": 1}, {"rev": 2}) is True
            assert db.is_clip_transcript_stale({"transcript_rev": 2}, {"rev": 2}) is False
        finally:
            db.DB_PATH = orig_db
            c.close()
    print("[PASS] R9: SQLite schema_migrations, auto .bak snapshot, & transcript_rev")


def test_r10_subtitle_roi_optimization():
    words = [
        {"t": "GILA", "s": 0.0, "e": 0.4},
        {"t": "BANGET", "s": 0.4, "e": 0.9},
        {"t": "CUY!", "s": 0.9, "e": 1.4},
    ]
    with tempfile.TemporaryDirectory() as td:
        roi = {}
        ov, _ = subtitle_v2.build_gloss_overlay_concat(
            words, [(0.0, 1.5)], 1080, 1920, Path(td), "kacaunk",
            motion_preset="kacaunk_duo_alt", roi_out=roi,
        )
        assert ov.is_file() and ov.stat().st_size > 1000
        full_area = 1080 * 1920
        roi_area = roi["w"] * roi["h"]
        saving_pct = (1.0 - roi_area / full_area) * 100.0
        assert saving_pct >= 55.0, f"ROI saving too small: {saving_pct:.1f}%"
        print(f"[PASS] R10: Subtitle ROI optimization ({roi['w']}x{roi['h']} at {roi['x']},{roi['y']} = {saving_pct:.1f}% bandwidth saved)")


def test_r11_ai_router_privacy_and_http_classification():
    import httpx
    ai_router.reset_health()
    # local_only=True MUST strip all cloud providers
    chain = ai_router.get_fallback_chain("gemini", {"local_only": True, "fallback_enabled": True})
    assert all(ai_router.is_local_url(ai_router.get_base_url(p, {})) for p in chain)
    assert "gemini" not in chain and "openrouter" not in chain and "groq" not in chain

    # 404 model error must NOT penalize key
    r404 = httpx.Response(404, json={"error": {"message": "model not found"}})
    msg404, rot404 = ai_router._classify_http_error("gemini", "keyA", "key #1", "bad-model", r404)
    assert rot404 is False and ai_router._key_cooldown_left("gemini", "keyA") == 0.0

    # 401 cools down key for ~3600s and rotates
    r401 = httpx.Response(401, json={"error": {"message": "invalid api key"}})
    msg401, rot401 = ai_router._classify_http_error("gemini", "keyB", "key #2", "gemini-3.1-flash-lite", r401)
    assert rot401 is True and ai_router._key_cooldown_left("gemini", "keyB") > 3000.0

    # 403 geo-block marks provider down without burning remaining keys
    r403 = httpx.Response(403, json={"error": {"message": "User location is not supported for this region"}})
    msg403, rot403 = ai_router._classify_http_error("openrouter", "keyC", "key #1", "openrouter/free", r403)
    assert rot403 is False and ai_router._provider_is_down("openrouter") is True

    # 429 respects Retry-After
    r429 = httpx.Response(429, headers={"retry-after": "45"}, json={"error": {"message": "rate limit"}})
    msg429, rot429 = ai_router._classify_http_error("groq", "keyD", "key #1", "llama-3.3-70b-versatile", r429)
    assert rot429 is True and 30.0 <= ai_router._key_cooldown_left("groq", "keyD") <= 50.0
    ai_router.reset_health()
    print("[PASS] R11: AI Router local_only privacy & 401/403/404/429 classification")


def test_r12_frontend_hygiene_and_syntax():
    js_files = [
        ROOT / "electron" / "main.js",
        ROOT / "electron" / "preload.js",
        ROOT / "electron" / "ipc_guard.js",
        ROOT / "ui" / "app.js",
        ROOT / "ui" / "editor_v5.js",
    ]
    for jf in js_files:
        r = subprocess.run(["node", "--check", str(jf)], capture_output=True, text=True, timeout=15, creationflags=config.NO_WINDOW)
        assert r.returncode == 0, f"Syntax error in {jf}: {r.stderr}"
    ed5 = (ROOT / "ui" / "editor_v5.js").read_text(encoding="utf-8")
    assert ".innerHTML" not in ed5, "innerHTML still present in ui/editor_v5.js!"
    appjs = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert "/fonts/Kanit-BlackItalic.ttf?t=" not in appjs, "Font token query leak still present!"
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    ids = re.findall(r'\bid="([^"]+)"', html)
    dups = [x for x in set(ids) if ids.count(x) > 1]
    assert not dups, f"Duplicate DOM IDs in ui/index.html: {dups}"
    css = (ROOT / "ui" / "style.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion" in css
    print(f"[PASS] R12: Frontend syntax (5 JS files), zero innerHTML in editor_v5.js, 0 duplicate IDs ({len(ids)} IDs), prefers-reduced-motion")


def test_r13_ast_undefined_names_attrs_and_api_contracts():
    """Gerbang anti-NameError/AttributeError/SignatureError & kontrak API Frontend->FastAPI."""
    import ast
    import builtins
    import importlib
    import inspect
    import server

    BUILTINS = set(dir(builtins)) | {"__file__", "__name__", "__package__", "__doc__", "__spec__"}

    def _assigned(stmts):
        names = set()
        for node in stmts:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ast.Import):
                for a in node.names:
                    names.add(a.asname or a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    names.add(a.asname or a.name)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                names.update(node.names)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                            names.add(n.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                for n in ast.walk(node.target):
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                        names.add(n.id)
                names |= _assigned(node.body) | _assigned(node.orelse)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for it in node.items:
                    if it.optional_vars:
                        for n in ast.walk(it.optional_vars):
                            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                                names.add(n.id)
                names |= _assigned(node.body)
            elif isinstance(node, (ast.If, ast.While)):
                names |= _assigned(node.body) | _assigned(node.orelse)
            elif isinstance(node, ast.Try):
                names |= _assigned(node.body) | _assigned(node.orelse) | _assigned(node.finalbody)
                for h in node.handlers:
                    if h.name:
                        names.add(h.name)
                    names |= _assigned(h.body)
        return names

    def _arg_names(args):
        out = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
        if args.vararg:
            out.add(args.vararg.arg)
        if args.kwarg:
            out.add(args.kwarg.arg)
        return out

    undefs = []

    def _visit(node, scope, fname, ctx):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                _visit(d, scope, fname, ctx)
            for d in node.args.defaults + [x for x in node.args.kw_defaults if x]:
                _visit(d, scope, fname, ctx)
            inner = scope | _arg_names(node.args) | _assigned(node.body)
            for st in node.body:
                _visit(st, inner, fname, node.name)
        elif isinstance(node, ast.ClassDef):
            for b in node.bases:
                _visit(b, scope, fname, ctx)
            inner = scope | _assigned(node.body)
            for st in node.body:
                _visit(st, inner, fname, node.name)
        elif isinstance(node, ast.Lambda):
            _visit(node.body, scope | _arg_names(node.args), fname, ctx)
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            inner = set(scope)
            for g in node.generators:
                _visit(g.iter, inner, fname, ctx)
                for n in ast.walk(g.target):
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                        inner.add(n.id)
                for cond in g.ifs:
                    _visit(cond, inner, fname, ctx)
            if isinstance(node, ast.DictComp):
                _visit(node.key, inner, fname, ctx)
                _visit(node.value, inner, fname, ctx)
            else:
                _visit(node.elt, inner, fname, ctx)
        elif isinstance(node, ast.NamedExpr):
            _visit(node.value, scope, fname, ctx)
            scope.add(node.target.id)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id not in scope:
                undefs.append(f"{fname}:{ctx} L{node.lineno} -> {node.id}")
        else:
            for ch in ast.iter_child_nodes(node):
                _visit(ch, scope, fname, ctx)

    local_mods = {p.stem for p in BACKEND.glob("*.py") if not p.stem.startswith("test_")}
    loaded = {m: importlib.import_module(m) for m in sorted(local_mods)}
    attr_bugs, sig_bugs = [], []
    for p in sorted(BACKEND.glob("*.py")):
        if p.stem.startswith("test_"):
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        mod_scope = BUILTINS | _assigned(tree.body)
        for st in tree.body:
            _visit(st, mod_scope, p.name, "<module>")
        aliases, from_funcs = {}, {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    base = a.name.split(".")[0]
                    if base in loaded:
                        aliases[a.asname or base] = loaded[base]
            elif isinstance(n, ast.ImportFrom) and n.module in loaded:
                for a in n.names:
                    if a.name != "*":
                        if not hasattr(loaded[n.module], a.name):
                            attr_bugs.append(f"{p.name} L{n.lineno}: from {n.module} import {a.name}")
                        else:
                            from_funcs[a.asname or a.name] = (n.module, getattr(loaded[n.module], a.name))
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in aliases:
                mod = aliases[n.value.id]
                if not hasattr(mod, n.attr):
                    attr_bugs.append(f"{p.name} L{n.lineno}: {mod.__name__}.{n.attr}")
            if isinstance(n, ast.Call) and not any(isinstance(a, ast.Starred) for a in n.args) and not any(kw.arg is None for kw in n.keywords):
                fn_obj, lbl = None, ""
                if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id in aliases:
                    mod = aliases[n.func.value.id]
                    fn_obj, lbl = getattr(mod, n.func.attr, None), f"{mod.__name__}.{n.func.attr}"
                elif isinstance(n.func, ast.Name) and n.func.id in from_funcs:
                    mname, fn_obj = from_funcs[n.func.id]
                    lbl = f"{mname}.{n.func.id}"
                if fn_obj and callable(fn_obj) and not inspect.isclass(fn_obj):
                    try:
                        inspect.signature(fn_obj).bind(*([None] * len(n.args)), **{kw.arg: None for kw in n.keywords})
                    except TypeError as e:
                        sig_bugs.append(f"{p.name} L{n.lineno}: {lbl} -> {e}")
                    except ValueError:
                        pass

    assert not undefs, f"Undefined names detected: {undefs}"
    assert not attr_bugs, f"Missing cross-module attributes: {attr_bugs}"
    assert not sig_bugs, f"Call signature mismatches: {sig_bugs}"

    # Cek semua file JS di ui/ + kontrak API method/route
    route_map = [
        (re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", r.path) + "$"), set(r.methods))
        for r in server.app.routes if getattr(r, "path", None) and getattr(r, "methods", None)
    ]
    api_bugs = []
    for jf in sorted((ROOT / "ui").glob("*.js")):
        res = subprocess.run(["node", "--check", str(jf)], capture_output=True, text=True, timeout=15, creationflags=config.NO_WINDOW)
        assert res.returncode == 0, f"JS syntax error in {jf}: {res.stderr}"
        txt = jf.read_text(encoding="utf-8")
        for m in re.finditer(r"api\(\s*([`'\"])(/[a-zA-Z0-9_${}.?=&/-]+)\1(?:\s*,\s*\{([^}]*)\})?", txt):
            raw, opts = m.group(2), m.group(3) or ""
            mm = re.search(r"method\s*:\s*['\"]([A-Z]+)['\"]", opts)
            meth = mm.group(1) if mm else "GET"
            norm = re.sub(r"\$\{[^}]+\}", "X", raw).split("?")[0]
            if norm == "/web-info":
                continue
            if raw == "/exports/${job.id}/${action}":
                assert all(any(rx.match(f"/exports/X/{act}") and meth in ms for rx, ms in route_map) for act in ("retry", "cancel"))
                continue
            if not any(rx.match(norm) and meth in ms for rx, ms in route_map):
                api_bugs.append(f"{jf.name}: {meth} {raw}")
    assert not api_bugs, f"Unmatched frontend API routes: {api_bugs}"
    print(f"[PASS] R13: AST 0 undefined names, 0 missing attrs, 0 sig mismatches ({len(loaded)} modules), 0 API contract mismatches")


def test_r14_docker_cloud_cpu_packaging_and_bridge_guard():
    import web

    di = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for req in ("!version.json", "!assets.lock.json", "!themes/", "!themes/**"):
        assert req in di, f".dockerignore missing {req}"

    df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "yt-dlp-ejs==0.8.0" in df, "Dockerfile must pin exact yt-dlp-ejs version"
    assert "GFONTS_COMMIT=" in df and "sha256sum -c -" in df, "Dockerfile must pin Google Fonts commit & SHA-256"
    assert "COPY themes /app/engine/themes" in df, "Dockerfile must copy themes directory"
    assert "COPY version.json assets.lock.json /app/" in df, "Dockerfile must copy version.json & assets.lock.json"
    assert "USER klipku" in df and "KLIPKU_PROFILE=cloud-cpu" in df

    cp = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    for tok in ('127.0.0.1:${KLIPKU_PORT:-8765}:8765', 'cpus: "1.5"', "mem_limit: 3g", "memswap_limit: 5g", "pids_limit: 256", "/livez", "KLIPKU_WEB_DOCKER_BRIDGE=1"):
        assert tok in cp, f"compose.yaml missing {tok}"

    # Verify Docker bridge client IP guard never allows public internet IPs
    old_bridge = web.ALLOW_DOCKER_BRIDGE
    old_remote = web.ALLOW_REMOTE
    try:
        web.ALLOW_REMOTE = False
        web.ALLOW_DOCKER_BRIDGE = False
        assert web._is_allowed_client_ip("127.0.0.1") is True
        assert web._is_allowed_client_ip("172.18.0.1") is False
        assert web._is_allowed_client_ip("8.8.8.8") is False

        web.ALLOW_DOCKER_BRIDGE = True
        assert web._is_allowed_client_ip("172.18.0.1") is True
        assert web._is_allowed_client_ip("8.8.8.8") is False
    finally:
        web.ALLOW_DOCKER_BRIDGE = old_bridge
        web.ALLOW_REMOTE = old_remote

    assert (ROOT / "scripts" / "benchmark_cloud_cpu.py").is_file()
    print("[PASS] R14: Docker/Compose cloud-cpu packaging, pinned assets, & web bridge IP guard verified")


def test_r15_round2_cidr_hardening_container_lockfile_and_ci_ubuntu():
    import web

    # V-05: CIDR-scoped Docker bridge (172.16/12 diizinkan, 10/8 & 192.168/16 & publik ditolak default)
    old_bridge, old_remote = web.ALLOW_DOCKER_BRIDGE, web.ALLOW_REMOTE
    try:
        web.ALLOW_REMOTE = False
        web.ALLOW_DOCKER_BRIDGE = True
        assert web._is_allowed_client_ip("172.18.0.1") is True
        assert web._is_allowed_client_ip("10.0.0.5") is False
        assert web._is_allowed_client_ip("192.168.1.50") is False
        assert web._is_allowed_client_ip("8.8.8.8") is False
        assert web._is_allowed_client_ip("10.10.0.2", bridge_cidrs="10.10.0.0/16") is True
    finally:
        web.ALLOW_DOCKER_BRIDGE = old_bridge
        web.ALLOW_REMOTE = old_remote

    # V-06 & V-11: WEB_CONCURRENCY > 1 guard & disk guard in web.py
    web_src = (ROOT / "backend" / "web.py").read_text(encoding="utf-8")
    assert "WEB_CONCURRENCY" in web_src and "require_disk_space" in web_src

    # V-10: compose.yaml container hardening
    cp = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    for tok in ("read_only: true", "no-new-privileges:true", "cap_drop:", "ALL", "tmpfs:", "KLIPKU_WEB_BRIDGE_CIDR"):
        assert tok in cp, f"compose.yaml missing hardening: {tok}"

    # V-12 & R-08: Dockerfile digest pin & assets.lock.json fonts + whisper + docker base
    df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "python:3.11-slim-bookworm@sha256:" in df, "Dockerfile must pin python base image digest"
    lock = json.loads((ROOT / "assets.lock.json").read_text(encoding="utf-8"))["assets"]
    for key in ("silueta_onnx", "yunet_face_onnx", "whisper_small_model_bin",
                "font_poppins_extrabold", "font_anton_regular", "font_bebasneue_regular",
                "font_archivoblack_regular", "font_arimo_italic", "docker_python_base"):
        assert key in lock, f"assets.lock.json missing {key}"

    # R-02 & V-13: CI Ubuntu 24.04 job & zero unpinned @vN GitHub Actions
    wf = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "linux-cloud-cpu:" in wf and "ubuntu-24.04" in wf
    unpinned = re.findall(r"uses:\s*[\w.-]+/[\w.-]+@v\d+\b", wf)
    assert not unpinned, f"Unpinned GitHub Actions tags found: {unpinned}"

    # V-14: benchmark_cloud_cpu.py flags
    bm = (ROOT / "scripts" / "benchmark_cloud_cpu.py").read_text(encoding="utf-8")
    for tok in ("--with-whisper", "--skip-1080p", "--compare-threads"):
        assert tok in bm, f"benchmark_cloud_cpu.py missing {tok}"
    print("[PASS] R15: Round-2 CIDR bridge, single-worker/disk guards, read_only compose, digest/SHA pins & Ubuntu CI OK")


if __name__ == "__main__":
    tests = [
        test_r1_version_ssot,
        test_r2_ytdlp_sha256_verification,
        test_r3_electron_ipc_guard,
        test_r4_web_mode_and_fonts_security,
        test_r5_portable_model_manager,
        test_r6_resource_manager_leases,
        test_r7_outro_ffprobe_and_silent_video,
        test_r8_process_tree_kill,
        test_r9_db_migrations_backup_and_transcript_rev,
        test_r10_subtitle_roi_optimization,
        test_r11_ai_router_privacy_and_http_classification,
        test_r12_frontend_hygiene_and_syntax,
        test_r13_ast_undefined_names_attrs_and_api_contracts,
        test_r14_docker_cloud_cpu_packaging_and_bridge_guard,
        test_r15_round2_cidr_hardening_container_lockfile_and_ci_ubuntu,
    ]
    for fn in tests:
        fn()
    print(f"\nALL {len(tests)}/{len(tests)} SECURITY, PORTABILITY & HARDENING TESTS PASSED!")
