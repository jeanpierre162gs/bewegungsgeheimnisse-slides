#!/usr/bin/env python3
"""Veröffentlicht die für heute geplanten Posts (je Lauf einen) als Carousel auf Instagram.

STATUS: nach der Meta-Dokumentation vom 19.12.2026 geschrieben, noch NICHT
gegen die echte Schnittstelle getestet. Der erste Lauf mit --dry-run und
danach ein echter Testpost sind der Test.

Weg: Instagram API mit Unified Login (Host graph.facebook.com, Systemnutzer-Token).
Ablauf laut Dokumentation:
  1. je Bild ein Container:  POST /<IG_ID>/media  image_url, is_carousel_item=true
  2. Carousel-Container:     POST /<IG_ID>/media  media_type=CAROUSEL, children, caption
  3. Status abfragen:        GET  /<CONTAINER>?fields=status_code  bis FINISHED
  4. veröffentlichen:        POST /<IG_ID>/media_publish  creation_id
Nur JPEG wird angenommen. Die Bilder müssen öffentlich abrufbar sein.

Liegt im Ordner eine reel.mp4, erscheint der Post stattdessen als Reel (Doku gelesen am
01.01.2027, noch NICHT gegen die echte Schnittstelle getestet): Container mit
media_type=REELS und upload_type=resumable, Datei an rupload.facebook.com, dann Schritte 3 und 4.

Dieses Skript liegt im ÖFFENTLICHEN Slides-Repo und liest nur dessen Inhalt:
    posts/<datum>-<id>-<slug>/00.jpg ... NN.jpg, caption.txt, post.json

Umgebungsvariablen:
    IG_USER_ID        Instagram-Konto-ID (Secret)
    IG_ACCESS_TOKEN   langlebiges Zugriffstoken (Secret)
    PUBLIC_BASE_URL   z. B. https://raw.githubusercontent.com/<konto>/<repo>/main
    IG_API_VERSION    Standard v27.0 (Version aus den Beispielen der Dokumentation)
    IG_API_HOST       Standard graph.facebook.com (Systemnutzer-Token aus Unified Login)
    POST_HOURS        Stunden in Europe/Berlin, ab denen je ein Post fällig ist (Standard 12,18)
"""
import datetime
import json
import os
import sys
import time
from zoneinfo import ZoneInfo

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(ROOT, "posts")
HOST = "https://" + os.environ.get("IG_API_HOST", "graph.facebook.com")   # Unified Login, am 19.12.2026 geprüft
VERSION = os.environ.get("IG_API_VERSION", "v27.0")
DRY = "--dry-run" in sys.argv
FORCE_TIME = "--ignore-time" in sys.argv


def api(method, path, token, **params):
    if DRY:
        shown = {k: (v if len(str(v)) < 90 else str(v)[:90] + "...") for k, v in params.items()}
        print(f"[dry-run] {method} {path} {shown}")
        return {"id": "DRY", "status_code": "FINISHED"}
    r = requests.request(method, f"{HOST}/{VERSION}/{path}",
                         headers={"Authorization": f"Bearer {token}"}, data=params if method == "POST" else None,
                         params=params if method == "GET" else None, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:600]}")
    return r.json()


def reel_container(ig_id, token, video, caption):
    """Legt den Reel-Container an und lädt die Datei direkt hoch. KI-Hinweis wie beim Carousel."""
    groesse = os.path.getsize(video)
    cid = api("POST", f"{ig_id}/media", token, media_type="REELS", upload_type="resumable",
              caption=caption, is_ai_generated="true")["id"]
    if DRY:
        print(f"[dry-run] Upload {os.path.basename(video)} ({groesse} Bytes)")
        return cid
    with open(video, "rb") as f:
        r = requests.post(f"https://rupload.facebook.com/ig-api-upload/{VERSION}/{cid}", data=f, timeout=300,
                          headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(groesse)})
    if r.status_code != 200 or not r.json().get("success"):
        raise RuntimeError(f"Reel-Upload: {r.status_code} {r.text[:600]}")
    return cid


def check():
    """Prüft Token und Konto, ohne etwas zu posten. Gibt nie das Token aus."""
    ig_id = os.environ.get("IG_USER_ID", "")
    token = os.environ.get("IG_ACCESS_TOKEN", "")
    if not (ig_id and token):
        sys.exit("IG_USER_ID oder IG_ACCESS_TOKEN fehlt.")
    ok = False
    for host in ("graph.facebook.com", "graph.instagram.com"):
        for path, params in ((ig_id, {"fields": "username"}),
                             (f"{ig_id}/content_publishing_limit", {"fields": "quota_usage,config"})):
            try:
                r = requests.get(f"https://{host}/{VERSION}/{path}", params=params,
                                 headers={"Authorization": f"Bearer {token}"}, timeout=60)
                body = r.text[:400].replace(token, "***")
                print(f"{host} /{path.replace(ig_id, '<IG_ID>')}: {r.status_code} {body}")
                ok = ok or (r.status_code == 200 and path == ig_id)
            except requests.RequestException as e:
                print(f"{host}: Verbindungsfehler {type(e).__name__}")
    if not ok:
        sys.exit("Zugang funktioniert auf keinem der beiden Hosts.")


def find_todays_post(today):
    if not os.path.isdir(POSTS):
        return None
    offen = []
    for name in sorted(os.listdir(POSTS)):
        meta_path = os.path.join(POSTS, name, "post.json")
        if not name.startswith(today) or not os.path.exists(meta_path):
            continue
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("media_id"):
            continue                      # schon gepostet
        if meta.get("hold"):
            print(f"{name}: zurückgehalten ({meta['hold']})")
            continue
        offen.append((meta.get("slot", 9), name, meta_path, meta))
    # Reihenfolge am Tag: Feld "slot" (1 = mittags, 2 = abends), sonst nach Nummer
    return min(offen, key=lambda o: o[:2])[1:] if offen else None


def due_count(hour, hours):
    """Wie viele Posts bis zu dieser Stunde heute erschienen sein sollen."""
    return sum(hour >= h for h in hours)


def count_posted(today):
    """Wie viele der für heute geplanten Posts schon veröffentlicht sind."""
    n = 0
    for name in (os.listdir(POSTS) if os.path.isdir(POSTS) else []):
        meta_path = os.path.join(POSTS, name, "post.json")
        if name.startswith(today) and os.path.exists(meta_path):
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
            # Zusatzposts ("extra") zählen nicht, sonst fiele der Post um 18:00 aus
            n += bool(meta.get("media_id")) and not meta.get("extra")
    return n


def main():
    if "--check" in sys.argv:
        check()
        return
    now = datetime.datetime.now(ZoneInfo("Europe/Berlin"))
    today = now.strftime("%Y-%m-%d")
    hours = [int(h) for h in os.environ.get("POST_HOURS", "12,18").split(",")]
    due, posted = due_count(now.hour, hours), count_posted(today)
    if not FORCE_TIME and posted >= due:
        print(f"Jetzt ist nichts fällig ({now:%H:%M} Berlin, {posted} gepostet, {due} bis jetzt vorgesehen).")
        return
    found = find_todays_post(today)
    if not found:
        print("Für heute ist nichts geplant oder schon alles gepostet.")
        return
    name, meta_path, meta = found
    ig_id = os.environ.get("IG_USER_ID", "DRY" if DRY else "")
    token = os.environ.get("IG_ACCESS_TOKEN", "DRY" if DRY else "")
    base = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    if not (ig_id and token and base):
        sys.exit("IG_USER_ID, IG_ACCESS_TOKEN oder PUBLIC_BASE_URL fehlt.")

    folder = os.path.join(POSTS, name)
    with open(os.path.join(folder, "caption.txt"), encoding="utf-8") as f:
        caption = f.read().strip()

    video = os.path.join(folder, "reel.mp4")
    if os.path.exists(video):
        container = reel_container(ig_id, token, video, caption)
    else:
        images = sorted(f for f in os.listdir(folder) if f.endswith(".jpg"))
        if not 2 <= len(images) <= 10:
            sys.exit(f"{name}: {len(images)} Bilder, erwartet 2 bis 10.")
        urls = [f"{base}/posts/{name}/{img}" for img in images]
        if not DRY:
            for u in urls:                    # Meta lädt die Bilder selbst, also müssen sie erreichbar sein
                h = requests.head(u, timeout=60, allow_redirects=True)
                if h.status_code != 200:
                    sys.exit(f"Bild nicht öffentlich erreichbar ({h.status_code}): {u}")
        children = [api("POST", f"{ig_id}/media", token, image_url=u, is_carousel_item="true")["id"] for u in urls]
        container = api("POST", f"{ig_id}/media", token, media_type="CAROUSEL",
                       children=",".join(children), caption=caption, is_ai_generated="true")["id"]

    for _ in range(10):                   # Dokumentation: höchstens einmal pro Minute, höchstens 5 Minuten
        status = api("GET", container, token, fields="status_code").get("status_code")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            sys.exit(f"Container-Status {status}. Nicht veröffentlicht.")
        time.sleep(30)
    else:
        sys.exit("Container wurde nicht rechtzeitig fertig. Nicht veröffentlicht.")

    media_id = api("POST", f"{ig_id}/media_publish", token, creation_id=container)["id"]
    print(f"Veröffentlicht: {name} -> Media-ID {media_id}")
    if not DRY:
        meta["media_id"] = media_id
        meta["posted_at"] = now.isoformat(timespec="seconds")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
            f.write("\n")


if __name__ == "__main__":
    main()
