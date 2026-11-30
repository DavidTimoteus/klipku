# Product Requirements Document (PRD) — Klipku Pro v5

- **Produk:** Klipku Pro (Community Fork of `creative273/klipku` — Engineering Preview)
- **Repositori:** `https://github.com/DavidTimoteus/klipku` (community fork dari `creative273/klipku`)
- **Versi:** `5.0.0-preview.1` *(Single source of truth: `version.json`)*
- **Status Lisensi & Distribusi:** Repositori upstream `creative273/klipku` belum menyertakan berkas `LICENSE`. Oleh karena itu build ini berstatus **Engineering Preview untuk penggunaan personal/internal** dan tidak didistribusikan sebagai installer publik sebelum kejelasan lisensi upstream tersedia.
- **Target Pengguna:** Kreator konten pendek (TikTok, Instagram Reels, YouTube Shorts), editor podcast, streamer gaming, dan agensi klip Indonesia/global yang membutuhkan pipeline lokal cepat, fleksibel, dan hemat biaya API.

---

## 1. Visi & Masalah yang Diselesaikan

Kreator video panjang (podcast, live gaming, edukasi) menghadapi 5 hambatan utama:
1. **Ketergantungan API berbayar & single-key limit:** Kuota API cepat habis (HTTP 429) atau gagal saat satu provider bermasalah.
2. **Transkripsi lokal lambat:** Whisper CPU pada video 20–120 menit memakan waktu puluhan menit.
3. **Subtitle otomatis kaku & sulit disesuaikan:** Animasi tidak mulus, timing 1–2 kata kadang meleset, dan posisi/warna kata terkunci global.
4. **Thumbnail otomatis seragam:** Semua klip tampak identik tanpa pemisahan subjek (*cutout*) atau variasi komposisi High-CTR.
5. **Keterbatasan kontrol editorial sebelum render:** Tidak bisa potong manual berdasarkan timestamp, tidak bisa menggeser watermark/subtitle/facecam secara bebas, belum ada outro bertransisi smooth, dan kegagalan `yt-dlp` menghentikan seluruh proses.

---

## 2. Tujuan Produk (Product Goals)

| Pilar | Target Terukur |
| :--- | :--- |
| **Reliabilitas AI & Download** | Multi-key pool + 2-level provider cascade (Cloud + Local Gateway + Offline GPU `Qwen3-4B`) + 3-lapis downloader cadangan (`yt-dlp` client rotation + proxy + standalone `yt-dlp.exe`). |
| **Kecepatan Pipeline Lokal** | Transkripsi GPU CUDA RTX (`BatchedInferencePipeline` + YouTube VTT `<c>` Fast-Track + cache lokal) mencapai **hingga 30–40x realtime pada konfigurasi GPU teruji (RTX 3050 6 GB)**, render H.264 NVENC hardware dengan fallback CPU mulus. |
| **Kualitas Visual & Gerak** | Subtitle 30 FPS sub-pixel (`cv2.warpAffine` + `qtrle` alpha MOV berbasis ROI bounding-box) dengan pola **2-kata bergantian Kuning ↔ Putih** (`Kacaunk Duo Alt`), **10 Archetype Thumbnail High-CTR + ONNX Cutout portabel**, dan **Outro bertransisi smooth (`xfade`)**. |
| **Kontrol Editorial Penuh** | *Direct manipulation* (drag, resize, nudging keyboard Panah, & Undo/Redo untuk Watermark, Subtitle, dan Facecam PiP), edit teks/warna/timestamp per kata, pemilihan klip & hook manual, scene picker thumbnail, dan pratinjau safe-area TikTok / IG Reels / YT Shorts. |
| **Higiene & Keamanan** | Electron `sandbox: true`, exact-port loopback firewall, allowlist `shell:openPath`, verifikasi SHA-256 `yt-dlp.exe`, `ResourceManager` GPU/RAM, mode AI `local_only`, migrasi SQLite ber-snapshot, process-tree kill, zero hardcoded secrets, dan lolos Sentrux Architectural Gate (`0` god files, `0` regresi). |

---

## 3. Matriks Fitur & Spesifikasi Fungsional

### 3.1 Multi-Provider AI & Transkripsi Cepat
- **Multi-Key Pool & 2-Level Fallback:** Mendukung banyak API key per provider (Gemini, OpenRouter, Groq, 9Router, OpenCode, OpenRouter Unlimited, Offline AI `Qwen3-4B-Q4_K_M`, Custom Endpoint). Rotasi otomatis saat HTTP 429/401/403/404 dengan *cooldown*, lalu *cascade* lintas provider.
- **3-Tier Transkripsi:** (1) Local transcript cache → (2) YouTube VTT `<c>` Fast-Track → (3) `faster-whisper` GPU CUDA (`int8_float16`, `BatchedInferencePipeline`) dengan auto-fallback CPU.

### 3.2 Mesin Downloader Cadangan (`yt-dlp` 3-Lapis)
- **Lapis 1:** `yt-dlp` Python utama + dukungan proxy (`HTTP/SOCKS5`) & cookies (`cookies.txt` / browser).
- **Lapis 2:** Rotasi otomatis *YouTube Player Client* (`android_vr`, `tv`, `ios`, `mweb`, `web_embedded`) saat error bot-check / `403` / `SABR`.
- **Lapis 3:** Mesin cadangan independen berbasis binary standalone `yt-dlp.exe` di `%APPDATA%\Klipku\bin\yt-dlp.exe` (bisa diunduh/diperbarui 1 klik dari Pengaturan).

### 3.3 Pembuatan Klip (Auto AI, Cari Momen Lain Anti-Duplikat, & Manual Timestamp)
- **Auto AI Detect:** Deteksi momen viral + dukungan *YouTube Most Replayed Heatmap*, fokus topik (*prompt*), dan mode kompilasi.
- **Cari Momen Lain (AI — Zero Re-Download, Zero Re-Transcribe, 4-Layer Anti-Duplikat):**
  - Menganalisis ulang transkrip sesi yang sudah ada tanpa mengunduh atau mentranskrip ulang video.
  - **4 Lapisan Kunci Anti-Duplikat (`moment_filter.py`):** (1) Elisi keras `[TERKUNCI: ...]` sebelum dikirim ke LLM, (2) Exclude-aware `fit_duration()` (`clamp_unit_range`) agar pergeseran batas klip tidak pernah menabrak klip lama, (3) Post-filter ketat (tolak overlap `>= 5%` atau `>= 2.0 detik`), dan (4) Perlindungan lintas-sesi untuk video YouTube ID / file sumber yang sama + ekstraksi segmen kompilasi + *bridge guard*.
  - Mendukung **Mode Fast AI Scout** (`render_now=false` untuk tinjau dulu baru render satuan) dan **Rollback Non-Destruktif** (klip lama tetap utuh bila dibatalkan/error).
- **Klip Manual Timestamp:**
  - Di `+ Buat Klip`: Mode **Klip Manual** (input 1 atau banyak rentang `MM:SS` / `HH:MM:SS` + judul opsional, langsung bypass AI detect).
  - Di Galeri Sesi: Tombol **`+ Tambah Klip Manual`** kapan saja pada video sesi yang sudah terunduh.
  - Di Editor: Input ketik langsung `Mulai` & `Akhir` (`MM:SS`) dan **Hook Moment Manual** (`MM:SS` + tombol *"Dari Posisi Video Ini"*), lengkap dengan pemulihan/backfill otomatis facecam saat momen Hook aktif.

### 3.4 Subtitle Engine v4 (`Kacaunk Duo` Sub-Pixel 30 FPS + Pemisah Streamer vs Game + Hapus Massal)
- **Sub-Pixel Affine Motion (`cv2.warpAffine`) + Lossless Alpha MOV (`qtrle`):** Bebas *integer-pixel jitter* dan bebas *PTS snap* `concat` demuxer.
- **8 Preset Animasi:** Default **`kacaunk_duo_alt`** (2 kata bergantian Kuning ↔ Putih + 4-frame *color crossfade*), `kacaunk_duo_progressive` (1 → 2 kata meluncur halus), `kacaunk_duo_swap`, `kacaunk_spring`, `bounce_karaoke`, `word_pop`, `glow_pill`, `hero_punch`.
- **Mesin Pemisah CC/Subtitle Streamer vs Karakter Game (`speaker_classifier.py`):** Hybrid 3-sinyal akustik lokal (`FFmpeg stereo PCM + NumPy Mel-DCT + mono-ratio + loudness`, 0 MB extra VRAM) + opsional LLM refinement dengan 3 mode render: **`dual_style`** (Streamer Emas vs Game Cyan), **`streamer_only`** (khusus suara streamer), dan **`game_only`** (khusus dialog game/NPC), disertai isolasi chunk agar suara streamer dan game tidak pernah bercampur dalam 1 kartu subtitle.
- **Kontrol Per-Kata & Hapus Massal (Bulk Multi-Select):** Edit teks, peran warna per posisi (`Hero / Accent / Danger / Custom Hex`), kapitalisasi, **edit timestamp `start` & `end` per kata** (`±0.05s / ±0.1s` / ketik / *"Dari video"*), **global sync offset (±ms)**, serta **Pilih Banyak / Shift+Klik / Pilih 1 Kalimat** untuk hapus massal, pulihkan massal, atau ubah tag Streamer/Game sekaligus (terintegrasi penuh dengan `Ctrl+Z` Undo).
- **Penempatan Subtitle Manual:** Drag bebas X/Y langsung di stage Editor + slider ukuran skala (`75%–135%`).

### 3.5 Multi-Watermark (3 Slot × 5%–150%) & Facecam Fleksibel
- **3 Slot Watermark Gambar Independen + Ukuran Bebas (`5%–150%`):** Upload hingga **3 gambar watermark** berbeda (`Slot 1`, `Slot 2`, `Slot 3`) dengan ukuran bebas hingga `150%` lebar frame (slider & input angka), opacity independen, dan drag/resize langsung pada 3 overlay stage (`#ed-ov-wm`, `#ed-ov-wm-2`, `#ed-ov-wm-3`).
- **Facecam Placement (Split & Floating PiP) + Hook Facecam Resilience:** Mode *Split Atas/Bawah* atau *Floating PiP* (6 posisi cepat + drag bebas X/Y, bentuk `16:9 Rounded`, `1:1 Kotak`, `Lingkaran`, slider ukuran, dan pilihan warna border), dengan auto-backfill dan carry-forward posisi facecam sehingga facecam tetap muncul konsisten bahkan pada momen Hook pendek (`<= 6 detik`).

### 3.6 Preview Safe-Area Platform & Audio/VFX Polish
- **Preview Safe-Area Platform:** Pilihan `Off`, `TikTok`, `Instagram Reels`, dan `YouTube Shorts` untuk memandu penempatan subtitle/watermark di luar area tombol kanan & deskripsi bawah.
- **Audio & VFX Polish:** Normalisasi broadcast `-14 LUFS`, auto-sensor kata + beep `1000 Hz`, toggle **VFX Peak Impact Flash** (kilat 3-frame terukur di `peak_s`), dan **SFX Impact Thud & Pop**.

### 3.7 Thumbnail Studio Pro v3 (High-CTR + Scene Picker)
- **ONNX Subject Cutout Lokal Portabel (`silueta.onnx`):** Disimpan di `%APPDATA%\Klipku\models\rembg\` (dengan env `KLIPKU_MODELS_DIR` dan *Model Manager* berstatus eksplisit `not_installed / downloading / verifying / ready / failed`).
- **10 Archetype Komposisi + 6 Gaya Tipografi MrBeast Stack:** `depth_behind`, `stat_giant`, `split_editorial`, `breaking_news`, `callout_arrow`, `social_quote`, `reaction_zoom`, `magazine_spotlight`, `comic_card`, `dual_versus` × `Beast Bold Anton`, `Fire Gradient`, `Acid Neon Lime`, `Marker Box`, `Clean Glass`, `Kacaunk Gloss`.
- **AI Visual Director (3 Variasi Sekaligus)**, **Upload Foto Wajah Sendiri**, dan **Scene Picker Filmstrip** (pilih 1 dari 8 scene kandidat + slider scrubber detik langsung di tab Thumbnail).

### 3.8 Outro Video + Live Preview + Transisi Smooth
- Mendukung **Upload Video/Gambar Outro** (`MP4 / MOV / M4V / WEBM / PNG / JPG / JPEG / WEBP` yang divalidasi langsung via `ffprobe`/Pillow saat upload) atau **Auto-Outro Card** (CTA + logo channel 2–4 detik).
- **Live Preview Langsung di Editor:** Video/gambar outro yang diupload (termasuk auto-proxy H.264 untuk `.mov`/`.m4v` agar tidak layar hitam di Chromium) dan Auto-Outro Card bisa dipratinjau langsung di tab **3. Branding & Outro**.
- **6 Transisi Smooth (`xfade` + `acrossfade`):** `fade` (*Cross Dissolve*), `fadeblack` (*Fade to Black*), `slideleft` (*Slide Push*), `smoothup` (*Smooth Lift*), `zoomin` (*Zoom Reveal*), `wipeleft` (*Clean Wipe*), dengan durasi transisi `0.3s – 1.2s`, aman pada video sumber tanpa audio, dan melaporkan kegagalan secara eksplisit.

### 3.9 Beginner-Friendly UI/UX & 5-Tab Studio Editor
- **Quick-Start 3-Langkah + 3 Preset 1-Klik Pemula:** Preset `🎮 Gaming / Streamer`, `🎙 Podcast / Obrolan`, dan `✂ Potong Manual` di halaman `+ Buat Klip`.
- **Editor 5-Tab Terstruktur + Sticky Video Preview:** Panel video preview tetap menempel (`position: sticky`) di sisi kiri sementara kontrol kanan dikelompokkan logis ke 5 tab (`1. Potong & Layout`, `2. Subtitle & Suara`, `3. Branding & Outro`, `4. Thumbnail`, `5. Ekspor`).
- **Setup Readiness Checklist 3-Langkah:** Indikator langsung kesiapan Mesin AI, Subtitle Cepat, dan Download YouTube di Pengaturan.

---

## 4. Kriteria Penerimaan (Acceptance Criteria)

1. Seluruh kontrol baru (drag watermark/subtitle/PiP, word timings, platform preview, manual hook & clip, scene picker, outro `xfade`, fallback downloader) bekerja end-to-end antara UI dan FFmpeg render.
2. Semua 3 tema UI (`Obsidian Dark`, `Liquid Glass`, `Studio Light`) memiliki kontras baca tinggi tanpa teks putih tersembunyi di tema terang.
3. Unsaved Changes Guard mencegah kehilangan editan saat keluar dari Editor.
4. Seluruh pengujian E2E otomatis, Visual QA frame nyata, audit keamanan (`0` secret, `0` injection), dan **Sentrux Architectural Gate** (`EXIT=0`, `0` god files) lulus sebelum rilis.
