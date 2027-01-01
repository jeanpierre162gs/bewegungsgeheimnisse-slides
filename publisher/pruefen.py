#!/usr/bin/env python3
"""Prüft die veröffentlichten Posts: lädt jedes Bild von Instagram und vergleicht es
mit unserer Datei. Liest nur, ändert nichts. Gibt nie Token oder Bildadressen aus."""
import glob
import io
import json
import os
import sys

import numpy as np
import requests
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = f"https://{os.environ.get('IG_API_HOST', 'graph.facebook.com')}/{os.environ.get('IG_API_VERSION', 'v27.0')}"
KOPF = {"Authorization": "Bearer " + os.environ["IG_ACCESS_TOKEN"]}


def hole(pfad, **params):
    r = requests.get(f"{API}/{pfad}", params=params, headers=KOPF, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"{pfad}: {r.status_code} {r.json().get('error', {}).get('message', '')[:200]}")
    return r.json()


def vergleiche(daten, datei):
    """Mängel eines Instagram-Bildes gegenüber unserer Datei."""
    try:
        bild = Image.open(io.BytesIO(daten))
        bild.load()
    except Exception as e:
        return f"nicht lesbar ({type(e).__name__})"
    a = np.asarray(bild.convert("RGB").resize((216, 270)), dtype=float)
    b = np.asarray(Image.open(datei).convert("RGB").resize((216, 270)), dtype=float)
    zeilen = np.abs(a - b).mean(axis=(1, 2))
    if zeilen.max() > 25:
        return f"weicht ab ({int((zeilen > 25).sum())} von 270 Zeilen, größte Abweichung {zeilen.max():.0f})"
    return ""


def main():
    try:
        rechte = [p["permission"] for p in hole("me/permissions")["data"] if p["status"] == "granted"]
        print("Rechte:", ", ".join(sorted(rechte)))
    except RuntimeError as e:
        print("Rechte nicht lesbar:", e)
    fehler = 0
    for pfad in sorted(glob.glob(os.path.join(ROOT, "posts", "*", "post.json"))):
        with open(pfad, encoding="utf-8") as f:
            meta = json.load(f)
        if not meta.get("media_id"):
            continue
        if meta.get("reel"):
            info = hole(meta["media_id"], fields="permalink,is_ai_generated,media_product_type")
            print(f"{os.path.basename(os.path.dirname(pfad))}: {info.get('media_product_type')}, "
                  f"KI-Hinweis {info.get('is_ai_generated')}, {info.get('permalink')}")
            continue
        ordner = os.path.dirname(pfad)
        dateien = sorted(glob.glob(os.path.join(ordner, "*.jpg")))
        info = hole(meta["media_id"], fields="permalink,is_ai_generated")
        kinder = hole(f"{meta['media_id']}/children", fields="id,media_url")["data"]
        print(f"{os.path.basename(ordner)}: {len(kinder)} von {len(dateien)} Bildern, "
              f"KI-Hinweis {info.get('is_ai_generated')}, {info.get('permalink')}")
        fehler += len(kinder) != len(dateien)
        for i, (kind, datei) in enumerate(zip(kinder, dateien), start=1):
            r = requests.get(kind["media_url"], timeout=60) if kind.get("media_url") else None
            mangel = vergleiche(r.content, datei) if r is not None and r.status_code == 200 else "nicht abrufbar"
            print(f"   Bild {i}: {mangel or 'in Ordnung'}")
            fehler += bool(mangel)
    print("Mängel:", fehler)
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
