# Technical & UI/UX Design Document — Klipku Pro v5

Dokumen ini merinci arsitektur sistem, kontrak data, desain antarmuka (*Design System*), dan *deep module boundaries* pada **Klipku Pro v5**.

---

## 1. Arsitektur Sistem (High-Level Architecture)

```mermaid
flowchart LR
    UI["Electron Renderer UI\n(index.html + style.css + app.js + editor_v5.js)"]
    API["FastAPI Backend\n(server.py + db.py SQLite WAL)"]
    FETCH["Downloader 3-Lapis\n(fetch.py + fetch_fallback.py)"]
    TR["Transcription Engine\n(transcribe_fast.py + whisper_local.py CUDA)"]
    AI["AI Router 2-Level\n(ai_router.py + keys.py + offline_llm.py)"]
    REN["Video & Overlay Engine\n(render.py + motion_v3.py + subtitle_v2.py\n+ facecam_pip.py + vfx_polish.py + outro_engine.py)"]
    TH["Thumbnail Studio v3\n(thumbnail.py + thumbnail_cutout.py\n+ thumbnail_layouts.py + thumbnail_typography.py)"]

    UI <-->|REST + SSE| API
    API --> FETCH
    API --> TR
    API --> AI
    API --> REN
    API --> TH
    TH -.->|ONNX silueta| TH
    REN -.->|NVENC / x264 + xfade| OUT["MP4 + _thumbnail.png"]
```

---

## 2. Deep Modules & Seam Boundaries (`codebase-design`)

Setiap domain teknis dipisahkan menjadi modul independen berantarmuka ringkas (*small interface, deep implementation*) untuk mencegah *god files* dan *circular imports*:

| Modul | Tanggung Jawab Inti | Antarmuka Publik Utama |
| :--- | :--- | :--- |
| `fetch_fallback.py` | 3-lapis downloader: proxy, rotasi player client YouTube (`android_vr/tv/ios/mweb`), dan fallback binary `yt-dlp.exe` dengan verifikasi SHA-256 (`SHA2-256SUMS`) sebelum eksekusi. | `try_client_rotation()`, `backup_status()`, `install_backup_binary()`, `verify_sha256_file()` |
| `model_manager.py` | Resolver path model portabel (`%APPDATA%\Klipku\models` + `KLIPKU_MODELS_DIR`) & pengunduhan terverifikasi SHA-256 (`not_installed/downloading/verifying/ready/failed`). | `resolve_model_file()`, `catalog_status()`, `install_silueta_sync()` |
| `resource_manager.py` | Lease lock thread-safe (`gpu_compute=1`, `onnx_cutout=1`, `download=2`) dengan auto-unload `llama-server` sebelum Whisper/NVENC agar VRAM 6 GB aman dari OOM. | `acquire()`, `snapshot()` |
| `motion_v3.py` | Sub-pixel affine transform (`cv2.warpAffine`) + 30fps ROI bounding-box RGBA pipe ke lossless alpha MOV (`qtrle`, hemat ~75-85% bandwidth) + 8 preset kinetic. | `render_overlay_mov_30fps_roi()`, `compute_bundles_roi()`, `compose_animated_frame()` |
| `subtitle_v2.py` | Theme loader/validator, *hero by position*, auto-sensor + beep, per-word timing override (`word_timings`), dan custom posisi/skala (`sub_pos`). | `collect_words()`, `build_gloss_overlay_concat()`, `build_beep_audio_filter()` |
| `facecam_pip.py` | Kalkulasi kotak Floating PiP (`tl..br/custom`), generator mask bentuk (`rect/square/circle`) & border PNG, serta filtergraph FFmpeg `alphamerge`. | `is_pip_mode()`, `resolve_pip_box()`, `build_pip_filter()` |
| `vfx_polish.py` | Peak Impact Flash terukur (3-step `α<=0.78`) + sintesis audio SFX WAV NumPy (`thud` & `pop`). | `map_peak_to_output()`, `build_peak_flash_filter()`, `build_sfx_track()` |
| `moment_filter.py` | 4-lapis filter anti-duplikat (Pre-LLM elisi `[TERKUNCI]`, exclude-aware `clamp_unit_range`, post-filter `>=5% / >=2s`, cross-session YouTube ID & compile segment guard). | `normalize_video_key()`, `extract_excluded_ranges()`, `elide_transcript_lines()`, `clamp_unit_range()`, `filter_candidates()` |
| `speaker_classifier.py` | Pemisah suara Streamer vs Karakter Game/NPC 0 MB VRAM berbasis `FFmpeg stereo PCM + NumPy Mel-DCT + mono-ratio` + opsional LLM refinement. | `extract_stereo_pcm()`, `compute_unit_acoustics()`, `score_streamer_likelihood()`, `classify_clip_speakers()` |
| `outro_engine.py` | Validasi `ffprobe`/Pillow (`MP4/MOV/M4V/WEBM/PNG/JPG/WEBP`), auto-proxy preview H.264 untuk `.mov/.m4v`, Auto-Outro Card preview, serta `xfade` + `acrossfade`. | `validate_outro_file()`, `save_outro_media()`, `outro_preview_file()`, `render_auto_outro_preview_bytes()`, `append_outro_transition()` |
| `thumbnail_*.py` | ONNX `silueta.onnx` cutout (via `model_manager` & `resource_manager`), Studio CLAHE grading, MrBeast Typography Stack, 10 Archetype, AI Visual Director, & Scene Strip extractor. | `generate_thumbnail()`, `generate_variants()`, `extract_scene_strip()` |
| `electron/ipc_guard.js` | Guard murni untuk allowlist `shell:openPath` (menolak traversal & ekstensi eksekutabel) serta exact-port loopback firewall. | `validateSafeOpenPath()`, `isAllowedLoopbackUrl()`, `isTrustedSenderUrl()` |
| `ui/editor_v5.js` | Direct-Manipulation Drag/Resize + Keyboard Nudging + Undo/Redo + Draft Crash-Recovery, Word Timing Editor, Platform Safe-Area DOM murni, Scene Picker, & Outro Panel. | Self-bootstrapping hooks terintegrasi ke `ED` & `drawOverlay()` |

---

## 3. Skema Data & Kontrak Penyimpanan (`SQLite WAL`)

### 3.1 Tambahan Kolom `clips` (Migrasi Aman via `db._migrate`)
```sql
word_timings     TEXT NOT NULL DEFAULT '{}'   -- {"12": {"s": 14.20, "e": 14.75}}
sub_pos          TEXT NOT NULL DEFAULT '{}'   -- {"x": 0.50, "y": 0.72, "scale": 1.0}
outro_on         INTEGER                      -- NULL (ikut global) | 0 | 1
word_speakers    TEXT NOT NULL DEFAULT '{}'   -- {"12": "streamer", "15": "game"}
speaker_sub_mode TEXT                         -- NULL | "off" | "dual_style" | "streamer_only" | "game_only"
```

### 3.2 Struktur Settings Tambahan (`settings` key-value JSON)
```json
{
  "watermark": {
    "mode": "image",
    "text": "",
    "position": "custom",
    "x": 0.04,
    "y": 0.05,
    "opacity": 0.88,
    "size": 0.18
  },
  "outro": {
    "enabled": false,
    "mode": "auto_card",
    "transition": "fade",
    "duration_s": 2.5,
    "transition_s": 0.6,
    "title": "FOLLOW & SUBSCRIBE!",
    "subtitle": "@channelkamu",
    "bg_color": "#0B0F19",
    "accent_color": "#FFE100"
  },
  "subtitle_motion": "kacaunk_duo_alt",
  "vfx_peak_flash": false,
  "vfx_sfx_hits": false
}
```

---

## 4. Kontrak API Baru (v5)

| Endpoint | Method | Fungsi |
| :--- | :--- | :--- |
| `/sessions/{sid}/redetect` | `POST` | Analisis ulang transkrip sesi yang sudah ada dengan 4-lapis kunci anti-duplikat (0 download ulang, 0 transkrip ulang, mendukung Fast AI Scout). |
| `/clips/{cid}/classify-speakers` | `POST` | Klasifikasi otomatis kata subtitle menjadi `streamer` vs `game` (hybrid akustik NumPy + opsional LLM). |
| `/clips/{cid}/scene-strip` | `GET` | Ekstrak 8 frame scene kandidat (JPEG data URL + timestamp detik) untuk Thumbnail Scene Picker. |
| `/settings/watermark-upload` | `POST` | Upload gambar watermark per slot (`slot=1..3`, PNG/JPG/WEBP) dengan dukungan ukuran bebas `5%–150%`. |
| `/settings/outro-upload` | `POST` | Upload & validasi `ffprobe`/Pillow file outro (`MP4 / MOV / M4V / WEBM / PNG / JPG / WEBP`) + auto-proxy preview H.264 untuk `.mov/.m4v`. |
| `/settings/outro-media/file` | `GET` | Stream media outro (atau proxy preview H.264) untuk Live Preview di Editor. |
| `/settings/outro-card/preview` | `GET` | Render PNG live preview Auto-Outro Card untuk tab Branding & Outro. |
| `/settings/outro-media` | `DELETE` | Hapus file outro kustom. |
| `/settings/downloader/status` | `GET` | Cek versi `yt-dlp` utama, status rotasi client, dan ketersediaan binary cadangan `yt-dlp.exe`. |
| `/settings/downloader/install-backup` | `POST` | Unduh & verifikasi SHA-256 (`SHA2-256SUMS`) binary cadangan `yt-dlp.exe` dari GitHub Releases sebelum eksekusi. |
| `/system/resources` | `GET` | Snapshot real-time lease lock GPU/ONNX/Download dari `resource_manager.py`. |
| `/models/status` | `GET` | Status katalog model portabel (`not_installed / downloading / verifying / ready / failed`). |
| `/models/silueta/install` | `POST` | Unduh & verifikasi model ONNX `silueta.onnx` ke folder portabel `%APPDATA%\Klipku\models\rembg\`. |

---

## 5. Sistem Desain UI/UX (`frontend-design`)

### 5.1 Token Warna 3 Tema (100% Variable-Driven — Zero Hardcoded `#fff`)
- **Obsidian Dark (Default):** Permukaan `#0B0F19`, panel `#121826`, aksen emas `#F5B301`, teks primer `#F3F6FC`, teks sekunder `#9AA6BD`.
- **Liquid Glass:** Lapisan kaca translusen dengan *backdrop blur*, *specular highlight border*, dan aksen hangat.
- **Studio Light:** Permukaan `#F4F6FA`, panel `#FFFFFF`, teks primer `#0F172A`, border halus `#CBD5E1` — seluruh label angka trim, timestamp, dan kartu segmen menggunakan `var(--text-strong)` dan `var(--surface-chip)`.

### 5.2 Arsitektur Interaksi Direct-Manipulation pada Video Stage (`#ed-stage`)

```text
┌──────────────────────────────────────────────┐
│  [TikTok / IG Reels / YT Shorts Mockup Bar]  │  <- Platform Overlay Selector
├──────────────────────────────────────────────┤
│ ┌──────────────────────┐                     │
│ │ [Watermark] ⤢ resize │  (Drag bebas X,Y)   │
│ │                      │       ╭───────╮     │
│ │                      │       │  PiP  │ ⤢   │  <- Drag + Resize Facecam PiP
│ │                      │       ╰───────╯     │
│ │     GILA  BANGET!    │  (Drag bebas X,Y)   │  <- Drag Subtitle + Scale
│ │   (2-kata Kuning/Pth)│                     │
│ └──────────────────────┘                     │
│  [▶ Putar] [======●==========] 0:12 / 0:45   │
│  ● Belum disimpan   [Simpan] [Simpan&Render] │  <- Unsaved Changes Guard
└──────────────────────────────────────────────┘
```

### 5.3 Alur Transisi Outro (`outro_engine.py`)
1. Video utama hasil render (`main.mp4`, durasi `D`) dan media outro (video kustom di-scale+pad ke `(W, H)` @ `30fps` + stereo `48kHz`, atau gambar/auto-card dikonversi menjadi klip video `duration_s` @ `30fps` + audio hening `anullsrc`) digabung dalam 1 pass FFmpeg:
   - Video: `[0:v][1:v]xfade=transition=<type>:duration=<tdur>:offset=<D-tdur>[vout]`
   - Audio: `[0:a][1:a]acrossfade=d=<tdur>:c1=tri:c2=tri[aout]`
2. Jika outro gagal/corrupt karena file eksternal rusak, sistem *fail-safe* menjaga `main.mp4` tetap utuh dan mencatat peringatan di log (tidak pernah menghancurkan video klip hasil render!).

---

## 6. Strategi Kualitas & Audit Berkelanjutan

- **Structural Gate:** `sentrux gate` wajib lulus (`EXIT=0`, `0` god files, `0` regresi coupling/kompleksitas).
- **Pre-Commit Security Gate:** Zero secrets/API keys, zero `shell=True`, zero `eval/exec`, validasi batas numerik & ekstensi file pada setiap endpoint upload.
- **Visual Ground-Truth QA:** Setiap fitur visual (subtitle 2-kata 30fps, drag posisi watermark/subtitle, platform mockup, thumbnail cutout/scene picker, outro `xfade`) diuji render nyata dan diperiksa frame output-nya.
