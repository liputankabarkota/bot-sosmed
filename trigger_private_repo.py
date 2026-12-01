#!/usr/bin/env python3
"""
Mengirim sinyal repository_dispatch dari Repo 1 (Public) ke Repo 2 (Private)
setelah poster baru berhasil di-push ke GitHub sehingga URL gambar sudah aktif.
"""

import json
import os
import sys
import time
from pathlib import Path

import requests

QUEUE_FILE = Path("/tmp/new_posts_queue.json")
PRIVATE_REPO = os.environ.get("PRIVATE_REPO", "").strip()
PRIVATE_REPO_TOKEN = os.environ.get("PRIVATE_REPO_TOKEN", "").strip()


def main() -> int:
    if not PRIVATE_REPO or not PRIVATE_REPO_TOKEN:
        print("[Dispatch] PRIVATE_REPO atau PRIVATE_REPO_TOKEN belum diisi. Dilewati.")
        return 0

    if not QUEUE_FILE.exists():
        print("[Dispatch] Tidak ada antrean berita baru.")
        return 0

    items = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
    if not items:
        print("[Dispatch] Antrean kosong.")
        return 0

    api_url = f"https://api.github.com/repos/{PRIVATE_REPO}/dispatches"
    headers = {
        "Authorization": f"Bearer {PRIVATE_REPO_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    for idx, item in enumerate(items):
        payload = {
            "event_type": "post_social",
            "client_payload": {
                "title": item["title"],
                "link": item["link"],
                "image_url": item["image_url"],
                "caption": item["caption"],
            },
        }
        resp = requests.post(api_url, headers=headers, json=payload, timeout=20)
        if resp.status_code == 204:
            print(f"[Dispatch] Berhasil memicu Repo Private ({PRIVATE_REPO}) untuk: {item['title']}")
        else:
            print(f"[Dispatch] Gagal ({resp.status_code}): {resp.text[:250]}")
        if idx < len(items) - 1:
            time.sleep(5)

    return 0


if __name__ == "__main__":
    sys.exit(main())
