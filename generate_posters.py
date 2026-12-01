#!/usr/bin/env python3
"""
Repo 1 (PUBLIC): Auto Poster Generator untuk Liputan KabarKota
Blogger -> GitHub Actions -> Ollama (gemma3:4b) -> Telegram -> Antrean trigger Repo 2 (PRIVATE)
"""

import argparse
import html
import json
import os
import re
import sys
from datetime import datetime
from io import BytesIO
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont, ImageOps

# Konfigurasi default
BLOG_URL = os.environ.get("BLOG_URL", "https://www.liputankabarkota.com").rstrip("/")
ARTICLE_URL = os.environ.get("ARTICLE_URL", "").strip()
MAX_RESULTS = int(os.environ.get("MAX_RESULTS", "10"))
PUBLIC_REPO = os.environ.get("GITHUB_REPOSITORY", "liputankabarkota/bot-sosmed").strip()
TEMPLATE_PATH = Path("template.png")
POSTERS_DIR = Path("posters")
PROCESSED_FILE = Path("processed.json")
GALLERY_FILE = POSTERS_DIR / "gallery.json"
QUEUE_FILE = Path("/tmp/new_posts_queue.json")

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "gemma3:4b").strip()
OLLAMA_TIMEOUT = int(os.environ.get("OLLAMA_TIMEOUT", "240"))

# Koordinat presisi sesuai Liputan KabarKota News Template sosed.psd (941 x 1238)
CANVAS_W, CANVAS_H = 941, 1238
PHOTO_BOX = (0, 200, 941, 610)  # x, y, w, h
TITLE_CX, TITLE_CY = 466, 860
TITLE_MAX_W, TITLE_MAX_H = 740, 112

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}

FONT_CANDIDATES = [
    "fonts/RobotoCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/roboto/unhinted/RobotoCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/roboto/RobotoCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf",
    "/usr/share/fonts/truetype/roboto/Roboto-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def find_font_path() -> str:
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return path
    return ""


def load_font(font_path: str, size: int) -> ImageFont.FreeTypeFont:
    if font_path:
        return ImageFont.truetype(font_path, size=size)
    return ImageFont.load_default()


def slugify(text: str, max_len: int = 55) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s or "berita")[:max_len].strip("-")


def normalize_article_text(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines)


def clean_summary(raw_text: str, max_chars: int = 380) -> str:
    text = re.sub(r"\s+", " ", html.unescape(raw_text or "")).strip()
    if not text:
        return ""

    text = re.sub(r"^LIPUTAN\s+KABAR\s*KOTA(\s+[A-Z]+)?\s*[–—\-:]\s*", "", text, flags=re.I).strip()
    text = re.sub(r"\s*Sumber\s*:.*$", "", text, flags=re.I).strip()

    if len(text) <= max_chars:
        return text

    snippet = text[:max_chars]
    last_dot = snippet.rfind(". ")
    if last_dot >= 160:
        return snippet[: last_dot + 1].strip()

    last_space = snippet.rfind(" ")
    if last_space > 0:
        snippet = snippet[:last_space]
    return snippet.rstrip(" ,;:-") + "..."


def extract_article_body_from_html(page_html: str) -> str:
    """Ambil teks berita persis dari <div class="lkk-article-body post-body entry-content" itemprop="articleBody">."""
    if not page_html:
        return ""

    soup = BeautifulSoup(page_html, "html.parser")
    body = (
        soup.select_one('div.lkk-article-body[itemprop="articleBody"]')
        or soup.select_one("div.lkk-article-body")
        or soup.select_one('div.post-body.entry-content[itemprop="articleBody"]')
        or soup.select_one("div.post-body.entry-content")
        or soup.select_one('[itemprop="articleBody"]')
    )

    if body is not None:
        for tag in body.select("script, style, ins, iframe, noscript, .adsbygoogle, .baca-juga, .related-posts"):
            tag.decompose()
        full_text = normalize_article_text(body.get_text(separator="\n"))
        if len(full_text) >= 60:
            return full_text

    for tag in soup.select("script, style, noscript, iframe"):
        tag.decompose()
    meta_desc = soup.select_one('meta[property="og:description"]') or soup.select_one('meta[name="description"]')
    if meta_desc and meta_desc.get("content"):
        return normalize_article_text(meta_desc["content"])
    return normalize_article_text(soup.get_text(separator="\n"))


def fetch_article_body_from_url(article_url: str) -> str:
    if not article_url:
        return ""
    try:
        resp = requests.get(article_url, headers=HEADERS, timeout=25)
        if resp.ok:
            return extract_article_body_from_html(resp.text)
    except Exception as exc:
        print(f"  [Info] Gagal mengambil halaman artikel ({exc})")
    return ""


def generate_summary_ollama(title: str, full_text: str) -> str:
    """Buat ringkasan 1 paragraf akurat & natural dengan Ollama (gemma3:4b)."""
    fallback = clean_summary(full_text, max_chars=380)
    if not full_text.strip():
        return ""

    print(f"  [Info] Panjang teks articleBody: {len(full_text)} karakter")

    prompt = (
        "Kamu adalah editor media sosial untuk portal berita Liputan KabarKota.\n"
        "Sunting dan ringkas isi berita di bawah ini menjadi TEPAT 1 paragraf singkat yang simpel "
        "(2 sampai 3 kalimat, maksimal 360 karakter) untuk caption Telegram dan media sosial.\n"
        "Aturan WAJIB:\n"
        "1. Gunakan HANYA fakta yang tertulis di dalam isi berita. DILARANG menambah nama, angka, tanggal, lokasi, atau kesimpulan yang tidak ada di berita.\n"
        "2. Gunakan bahasa Indonesia jurnalistik yang natural, manusiawi, mengalir, dan enak dibaca.\n"
        "3. Tulis langsung sebagai 1 paragraf utuh (tanpa poin-poin, tanpa awalan 'LIPUTAN KABAR KOTA ... -', tanpa kata 'Ringkasan:', tanpa tulisan 'Sumber : ...', dan tanpa tanda kutip pembuka).\n"
        "4. Jangan sekadar menyalin judul mentah-mentah, dan jangan gunakan hashtag atau emoji.\n\n"
        f"Judul Berita: {title}\n\n"
        f"Isi Berita Lengkap:\n{full_text[:6000]}\n\n"
        "Tulis ringkasan 1 paragraf sekarang:"
    )

    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.2, "top_p": 0.85, "num_predict": 200},
    }

    try:
        resp = requests.post(f"{OLLAMA_HOST}/api/generate", json=payload, timeout=OLLAMA_TIMEOUT)
        if resp.ok:
            data = resp.json()
            ai_text = (data.get("response") or "").strip()
            ai_text = re.sub(r"^(ringkasan|berikut\s+ringkasan[^:]*)\s*:\s*", "", ai_text, flags=re.I)
            ai_text = re.sub(r"\s+", " ", ai_text).strip(' "\'')
            if len(ai_text) >= 40:
                print(f"  [Ollama:{OLLAMA_MODEL}] Ringkasan berhasil dibuat ({len(ai_text)} karakter).")
                return ai_text
        else:
            print(f"  [Ollama] Gagal ({resp.status_code}): {resp.text[:160]}")
    except Exception as exc:
        print(f"  [Ollama] Error ({exc}), memakai ringkasan standar.")

    return fallback


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    words = text.strip().split()
    lines, current = [], ""
    for word in words:
        test = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if (bbox[2] - bbox[0]) <= max_w:
            current = test
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def render_poster(photo_img: Image.Image, title: str, output_path: Path, template_path: Path = TEMPLATE_PATH) -> Path:
    if not template_path.exists():
        raise FileNotFoundError(f"Template tidak ditemukan: {template_path}")

    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (20, 30, 48, 255))

    px, py, pw, ph = PHOTO_BOX
    photo_rgb = ImageOps.exif_transpose(photo_img).convert("RGBA")
    cropped = ImageOps.fit(photo_rgb, (pw, ph), method=Image.Resampling.LANCZOS, centering=(0.5, 0.30))
    canvas.paste(cropped, (px, py))

    template = Image.open(template_path).convert("RGBA")
    if template.size != (CANVAS_W, CANVAS_H):
        template = template.resize((CANVAS_W, CANVAS_H), Image.Resampling.LANCZOS)
    canvas.alpha_composite(template)

    draw = ImageDraw.Draw(canvas)
    font_path = find_font_path()
    clean_title = re.sub(r"\s+", " ", html.unescape(title)).strip()

    chosen_font = None
    chosen_lines = []
    line_height = 0

    for size in range(42, 18, -2):
        font = load_font(font_path, size)
        lines = wrap_text(draw, clean_title, font, TITLE_MAX_W)
        lh = int(size * 1.18)
        if len(lines) * lh <= TITLE_MAX_H:
            chosen_font = font
            chosen_lines = lines
            line_height = lh
            break

    if chosen_font is None:
        chosen_font = load_font(font_path, 20)
        chosen_lines = wrap_text(draw, clean_title, chosen_font, TITLE_MAX_W)[:4]
        line_height = 24

    total_h = len(chosen_lines) * line_height
    start_y = TITLE_CY - total_h / 2 + line_height / 2

    for idx, line in enumerate(chosen_lines):
        y = start_y + idx * line_height
        draw.text((TITLE_CX, y), line, font=chosen_font, fill=(15, 23, 42, 255), anchor="mm")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(output_path, "JPEG", quality=95, optimize=True)
    return output_path


def upgrade_blogger_image_url(url: str) -> str:
    if not url:
        return ""
    url = re.sub(r"/s\d+(-[a-z0-9-]+)?/", "/s1600/", url)
    url = re.sub(r"/w\d+-h\d+(-[a-z0-9-]+)?/", "/s1600/", url)
    return url


def fetch_article_from_url(article_url: str) -> dict | None:
    resp = requests.get(article_url, headers=HEADERS, timeout=25)
    resp.raise_for_status()
    page = resp.text
    soup = BeautifulSoup(page, "html.parser")

    og_title = soup.select_one('meta[property="og:title"]')
    title = (og_title.get("content") if og_title else "") or (soup.title.string if soup.title and soup.title.string else "")
    title = re.sub(r"\s*[-|]\s*Liputan\s*KabarKota.*$", "", html.unescape(title).strip(), flags=re.I).strip()

    og_img = soup.select_one('meta[property="og:image"]')
    img_url = upgrade_blogger_image_url(og_img.get("content", "") if og_img else "")
    full_text = extract_article_body_from_html(page)

    if not title or not img_url:
        return None

    return {
        "id": article_url,
        "title": title,
        "full_text": full_text,
        "link": article_url,
        "image": img_url,
        "published": datetime.now().strftime("%Y-%m-%d"),
    }


def fetch_blogger_posts(blog_url: str, max_results: int = 10) -> list[dict]:
    feed_url = f"{blog_url}/feeds/posts/default?alt=json&max-results={max_results}"
    resp = requests.get(feed_url, headers=HEADERS, timeout=25)
    resp.raise_for_status()
    data = resp.json()

    posts = []
    for entry in data.get("feed", {}).get("entry", []):
        post_id = entry.get("id", {}).get("$t", "")
        title = entry.get("title", {}).get("$t", "").strip()
        published = entry.get("published", {}).get("$t", "")[:10] or datetime.now().strftime("%Y-%m-%d")

        link = ""
        for l in entry.get("link", []):
            if l.get("rel") == "alternate":
                link = l.get("href", "")
                break

        raw_body = entry.get("content", {}).get("$t", "") or entry.get("summary", {}).get("$t", "")
        feed_text = extract_article_body_from_html(raw_body) if raw_body else ""

        img_url = ""
        thumb = entry.get("media$thumbnail", {}).get("url", "")
        if thumb:
            img_url = upgrade_blogger_image_url(thumb)
        else:
            m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', raw_body, re.I)
            if m:
                img_url = upgrade_blogger_image_url(m.group(1))

        if post_id and title and img_url:
            posts.append({
                "id": post_id,
                "title": title,
                "full_text": feed_text,
                "link": link,
                "image": img_url,
                "published": published,
            })
    return posts


def download_image(url: str) -> Image.Image:
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return Image.open(BytesIO(resp.content))


def build_social_caption(title: str, summary: str, link: str, max_len: int = 1024) -> str:
    clean_caption_title = re.sub(r"^Liputan\s+Kabar\s*Kota\s*[-–—:]\s*", "", title, flags=re.I).strip()
    header = f"📰 Liputan Kabar Kota - {clean_caption_title}"
    footer = f"\n\n🔗 Baca selengkapnya:\n{link}"
    if summary:
        max_summary_len = max_len - len(header) - len(footer) - 2
        if max_summary_len > 40:
            trimmed_summary = clean_summary(summary, max_chars=max_summary_len)
            return f"{header}\n\n{trimmed_summary}{footer}"[:max_len]
    return f"{header}{footer}"[:max_len]


def send_to_telegram(image_path: Path, title: str, summary: str, link: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    caption = build_social_caption(title, summary, link, max_len=1024)
    with open(image_path, "rb") as f:
        resp = requests.post(
            api_url,
            data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption[:1024]},
            files={"photo": f},
            timeout=30,
        )
    if resp.ok:
        print(f"  [Telegram] Terkirim: {image_path.name}")
    else:
        print(f"  [Telegram] Gagal ({resp.status_code}): {resp.text[:200]}")


def load_json_file(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def check_has_new_posts() -> bool:
    if ARTICLE_URL:
        return True
    processed = set(load_json_file(PROCESSED_FILE, []))
    posts = fetch_blogger_posts(BLOG_URL, MAX_RESULTS)
    new_posts = [p for p in posts if p["id"] not in processed]
    print(f"Cek cepat: ditemukan {len(new_posts)} artikel baru.")
    return len(new_posts) > 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()

    if args.check_only:
        return 0 if check_has_new_posts() else 2

    processed = set(load_json_file(PROCESSED_FILE, []))
    gallery = load_json_file(GALLERY_FILE, [])
    dispatch_queue = []

    if ARTICLE_URL:
        print(f"Mode artikel tunggal: {ARTICLE_URL}")
        post = fetch_article_from_url(ARTICLE_URL)
        posts = [post] if post else []
        force_process = True
    else:
        print(f"Mengambil feed terbaru dari {BLOG_URL}...")
        posts = fetch_blogger_posts(BLOG_URL, MAX_RESULTS)
        force_process = False

    if not posts:
        print("Tidak ada artikel yang bisa diproses.")
        return 0

    created_count = 0
    for post in posts:
        if not force_process and post["id"] in processed:
            continue

        print(f"Memproses: {post['title']}")
        try:
            photo = download_image(post["image"])
            filename = f"{post['published']}-{slugify(post['title'])}.jpg"
            out_path = POSTERS_DIR / filename
            render_poster(photo, post["title"], out_path)
            print(f"  [OK] Tersimpan: {out_path}")

            page_body = fetch_article_body_from_url(post.get("link", "")) if not force_process else ""
            full_text = page_body if len(page_body) >= 120 else post.get("full_text", "")
            summary = generate_summary_ollama(post["title"], full_text)

            processed.add(post["id"])
            gallery = [g for g in gallery if g.get("file") != f"posters/{filename}"]
            gallery.insert(0, {
                "title": post["title"],
                "summary": summary,
                "link": post["link"],
                "published": post["published"],
                "file": f"posters/{filename}",
            })
            gallery = gallery[:50]

            send_to_telegram(out_path, post["title"], summary, post["link"])

            # Masukkan ke antrean untuk dikirim ke Repo 2 (Private) setelah git push selesai
            raw_image_url = f"https://raw.githubusercontent.com/{PUBLIC_REPO}/main/posters/{filename}"
            dispatch_queue.append({
                "title": post["title"],
                "link": post["link"],
                "image_url": raw_image_url,
                "caption": build_social_caption(post["title"], summary, post["link"], max_len=2000),
            })
            created_count += 1
        except Exception as exc:
            print(f"  [ERROR] Gagal memproses '{post['title']}': {exc}")

    POSTERS_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_FILE.write_text(json.dumps(sorted(processed), indent=2), encoding="utf-8")
    GALLERY_FILE.write_text(json.dumps(gallery, indent=2, ensure_ascii=False), encoding="utf-8")
    QUEUE_FILE.write_text(json.dumps(dispatch_queue, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Selesai. Poster baru dibuat: {created_count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
