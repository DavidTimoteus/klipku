> **Fork & Upstream Attribution**
>
> Repositori ini adalah **fork pengembangan & portofolio** dari proyek original [**creative273/klipku**](https://github.com/creative273/klipku). Seluruh kredit arsitektur awal, desain, dan hak cipta karya asli sepenuhnya milik kreator [**creative273 (@misterisia)**](https://github.com/creative273/klipku).
>
> ### Peningkatan Engineering pada Fork Ini (`DavidTimoteus/klipku`)
> - **Multi-Key AI Router & Cross-Provider Fallback (`backend/ai_router.py`, `backend/keys.py`):** Mendukung banyak API key per provider (mis. pool multi-key Gemini / OpenRouter / Groq) dengan auto-chunking aman untuk batas Windows Credential Manager, rotasi instan saat `429`/`401`/`403`, pemilihan model otomatis berbasis beban tugas (`auto_model`), dukungan gateway lokal (`9Router`, `OpenCode`, `OpenRouter Unlimited`, `Custom`), dan HTTP/SOCKS5 proxy.
> - **On-Demand Offline CUDA LLM (`backend/offline_llm.py`):** Integrasi `llama.cpp` (`llama-server` GPU CUDA) + model GGUF ringan (`Qwen3-4B-Q4_K_M`) yang menyala otomatis saat dibutuhkan dan auto-unload saat idle untuk menghemat RAM/VRAM.
> - **Sistem Subtitle Terpadu v2 (`backend/subtitle_v2.py`, `themes/*.json`):** Engine dual-mode **`gloss_v2`** (3-stop vertical gradient + outer stroke + bloom Gaussian + drop shadow + pop scale) dan **`ass_v2`**, 4 tema token JSON tervalidasi (`kacaunk`, `neon-biru`, `merah-gta`, `mono-putih`), **pewarnaan kata fleksibel berbasis posisi (Hero by Position)** langsung dari Editor, serta **auto-sensor kata + audio beep 1000 Hz**.
> - **Auto-Thumbnail Studio Pro (`backend/thumbnail.py`):** Pemilihan frame terbaik otomatis (OpenCV YuNet face detection + Laplacian sharpness + exposure), 4 template viral (`viral_bold`, `shorts_cover`, `podcast_clean`, `cinematic_blur`), rasio `9:16` (`1080×1920`) & `16:9` (`1280×720`), dan highlight kata `*kata*` bergaya GlossWord.
> - **High-Speed Transcription (`backend/whisper_local.py`, `backend/transcribe_fast.py`):** Akselerasi **GPU CUDA (`int8_float16`) + `BatchedInferencePipeline`** untuk `faster-whisper` (dengan fallback mulus ke CPU), **Fast-Track YouTube VTT `<c>`** (~2–5 detik untuk video YouTube 1–2 jam), serta **cache transkrip lokal** instan.
> - **Studio Tabbed UI/UX Redesign (`ui/`):** Redesain 100% theme-aware (`Obsidian Dark`, `Liquid Glass`, `Studio Light`) dengan **4 Tab Editor** (`Subtitle & Warna` · `Layout & Trim` · `Thumbnail` · `Ekspor`), **4 Sub-Tab Pengaturan** (`AI & Fallback` · `Render & Subtitle` · `Transkrip` · `Sistem & Cookies`), Accordion Provider Cards, Visual Fallback Chain (`←`/`→`), 4 Kartu Tema Subtitle v2, dan **Live GlossWord CSS Preview** real-time di video stage.
> - **GPU Hardware Encoding & Audio Broadcast (`backend/render.py`):** Auto-deteksi encoder GPU (`h264_nvenc` / `h264_qsv` / `h264_amf`, fallback mulus ke `libx264`) dan normalisasi audio EBU R128 `-14 LUFS` (`loudnorm`).
> - **Automated Verification:** Dilengkapi test suite `test_ai_router.py`, `test_subtitle_v2_e2e.py`, `test_offline_and_thumb.py`, dan `test_perf_and_cuda.py`.

---

<div align="center">
  <img src="build/icon.png" alt="Klipku Logo" width="110" height="110" />
  <h1>Klipku</h1>
  <p>
    <strong>Ubah video panjang jadi klip pendek siap upload (TikTok, Reels, YouTube Shorts) otomatis dengan AI.</strong><br/>
    100% gratis, tanpa langganan, tanpa watermark paksa, jalan lokal di Windows atau macOS-mu.
  </p>

  <p>
    <a href="https://github.com/creative273/klipku/releases/latest">
      <img src="https://img.shields.io/badge/Download-Windows%20x64%20(v2.0.0)-F5B301?style=for-the-badge&logo=windows&logoColor=140E00" alt="Download Windows x64" />
    </a>
    <a href="https://github.com/creative273/klipku/releases/latest">
      <img src="https://img.shields.io/badge/Download-macOS%20arm64%20%2F%20x64%20(v2.0.0)-111827?style=for-the-badge&logo=apple&logoColor=white" alt="Download macOS" />
    </a>
    <a href="https://www.youtube.com/@misterisia?sub_confirmation=1">
      <img src="https://img.shields.io/badge/YouTube-@misterisia-EF4444?style=for-the-badge&logo=youtube&logoColor=white" alt="Subscribe YouTube @misterisia" />
    </a>
    <a href="https://saweria.co/rayacill">
      <img src="https://img.shields.io/badge/Dukung-Saweria-14B8A6?style=for-the-badge&logo=buymeacoffee&logoColor=white" alt="Dukung via Saweria" />
    </a>
  </p>

  <p>
    <img src="https://img.shields.io/badge/Gratis-100%25%20Free-34D399?style=flat-square" alt="100% Free" />
    <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11%20%2F%20macOS-0EA5E9?style=flat-square" alt="Windows / macOS" />
    <img src="https://img.shields.io/badge/Tema-Dark%20%C2%B7%20Liquid%20Glass%20%C2%B7%20Light-F5B301?style=flat-square" alt="3 Tema Tampilan" />
    <img src="https://img.shields.io/badge/Transkrip-Online%20%26%20Offline-F59E0B?style=flat-square" alt="Online & Offline" />
  </p>
</div>

<br/>

<p align="center">
  <img src="docs/screenshots/buat-klip.png" alt="Klipku v2.0 — Tampilan Utama Buat Klip (Obsidian Dark)" width="94%" />
  <br/>
  <sub><i>Klipku v2.0 Studio UI (Obsidian Dark) — Layout 2-kolom tanpa scroll dengan tombol Buat Klip selalu terlihat.</i></sub>
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/buat-klip-glass.png" alt="Klipku Tema Liquid Glass" width="100%" />
      <sub><i>Tema <b>Liquid Glass</b> — kaca transparan frosted blur &amp; kilau ambient.</i></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/buat-klip-light.png" alt="Klipku Tema Studio Light" width="100%" />
      <sub><i>Tema <b>Studio Light</b> — terang minimalis untuk ruangan cerah.</i></sub>
    </td>
  </tr>
</table>

---

## Kenapa Pakai Klipku?

Capek harus bayar langganan mahal tiap bulan atau kena watermark gede cuma buat motong video podcast, vlog, atau live gaming jadi klip pendek?

**Klipku** dirancang khusus buat kreator Indonesia (dan global) yang mau alur kerja **cepat, lokal, dan gratis**:

- **Studio UI Baru + 3 Pilihan Tema (1 Klik)** — Layout 2-kolom tanpa scroll di *Buat klip*, *Editor Studio 4-Tab*, *Pengaturan 4-Tab*, serta pilihan tema **Obsidian Dark**, **Liquid Glass**, dan **Studio Light**.
- **Satu Link, Multi-Link (Maks 10 Video), atau File Lokal** — Tempel 1 atau beberapa link YouTube/TikTok/Instagram (1 per baris) untuk otomatis mencari momen terbaik tiap video dan menggabungkannya jadi 1 klip kompilasi, atau drag-and-drop file lokal (`MP4`, `MOV`, `MKV`, `WEBM`, `AVI`).
- **AI + Heatmap Most Replayed YouTube** — Menggabungkan data grafik *Most Replayed* YouTube dengan analisis AI (**Gemini** window besar 18.000 kata, **Groq**, **OpenRouter** + muat daftar model otomatis dari API key) lengkap dengan skor **Hook · Flow · Value** dan judul hook gaya AIDA.
- **Terjemahan Subtitle Otomatis (Buat Klip & Editor)** — Terjemahkan subtitle karaoke otomatis ke **Indonesia, Inggris, Melayu, Jepang, atau Korea** sambil tetap menjaga highlight per kata & bisa diedit manual.
- **Fokus Momen AI, Mode Kompilasi, & Hook 5 Detik di Depan** — Arahkan AI mencari momen spesifik, jahit potongan jadi 1 klip kompilasi, atau taruh 5 detik klimaks di awal klip untuk menahan penonton.
- **Editor Studio 4-Tab + Cek Hasil Render FFmpeg & Ekspor Multi-Format** — Perpanjang/pangkas durasi (`±2s`, `±5s`, `±10s`, atau dari video), kontrol framing lengkap (*Otomatis / Fit / Fill*, latar Blur atau Warna Solid), *Area aman* TikTok/Reels, cek 1 frame render FFmpeg sungguhan, hingga antrekan ekspor banyak rasio & resolusi sekaligus.
- **Mode Gaming: Auto Facecam & Crop Manual + Live Preview** — Deteksi kotak webcam otomatis *atau* pilih sendiri area **Facecam (atas)** dan **Gameplay (bawah)** dengan kotak geser/resize interaktif, plus 1 klik terapkan ke semua klip sesi.
- **Transkrip Online Super Cepat atau 100% Offline** — Pakai **Groq Whisper** (gratis & kencang) atau jalankan **Faster-Whisper offline** langsung di CPU laptop tanpa internet dan tanpa API key.
- **Cookies YouTube & Update Cepat Tanpa Installer (~207 KB)** — Atur `cookies.txt` atau baca dari browser langsung di Pengaturan bila YouTube meminta verifikasi login. Update versi baru cukup 1 klik **Update cepat** (~207 KB) langsung dari dalam aplikasi, terverifikasi SHA256.

<p align="center">
  <img src="docs/screenshots/gaming-crop.png" alt="Klipku v2.0 Studio Editor — Mode Crop Manual Format Gaming dengan Live Preview 9:16" width="94%" />
  <br/>
  <sub><i>Editor Studio 4-Tab — Mode Crop Manual untuk Gaming: atur kotak Facecam &amp; Gameplay sambil melihat preview 9:16 secara langsung.</i></sub>
</p>

---

## Format Klip yang Didukung

| Format | Rasio | Cocok Untuk |
| :--- | :---: | :--- |
| **Face 9:16** | `9:16` | Podcast, talking head, wawancara. Otomatis mengikuti wajah, membagi 2 orang atas-bawah, atau Fit/Fill manual. |
| **Gaming** | `9:16` | Live stream / gameplay. Facecam di atas/bawah (`25%–60%`), gameplay penuh/crop. Bisa **Face Track otomatis** atau **Crop Manual**. |
| **Blur BG** | `9:16` | Video presentasi / sinematik yang ingin tetap tampil utuh dengan latar belakang blur atau warna solid. |
| **Square** | `1:1` | Feed Instagram, Facebook, atau LinkedIn dengan auto face tracking atau Fit/Fill. |
| **Landscape** | `16:9` | Highlight YouTube biasa atau kompilasi video horizontal. |

Resolusi output tersedia mulai dari **720p**, **1080p**, **2K**, hingga **4K**.

---

## Cara Mulai dalam 3 Menit

### 1. Download & Install
Buka halaman **[Releases](https://github.com/creative273/klipku/releases/latest)** (atau tab **[Actions](https://github.com/creative273/klipku/actions)** untuk build terbaru). Semua mesin Python, FFmpeg, Deno, dan model deteksi wajah sudah ikut di dalam paket — tidak perlu install apa pun lagi.

> **Sudah pakai Klipku v1.5.0+?** Kamu bisa langsung update ke **v2.0.0** lewat **Pengaturan → Mesin & Update → Cek versi terbaru → Update cepat** (~207 KB tanpa installer).

**Windows**
1. Unduh **`Klipku-Setup-2.0.0-win-x64.exe`** lalu jalankan installer seperti biasa.
2. > **Catatan Microsoft Edge & Windows SmartScreen:** Karena aplikasi ini gratis & open-source (belum menggunakan sertifikat *Code Signing* berbayar), browser/Windows mungkin menahan file `.exe` versi baru:
   > - **Di Microsoft Edge** (*"isn't commonly downloaded"*): arahkan kursor ke file di daftar Downloads → klik ikon titik tiga **`...`** → **Keep** → **Show more** → **Keep anyway**.
   > - **Saat installer dibuka** (*"Windows protected your PC"*): klik **More info** → **Run anyway**.

**macOS (Apple Silicon / Intel)**
1. Unduh **`Klipku-2.0.0-mac-arm64.dmg`** (Apple Silicon) atau **`Klipku-2.0.0-mac-x64.dmg`** (Intel). Tersedia juga file `.zip` sebagai alternatif.
2. Buka DMG lalu seret **Klipku.app** ke folder **Applications**.
3. > **Catatan Gatekeeper:** Build open-source ini belum di-notarisasi dengan sertifikat Developer ID berbayar. Jika macOS menolak membuka aplikasi, jalankan di Terminal: `xattr -dr com.apple.quarantine /Applications/Klipku.app`, lalu buka Klipku lagi. API key disimpan di **macOS Keychain**.

### 2. Pasang API Key Gratis (Cukup Sekali)
Buka menu **Pengaturan → AI & Transkrip** di dalam Klipku:
- **Paling Praktis:** Buat API key gratis di [Groq Console](https://console.groq.com/keys), tempel di kolom Groq, lalu klik **Simpan**. Satu key Groq bisa dipakai untuk **Transkrip Online** sekaligus **AI Pemilih Momen**.
- **Alternatif AI lain (Window Besar & Daftar Model Otomatis):** Gunakan **Gemini** ([Google AI Studio](https://aistudio.google.com/apikey)) atau **OpenRouter** ([openrouter.ai/keys](https://openrouter.ai/keys)) — daftar model otomatis dimuat dari API key kamu.
- **Tanpa API Key untuk Transkrip:** Ubah mode transkrip ke **Offline** lalu unduh model `Small` (~480 MB) atau `Large v3 Turbo` (~1,6 GB) langsung dari Pengaturan.

### 3. Buat Klip Pertamamu
1. Tempel 1 atau beberapa link YouTube/TikTok/Instagram **atau** tarik file video dari laptop ke halaman **Buat klip**.
2. Pilih **Format** (`Face 9:16`, `Gaming`, dll.), **Gaya Caption**, opsional **Terjemah subtitle**, dan **Fokus momen AI**.
3. Klik **Buat klip →** dan tunggu progresnya selesai.
4. Setelah jadi, klik **Edit** di kartu klip mana saja untuk masuk **Editor Studio 4-Tab** (*Framing · Caption & Terjemah · Durasi & Hook · Ekspor Multi-Format*), lalu klik **Simpan & render**.

---

## Pertanyaan Umum (FAQ)

<details>
<summary><b>Apakah Klipku benar-benar 100% gratis?</b></summary>
<p>Ya! Klipku gratis dipakai tanpa batas jumlah klip dan tanpa watermark paksa. Kamu hanya memakai API key gratis milikmu sendiri (Groq / Gemini / OpenRouter), dan seluruh render video dilakukan lokal di komputermu.</p>
</details>

<details>
<summary><b>Apakah butuh GPU / kartu grafis mahal?</b></summary>
<p>Tidak. Klipku dirancang supaya tetap jalan di laptop biasa (CPU). Deteksi wajah memakai model ringan YuNet dan encode menggunakan FFmpeg <code>libx264</code>.</p>
</details>

<details>
<summary><b>Kenapa download link YouTube tiba-tiba gagal?</b></summary>
<p>YouTube sering memperbarui sistemnya. Buka <b>Pengaturan → Mesin aplikasi → Update yt-dlp</b>, lalu buka ulang Klipku. Biasanya langsung normal kembali.</p>
</details>

<details>
<summary><b>Bagaimana cara update Klipku ke versi terbaru?</b></summary>
<p>Klipku otomatis mengecek pembaruan saat dibuka (muncul notifikasi di sidebar kiri bawah), atau kamu bisa buka <b>Pengaturan → Mesin aplikasi → Cek versi terbaru</b>. Mulai <b>v1.5.0</b>, pembaruan fitur &amp; perbaikan bug menggunakan <b>Update cepat (~150 KB, terverifikasi SHA256)</b> — cukup klik <b>Update cepat → Restart sekarang</b> tanpa perlu unduh atau jalankan installer lagi! Installer penuh hanya diunduh otomatis bila ada perubahan besar pada mesin inti.</p>
</details>

---

## Dukung Pengembangan Klipku

Klipku dibagikan gratis untuk siapa pun yang terbantu. Kalau aplikasi ini bermanfaat buat kontenmu, kamu bisa bantu kasih semangat untuk update fitur berikutnya lewat:

- **Subscribe YouTube:** [youtube.com/@misterisia](https://www.youtube.com/@misterisia?sub_confirmation=1)
- **Traktir Seikhlasnya via Saweria:** [saweria.co/rayacill](https://saweria.co/rayacill)
- **Kasih Star ⭐** di repo GitHub ini supaya makin banyak kreator yang nemu!

---

## Untuk Developer (Build Sendiri)

Klipku dibangun dengan arsitektur ringan tanpa framework berat:
- **`electron/`** — Proses utama Electron + bridge IPC aman (`contextIsolation: true`).
- **`backend/`** — Server lokal FastAPI (`127.0.0.1` + token acak per sesi), SQLite (`klipku.db`), pipeline `fetch → transcribe → detect → tracking → render` dengan `yt-dlp`, `faster-whisper`, OpenCV YuNet, dan FFmpeg/libass.
- **`ui/`** — Antarmuka Vanilla HTML/CSS/JS bergaya *frosted glass*.
- **`scripts/fetch-engine.ps1`** (Windows) / **`scripts/fetch-engine.sh`** (macOS) & **`.github/workflows/build.yml`** — Menyiapkan bundle Python, FFmpeg, Deno, model YuNet, font Google OFL, menjalankan smoke test, lalu membangun installer NSIS Windows x64 (`npm run dist`) atau DMG + ZIP macOS (`npm run dist:mac`).

```powershell
# Windows (PowerShell):
./scripts/fetch-engine.ps1
npm ci
npm run dist
```

```bash
# macOS (Apple Silicon; build ini juga menghasilkan build/icon.icns):
./scripts/make-icon.sh
./scripts/fetch-engine.sh
npm ci
npm run dist:mac:arm64
# Intel: KLIPKU_ARCH=x64 ./scripts/fetch-engine.sh && npm run dist:mac:x64

# Hasil: dist/Klipku-<versi>-mac-<arch>.dmg dan .zip
```

> **npm 11:** jika `npm ci` melewati postinstall Electron, jalankan `npm install-scripts approve electron` lalu ulangi `npm ci`.

## Menjalankan Klipku Web secara lokal dengan Docker

Dari root repo, jalankan:

```bash
docker compose up -d --build
```

Buka [http://127.0.0.1:8765](http://127.0.0.1:8765). Port hanya dipublikasikan di loopback host Docker. Untuk mengganti port, gunakan misalnya `KLIPKU_PORT=8766 docker compose up -d`.

> **Peringatan Keamanan Mode Web:** Jangan menerbitkan port Klipku ke `0.0.0.0` (mis. `docker run -p 8765:8765`). Mode web dirancang khusus untuk **satu pengguna melalui loopback lokal** — selalu gunakan binding `127.0.0.1:8765:8765`.

- Tempel URL atau pilih file video dari browser. Setelah render, gunakan **Unduh MP4** di kartu klip.
- Masukkan API key di **Pengaturan**. Key dari UI tersimpan di memori sampai container dimulai ulang. Untuk memuat key pada setiap start, ekspor `KLIPKU_GROQ_API_KEY`, `KLIPKU_GEMINI_API_KEY`, atau `KLIPKU_OPENROUTER_API_KEY` yang diperlukan sebelum menjalankan Compose. Mode transkrip offline tetap memakai API key provider untuk memilih momen.
- Riwayat, model offline, dan klip tersimpan di volume Docker `klipku-data`. Hentikan layanan dengan `docker compose down`. Untuk memperbarui paket di image, jalankan `docker compose build --pull --no-cache`, lalu `docker compose up -d`.

### Deployment VM Ubuntu 24.04 CPU-Only (Profil `Cloud CPU Hemat`)

Untuk VM cloud tanpa GPU dengan kuota CPU kecil (mis. 1,5 core) dan RAM terbatas, Klipku menyediakan profil **`KLIPKU_PROFILE=cloud-cpu`** (aktif otomatis di `Dockerfile`/`compose.yaml`):
- Default render **720p**, `libx264 -preset veryfast -crf 23 -threads 2`, subtitle **`ass_v2`** (cepat), tracking **4 fps / 480 px**.
- Transkrip mengutamakan **YouTube VTT Fast-Track → Groq online**; Whisper lokal hanya model `small` int8 tanpa `BatchedInferencePipeline` (+ auto-unload idle 180 dtk), dan LLM offline Qwen3-4B dinonaktifkan.
- Slot eksklusif `cpu_heavy` memastikan hanya 1 pekerjaan berat berjalan dalam satu waktu, dengan guard RAM (`require_ram`) sebelum transkrip/render.

1. **Cek RAM & tambah swap 4 GB di VM:**
   ```bash
   free -h
   sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   ```
   Pastikan `MemAvailable` minimal **≥2,5 GB** bila ingin memakai Whisper lokal (atau ≥1 GB bila hanya memakai transkrip VTT/Groq).
2. **Siapkan `.env` aman & jalankan container:**
   ```bash
   cat > .env <<'EOF'
   KLIPKU_GROQ_API_KEY=isi_key_groq
   KLIPKU_GEMINI_API_KEY=isi_key_gemini
   EOF
   chmod 600 .env
   docker compose up -d --build
   ```
3. **Akses aman dari laptop via SSH tunnel (jangan buka port 8765 ke internet):**
   ```bash
   ssh -N -L 8765:127.0.0.1:8765 user@IP_VM
   ```
   Lalu buka `http://127.0.0.1:8765` di browser laptop. Jika YouTube memblokir IP datacenter (*"confirm you're not a bot"*), unggah file video langsung dari UI atau unggah `cookies.txt` (akun sekunder) di **Pengaturan → Cookies YouTube**.
4. **Alternatif tanpa Docker (`venv + systemd`):**
   Pasang `python3-venv ffmpeg fonts-dejavu-core`, buat venv lalu `pip install -r backend/requirements.txt`, jalankan `KLIPKU_PROFILE=cloud-cpu python web.py` di unit systemd dengan `User=klipku`, `CPUQuota=150%`, `MemoryMax=3G`, `Nice=5`.
5. **Benchmark nyata di VM (B1–B5):**
   ```bash
   python scripts/benchmark_cloud_cpu.py --out docs/benchmarks/ubuntu-cloud-cpu.md
   ```
