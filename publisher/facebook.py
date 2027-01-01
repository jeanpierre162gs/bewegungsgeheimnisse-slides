#!/usr/bin/env python3
"""Teilt die heute auf Instagram erschienenen Posts auch auf der Facebook-Seite.

Läuft als eigener Schritt NACH dem Instagram-Post und nach dem Zurückschreiben des Status.
Ein Fehler hier kann Instagram deshalb nicht stören. Fehlt ein Post auf Facebook, holt ihn
der nächste Lauf am selben Tag nach.

STATUS: am 27.12.2026 mit Post 001 gegen die echte Seite getestet.

--nur 001 teilt genau einen erschienenen Post, --nur alle reicht alle fehlenden nach, ältester zuerst.

Ablauf laut Dokumentation (Pages API):
  1. Seiten-Token holen:  GET  /<SEITE>?fields=access_token
  2. je Bild hochladen:   POST /<SEITE>/photos  url, published=false
  3. veröffentlichen:     POST /<SEITE>/feed    message, attached_media[n]={"media_fbid": ...}

Umgebungsvariablen: FB_PAGE_ID, FB_ACCESS_TOKEN (Secret), PUBLIC_BASE_URL. Fehlt FB_PAGE_ID, passiert nichts.
"""
import datetime
import json
import os
import sys
from zoneinfo import ZoneInfo

import requests

from publish import HOST, POSTS, VERSION

KI_HINWEIS = "Bilder mit KI erstellt."
DRY = "--dry-run" in sys.argv
NUR = sys.argv[sys.argv.index("--nur") + 1] if "--nur" in sys.argv else ""


def api(method, path, token, **params):
    r = requests.request(method, f"{HOST}/{VERSION}/{path}", headers={"Authorization": f"Bearer {token}"},
                         data=params if method == "POST" else None, params=params if method == "GET" else None,
                         timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:600]}")
    return r.json()


def pruefen(seite):
    """Zeigt Art, Rechte und Seitenzugang der vorhandenen Schlüssel. Postet nichts, zeigt nie einen Schlüssel."""
    for name in ("FB_ACCESS_TOKEN", "IG_ACCESS_TOKEN"):
        token = os.environ.get(name, "")
        if not token:
            print(f"{name}: nicht hinterlegt")
            continue
        try:
            d = api("GET", "debug_token", token, input_token=token)["data"]
            print(f"{name}: Art {d.get('type')}, gültig {d.get('is_valid')}, läuft ab {d.get('expires_at')}, "
                  f"Rechte {', '.join(sorted(d.get('scopes', [])))}")
        except RuntimeError as e:
            print(f"{name}: Rechte nicht lesbar: {str(e).replace(token, '***')}")
        try:
            s = api("GET", seite, token, fields="name,access_token")
            print(f"{name}: Seite {s.get('name')}, Seiten-Schlüssel {'vorhanden' if s.get('access_token') else 'fehlt'}")
        except RuntimeError as e:
            print(f"{name}: kein Zugang zur Seite: {str(e).replace(token, '***')}")


def offene(today):
    """Posts von heute (mit --nur genau einer, mit --nur alle jeder), die auf Instagram erschienen sind und auf Facebook noch fehlen."""
    out = []
    for name in sorted(os.listdir(POSTS)):
        path = os.path.join(POSTS, name, "post.json")
        passt = NUR in ("alle", name[11:14]) if NUR else name.startswith(today)
        if not passt or not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("reel"):
            continue                      # auf Facebook bleiben es Kacheln (JP 27.12.2026)
        if meta.get("media_id") and not meta.get("fb_post_id"):
            zuerst = meta.get("posted_at", "") if NUR == "alle" else meta.get("slot", 9)
            out.append((zuerst, name, path, meta))
    return sorted(out, key=lambda o: o[:2])


def text_fuer(name):
    """Bildtext wie auf Instagram, der KI-Hinweis steht vor den Hashtags."""
    with open(os.path.join(POSTS, name, "caption.txt"), encoding="utf-8") as f:
        text = f.read().strip()
    kopf, trenner, tags = text.rpartition("\n\n#")
    return f"{kopf}\n\n{KI_HINWEIS}\n\n#{tags}" if trenner else f"{text}\n\n{KI_HINWEIS}"


def main():
    seite, token = os.environ.get("FB_PAGE_ID", ""), os.environ.get("FB_ACCESS_TOKEN", "")
    if not seite:
        print("Facebook ist nicht eingerichtet.")
        return
    if "--pruefen" in sys.argv:
        pruefen(seite)
        return
    today = datetime.datetime.now(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d")
    posts = offene(today)
    if not posts:
        print("Facebook: nichts offen.")
        return
    if DRY:
        for _, name, _, _ in posts:
            print(f"[dry-run] Facebook: {name}\n{text_fuer(name)}")
        return
    base = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    if not (token and base):
        sys.exit("FB_ACCESS_TOKEN oder PUBLIC_BASE_URL fehlt.")
    seiten_token = api("GET", seite, token, fields="access_token")["access_token"]
    # Schutz vor Doppelposts: Ist der Text schon auf der Seite, nur die Nummer nachtragen
    da = {p.get("message", "").strip(): p["id"]
          for p in api("GET", f"{seite}/published_posts", seiten_token, fields="message", limit=50).get("data", [])}
    for _, name, path, meta in posts:
        text = text_fuer(name)
        post_id = da.get(text)
        if not post_id:
            bilder = sorted(f for f in os.listdir(os.path.join(POSTS, name)) if f.endswith(".jpg"))
            ids = [api("POST", f"{seite}/photos", seiten_token, url=f"{base}/posts/{name}/{b}", published="false")["id"]
                   for b in bilder]
            anhang = {f"attached_media[{i}]": json.dumps({"media_fbid": x}) for i, x in enumerate(ids)}
            post_id = api("POST", f"{seite}/feed", seiten_token, message=text, **anhang)["id"]
        print(f"Auf Facebook: {name} -> {post_id}", flush=True)
        meta["fb_post_id"] = post_id
        with open(path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
            f.write("\n")


if __name__ == "__main__":
    main()
