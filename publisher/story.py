#!/usr/bin/env python3
"""Veröffentlicht eine Story (alle Bilder eines Ordners nacheinander) auf Instagram.

Aufruf:
    python publisher/story.py S01-drei-wochen-bett [--dry-run]

Liest stories/<name>/1.jpg, 2.jpg ... und story.json. Alle Container entstehen mit
is_ai_generated=true und müssen fertig sein, bevor das erste Bild erscheint. Jede
Media-ID wird sofort gespeichert; ein zweiter Lauf postet nur, was noch fehlt.
Nutzt Zugang und Umgebungsvariablen von publish.py.
"""
import datetime
import json
import os
import re
import sys
import time
from zoneinfo import ZoneInfo

import requests

from publish import DRY, ROOT, api


def main():
    namen = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(namen) != 1 or not re.fullmatch(r"S\d+-[a-z0-9-]+", namen[0]):
        sys.exit(__doc__)
    ordner = os.path.join(ROOT, "stories", namen[0])
    pfad = os.path.join(ordner, "story.json")
    with open(pfad, encoding="utf-8") as f:
        meta = json.load(f)
    fertig = meta.setdefault("media_ids", {})
    offen = [b for b in sorted(os.listdir(ordner)) if b.endswith(".jpg") and b not in fertig]
    if not offen:
        print("Diese Story ist schon vollständig veröffentlicht.")
        return
    ig_id = os.environ.get("IG_USER_ID", "DRY" if DRY else "")
    token = os.environ.get("IG_ACCESS_TOKEN", "DRY" if DRY else "")
    base = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    if not (ig_id and token and (base or DRY)):
        sys.exit("IG_USER_ID, IG_ACCESS_TOKEN oder PUBLIC_BASE_URL fehlt.")

    container = {}
    for b in offen:
        url = f"{base}/stories/{namen[0]}/{b}"
        if not DRY and requests.head(url, timeout=60, allow_redirects=True).status_code != 200:
            sys.exit(f"Bild nicht öffentlich erreichbar: {url}")
        container[b] = api("POST", f"{ig_id}/media", token, media_type="STORIES",
                           image_url=url, is_ai_generated="true")["id"]
    for b, cid in container.items():
        for _ in range(10):
            status = api("GET", cid, token, fields="status_code").get("status_code")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                sys.exit(f"{b}: Container-Status {status}. Nichts veröffentlicht.")
            time.sleep(30)
        else:
            sys.exit(f"{b}: Container nicht rechtzeitig fertig. Nichts veröffentlicht.")

    for b, cid in container.items():
        mid = api("POST", f"{ig_id}/media_publish", token, creation_id=cid)["id"]
        print(f"Veröffentlicht: {namen[0]}/{b} -> Media-ID {mid}", flush=True)
        if DRY:
            continue
        fertig[b] = mid
        meta["posted_at"] = datetime.datetime.now(ZoneInfo("Europe/Berlin")).isoformat(timespec="seconds")
        with open(pfad, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
            f.write("\n")
    for b, mid in (() if DRY else fertig.items()):
        try:
            info = api("GET", mid, token, fields="permalink,is_ai_generated,media_product_type")
            print(f"{b}: {info.get('media_product_type')}, KI-Hinweis {info.get('is_ai_generated')}, {info.get('permalink')}")
        except RuntimeError as e:
            print(f"{b}: Kontrolle nicht lesbar: {e}")


if __name__ == "__main__":
    main()
