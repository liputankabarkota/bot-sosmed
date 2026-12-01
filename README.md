# Panduan Setup 2 Repositori (Public + Private)

Arsitektur ini memisahkan pengolahan data berat (gratis tanpa batas di **Repo Public**) dari akun & cookie Selenium (aman tertutup di **Repo Private**).

---

## Langkah 1 — Buat Repo 2 (PRIVATE)
1. Buat repositori baru di GitHub dengan nama misalnya **`bot-poster-private`** dan pilih **Private**.
2. Ekstrak **`repo2-private-bot-poster.zip`**, lalu unggah seluruh isinya ke repo Private tersebut:
   * `.github/workflows/post-sosmed.yml`
   * `run_post.py`
   * `social_selenium.py`
3. Di Repo Private, buka **Settings → Secrets and variables → Actions → Repository secrets**, tambahkan:
   * `FB_COOKIES_JSON` → JSON hasil ekspor Cookie-Editor dari akun Facebook Profil Anda.
   * `FB_PAGE_URL` *(opsional)* → kosongkan saja (otomatis memakai `https://www.facebook.com/` untuk Facebook Profil langsung).
   * `TIKTOK_COOKIES_JSON` *(opsional)* → JSON hasil ekspor Cookie-Editor dari TikTok Anda.

## Langkah 2 — Buat Token Penghubung (PAT)
1. Di GitHub klik foto profil pojok kanan atas → **Settings** → gulir paling bawah → **Developer settings**.
2. Klik **Personal access tokens → Fine-grained tokens → Generate new token**.
3. Isi nama token (misal `trigger-private-poster`), pilih **Only select repositories** → pilih **`bot-poster-private`**.
4. Pada **Repository permissions**, ubah **Contents** menjadi **Read and write**, lalu klik **Generate token** dan **salin tokennya**.

## Langkah 3 — Update Repo 1 (PUBLIC: `liputankabarkota/bot-sosmed`)
1. Ekstrak **`repo1-public-bot-sosmed.zip`**, lalu unggah/timpa 3 file berikut di repo Public Anda:
   * `.github/workflows/auto-poster.yml`
   * `generate_posters.py`
   * `trigger_private_repo.py`
2. Di Repo Public, buka **Settings → Secrets and variables → Actions → Repository secrets**, tambahkan 2 secret baru:
   * `PRIVATE_REPO` → isi `liputankabarkota/bot-poster-private` (sesuaikan jika nama repo Private Anda berbeda).
   * `PRIVATE_REPO_TOKEN` → tempel token dari Langkah 2.

## Langkah 4 — Uji Coba
Buka tab **Actions** di Repo Public (`bot-sosmed`) → **Run workflow** → tempel 1 link berita di `article_url` → klik **Run workflow**.
1. Repo Public akan membuat poster + ringkasan Ollama + kirim ke Telegram.
2. Begitu selesai, Repo Private otomatis menyala sendiri dan memposting ke **Facebook Profil** & **TikTok**!
