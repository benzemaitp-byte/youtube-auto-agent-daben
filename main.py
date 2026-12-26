"""Pipeline YouTube Shorts otomatis: LLM -> TTS -> gambar -> video -> upload."""
import asyncio
import json
import logging
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

import edge_tts
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("shorts")


def env(name, default=None):
    # GitHub Actions mengisi variabel yang belum diset dengan string kosong
    return os.getenv(name) or default


def require(name):
    value = env(name)
    if not value:
        raise RuntimeError(f"Environment variable {name} belum diisi (cek GitHub Secrets).")
    return value


OUT = Path("output")
HISTORY = Path("history.txt")
NICHE = env("NICHE", "fakta sains yang mengejutkan")
VOICE = env("TTS_VOICE", "id-ID-ArdiNeural")  # alternatif: id-ID-GadisNeural
PROVIDER = env("LLM_PROVIDER", "claude").lower()
DEFAULT_MODELS = {
    "claude": "claude-haiku-5-5",
    "gemini": "gemini-flash-latest",
    "groq": "openai/gpt-oss-120b",
}


def retry(func, label, attempts=3, delay=10):
    for i in range(1, attempts + 1):
        try:
            return func()
        except Exception as e:
            log.warning("%s gagal (percobaan %d/%d): %s", label, i, attempts, e)
            if i == attempts:
                raise RuntimeError(f"{label} gagal setelah {attempts} percobaan: {e}") from e
            time.sleep(delay * i)


def post_json(url, headers, payload):
    r = requests.post(url, headers=headers, json=payload, timeout=120)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


# ---------- 1. LLM ----------
def call_llm(prompt):
    if PROVIDER not in DEFAULT_MODELS:
        raise RuntimeError("LLM_PROVIDER harus claude, gemini, atau groq.")
    model = env("LLM_MODEL", DEFAULT_MODELS[PROVIDER])

    if PROVIDER == "claude":
        data = post_json(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": require("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"},
            {"model": model, "max_tokens": 8000,
             "messages": [{"role": "user", "content": prompt}]},
        )
        return "".join(b["text"] for b in data["content"] if b["type"] == "text")

    if PROVIDER == "gemini":
        data = post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            {"x-goog-api-key": require("GEMINI_API_KEY")},
            {"contents": [{"parts": [{"text": prompt}]}],
             "generationConfig": {"responseMimeType": "application/json"}},
        )
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])

    data = post_json(
        "https://api.groq.com/openai/v1/chat/completions",
        {"Authorization": f"Bearer {require('GROQ_API_KEY')}"},
        {"model": model, "messages": [{"role": "user", "content": prompt}],
         "response_format": {"type": "json_object"}},
    )
    return data["choices"][0]["message"]["content"]


def generate_content():
    used = HISTORY.read_text(encoding="utf-8").splitlines()[-50:] if HISTORY.exists() else []
    prompt = f"""Buat konten YouTube Shorts berbahasa Indonesia untuk niche: {NICHE}.
Jangan mengulang topik berikut: {used}
Hanya sampaikan fakta yang mapan, jangan mengarang angka atau kutipan.
Balas HANYA JSON valid dengan kunci:
"topic": string,
"script": naskah narasi 75-95 kata (30-45 detik), hook kuat di kalimat pertama, tanpa emoji/markdown/petunjuk adegan,
"title": judul SEO maksimal 90 karakter,
"description": deskripsi 2-3 kalimat plus 3-5 hashtag,
"tags": array 5-10 string,
"image_prompts": array tepat 4 prompt gambar dalam bahasa Inggris, komposisi vertikal 9:16, tanpa teks di gambar."""

    def attempt():
        raw = call_llm(prompt)
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"LLM tidak membalas JSON: {raw[:200]}")
        data = json.loads(match.group())
        missing = [k for k in ("topic", "script", "title", "description", "image_prompts") if not data.get(k)]
        if missing:
            raise ValueError(f"Kunci JSON hilang: {missing}")
        if len(data["image_prompts"]) != 4:
            raise ValueError("image_prompts harus berjumlah 4")
        words = len(data["script"].split())
        if not 60 <= words <= 110:
            raise ValueError(f"Panjang naskah {words} kata, di luar batas")
        return data

    return retry(attempt, "Pembuatan naskah")


# ---------- 2. TTS + subtitle ----------
async def _tts(text, path):
    communicate = edge_tts.Communicate(text, VOICE, boundary="WordBoundary")
    words = []
    with open(path, "wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7  # satuan 100 nanodetik
                words.append((start, start + chunk["duration"] / 1e7, chunk["text"]))
    if not words:
        raise RuntimeError("edge-tts tidak mengirim data waktu kata")
    return words


def make_audio(text, path):
    return retry(lambda: asyncio.run(_tts(text, path)), "Text-to-speech")


def ass_time(seconds):
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def make_subtitles(words, path, per_line=3):
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: Main,DejaVu Sans,82,&H00FFFFFF,&H00000000,-1,1,7,2,5,80,80,0

[Events]
Format: Layer, Start, End, Style, Text
"""
    groups = [words[i:i + per_line] for i in range(0, len(words), per_line)]
    lines = []
    for i, group in enumerate(groups):
        end = groups[i + 1][0][0] if i + 1 < len(groups) else group[-1][1]
        text = " ".join(w[2] for w in group).replace("{", "").replace("}", "").replace("\\", "")
        lines.append(f"Dialogue: 0,{ass_time(group[0][0])},{ass_time(end)},Main,{text}")
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


# ---------- 3. Gambar ----------
def download_image(prompt, path):
    key = env("POLLINATIONS_API_KEY")
    encoded = quote(f"{prompt}, vertical 9:16, no text", safe="")

    def attempt():
        params = {"width": 1080, "height": 1920, "model": env("IMAGE_MODEL", "flux"),
                  "seed": random.randint(1, 999999)}
        if key:
            url = f"https://gen.pollinations.ai/image/{encoded}"
            headers = {"Authorization": f"Bearer {key}"}
        else:  # endpoint lama: dibatasi ketat dan bisa berhenti sewaktu-waktu
            url = f"https://image.pollinations.ai/prompt/{encoded}"
            headers = {}
        r = requests.get(url, params=params, headers=headers, timeout=180)
        if not r.ok or not r.headers.get("content-type", "").startswith("image/"):
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
        path.write_bytes(r.content)

    retry(attempt, f"Unduh {path.name}", attempts=4, delay=20)


# ---------- 4. Video ----------
def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def render_video(images, audio, subs, output):
    """Semua file harus berada di folder yang sama."""
    duration = probe_duration(audio) + 0.3
    part = duration / len(images)
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for img in images:
        cmd += ["-loop", "1", "-framerate", "30", "-t", f"{part:.3f}", "-i", img.name]
    cmd += ["-i", audio.name]
    n = len(images)
    chains = [
        f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[v{i}]"
        for i in range(n)
    ]
    joined = "".join(f"[v{i}]" for i in range(n))
    chains.append(f"{joined}concat=n={n}:v=1:a=0,ass={subs.name}[v]")
    cmd += ["-filter_complex", ";".join(chains), "-map", "[v]", "-map", f"{n}:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-t", f"{duration:.3f}",
            "-movflags", "+faststart", output.name]
    result = subprocess.run(cmd, cwd=output.parent, capture_output=True, text=True, timeout=900)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg gagal: {result.stderr[-1500:]}")


# ---------- 5. Upload ----------
def upload_youtube(video, content):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    privacy = env("YOUTUBE_PRIVACY", "private")
    if privacy not in ("private", "unlisted", "public"):
        raise RuntimeError("YOUTUBE_PRIVACY harus private, unlisted, atau public")

    creds = Credentials(
        token=None,
        refresh_token=require("YOUTUBE_REFRESH_TOKEN"),
        client_id=require("YOUTUBE_CLIENT_ID"),
        client_secret=require("YOUTUBE_CLIENT_SECRET"),
        token_uri="https://oauth2.googleapis.com/token",
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

    clean = lambda s: str(s).replace("<", "").replace(">", "")
    body = {
        "snippet": {
            "title": clean(content["title"])[:100],
            "description": clean(content["description"]).encode()[:4900].decode(errors="ignore"),
            "tags": [clean(t) for t in content.get("tags", [])][:10],
            "categoryId": env("YOUTUBE_CATEGORY_ID", "27"),
            "defaultLanguage": "id",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,  # gambar & suara buatan AI
        },
    }
    request = youtube.videos().insert(
        part="snippet,status", body=body,
        media_body=MediaFileUpload(str(video), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True),
    )
    response, failures = None, 0
    while response is None:
        try:
            _, response = request.next_chunk()
        except (HttpError, ConnectionError, TimeoutError) as e:
            status = getattr(getattr(e, "resp", None), "status", None)
            failures += 1
            if (status and status < 500) or failures > 5:
                raise RuntimeError(f"Upload gagal: {e}") from e
            time.sleep(2 ** failures)
    return response["id"]


def main():
    OUT.mkdir(exist_ok=True)
    log.info("1/5 Membuat naskah (%s)", PROVIDER)
    content = generate_content()
    (OUT / "content.json").write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Topik: %s", content["topic"])

    log.info("2/5 Membuat audio")
    audio, subs = OUT / "voice.mp3", OUT / "subs.ass"
    make_subtitles(make_audio(content["script"], audio), subs)
    seconds = probe_duration(audio)
    log.info("Durasi audio: %.1f detik", seconds)
    if not 25 <= seconds <= 55:
        raise RuntimeError(f"Durasi {seconds:.1f} detik di luar rentang 25-55 detik")

    log.info("3/5 Mengunduh gambar")
    images = []
    for i, prompt in enumerate(content["image_prompts"], 1):
        path = OUT / f"image_{i}.jpg"
        download_image(prompt, path)
        images.append(path)
        if not env("POLLINATIONS_API_KEY"):
            time.sleep(16)

    log.info("4/5 Merender video")
    video = OUT / "short.mp4"
    render_video(images, audio, subs, video)

    if env("DRY_RUN", "false").lower() == "true":
        log.info("DRY_RUN aktif: upload dilewati")
        return
    log.info("5/5 Upload ke YouTube")
    video_id = upload_youtube(video, content)
    log.info("Berhasil: https://youtube.com/shorts/%s", video_id)
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(content["topic"].replace("\n", " ") + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log.error("Pipeline berhenti: %s", e, exc_info=True)
        sys.exit(1)
