# Auto YouTube Shorts

## Struktur
    .
    ├── main.py
    ├── requirements.txt
    ├── README.md
    └── .github/workflows/auto_youtube.yml

## 1. Repo
Buat repo GitHub (disarankan private), unggah semua file dengan struktur di atas.

## 2. YouTube OAuth (sekali saja, cukup lewat browser)
1. Di console.cloud.google.com buat project, aktifkan **YouTube Data API v3**.
2. Atur OAuth consent screen (External), lalu ubah publishing status ke **In production**.
   Jika tetap "Testing", refresh token kedaluwarsa setelah 7 hari.
3. Buat OAuth Client ID tipe **Web application**, redirect URI:
   `https://developers.google.com/oauthplayground`
4. Buka OAuth Playground, klik ikon gerigi, centang **Use your own OAuth credentials**,
   isi Client ID dan Secret.
5. Scope: `https://www.googleapis.com/auth/youtube.upload`. Authorize, pilih channel,
   lalu **Exchange authorization code for tokens**. Salin refresh token.

## 3. Secrets (Settings > Secrets and variables > Actions)
| Secret | Wajib |
|---|---|
| ANTHROPIC_API_KEY (atau GEMINI_API_KEY / GROQ_API_KEY) | ya |
| POLLINATIONS_API_KEY (dari enter.pollinations.ai) | sangat disarankan |
| YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN | ya |

## 4. Variables (opsional, tab Variables)
| Variable | Default |
|---|---|
| LLM_PROVIDER | claude (atau gemini, groq) |
| LLM_MODEL | sesuai provider |
| NICHE | fakta sains yang mengejutkan |
| TTS_VOICE | id-ID-ArdiNeural (atau id-ID-GadisNeural) |
| YOUTUBE_PRIVACY | private (atau unlisted, public) |

## 5. Uji
Tab Actions > Auto YouTube Shorts > Run workflow, centang **dry_run**.
Unduh artifact `hasil-shorts` dan periksa videonya. Jika bagus, jalankan lagi tanpa dry_run.

## Catatan
- Upload dari project API yang belum diaudit Google dikunci ke **private**, walau diminta unlisted/public.
- Claude API berbayar. Pollinations memakai sistem kredit; cek kuota akun Anda.
- Jadwal cron GitHub bisa terlambat beberapa menit atau lebih.
- Periksa fakta sebelum mempublikasikan. Konten massal yang repetitif berisiko ditolak monetisasi.
