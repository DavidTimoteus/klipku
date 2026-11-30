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
| `fetch_fallback.py` | 3-lapis downloader: proxy, rotasi player client YouTube (`android_vr/tv/ios/mweb`), dan fallback binary `yt-dlp.exe` standalone. | `download_resilient()`, `backup_status()`, `install_backup_binary()` |
| `motion_v3.py` | Sub-pixel affine transform (`cv2.warpAffine`) + 30fps raw RGBA pipe ke lossless alpha MOV (`qtrle`) + 8 preset kinetic (`kacaunk_duo_alt` default). | `render_overlay_mov_30fps()`, `compose_animated_frame()`, `preset_max_words()` |
| `subtitle_v2.py` | Theme loader/validator, *hero by position*, auto-sensor + beep, per-word timing override (`word_timings`), dan custom posisi/skala (`sub_pos`). | `collect_words()`, `build_gloss_overlay_concat()`, `build_beep_audio_filter()` |
| `facecam_pip.py` | Kalkulasi kotak Floating PiP (`tl..br/custom`), generator mask bentuk (`rect/square/circle`) & border PNG, serta filtergraph FFmpeg `alphamerge`. | `is_pip_mode()`, `resolve_pip_box()`, `build_pip_filter()` |
| `vfx_polish.py` | Peak Impact Flash terukur (3-step `α<=0.78`) + sintesis audio SFX WAV NumPy (`thud` & `pop`). | `map_peak_to_output()`, `build_peak_flash_filter()`, `build_sfx_track()` |
| `outro_engine.py` | Upload/validasi video & gambar outro, generator Auto-Outro Card, serta penggabungan mulus via FFmpeg `xfade` + `acrossfade`. | `outro_status()`, `save_outro_media()`, `append_outro_transition()` |
| `thumbnail_*.py` | ONNX `silueta.onnx` cutout, Studio CLAHE grading, MrBeast Typography Stack, 10 Archetype, AI Visual Director 3-variasi, dan Scene Strip extractor. | `generate_thumbnail()`, `generate_variants()`, `extract_scene_strip()` |
| `ui/editor_v5.js` | Modul frontend terpisah untuk Direct-Manipulation Drag/Resize (Watermark, Subtitle, PiP), Word Timing Editor, Platform Preview Mockups, Scene Strip Picker, Outro Panel, & Dirty State Guard. | Self-bootstrapping hooks terintegrasi ke `ED` & `drawOverlay()` |

---

## 3. Skema Data & Kontrak Penyimpanan (`SQLite WAL`)

### 3.1 Tambahan Kolom `clips` (Migrasi Aman via `db._migrate`)
```sql
word_timings   TEXT NOT NULL DEFAULT '{}'   -- {"12": {"s": 14.20, "e": 14.75}}
sub_pos        TEXT NOT NULL DEFAULT '{}'   -- {"x": 0.50, "y": 0.72, "scale": 1.0}
outro_on       INTEGER                      -- NULL (ikut global) | 0 | 1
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
| `/clips/{cid}/scene-strip` | `GET` | Ekstrak 8 frame scene kandidat (JPEG data URL + timestamp detik) untuk Thumbnail Scene Picker. |
| `/settings/outro-upload` | `POST` | Upload file outro kustom (`MP4 / MOV / PNG / JPG` base64/multipart) ke `%APPDATA%\Klipku\outro.*`. |
| `/settings/outro-media` | `DELETE` | Hapus file outro kustom. |
| `/settings/downloader/status` | `GET` | Cek versi `yt-dlp` utama, status rotasi client, dan ketersediaan binary cadangan `yt-dlp.exe`. |
| `/settings/downloader/install-backup` | `POST` | Unduh & verifikasi binary cadangan `yt-dlp.exe` resmi dari GitHub Releases ke `%APPDATA%\Klipku\bin\yt-dlp.exe`. |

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
