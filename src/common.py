"""Outils partagés : config, normalisation du texte, localisation, identifiants."""
from __future__ import annotations

import hashlib
import html
import math
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
DATA.mkdir(parents=True, exist_ok=True)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def load_config() -> dict:
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm(s: str) -> str:
    """minuscules, sans accents, tirets -> espaces, espaces compactés."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[-_/'’]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_html(s: str) -> str:
    s = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", "\n", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def make_id(source: str, *parts: str) -> str:
    raw = "|".join(norm(p) for p in parts if p)
    return f"{source}-{hashlib.sha1(raw.encode()).hexdigest()[:12]}"


def fingerprint(title: str, company: str) -> str:
    """Empreinte pour repérer la même offre publiée sur plusieurs sites."""
    t = re.sub(r"\b(h f|f h|m f|f m|h x f|stage|stagiaire|internship|intern)\b", " ", norm(title))
    t = re.sub(r"[^a-z0-9 ]", " ", t)
    t = " ".join(sorted(set(t.split())))
    c = re.sub(r"\b(sas|sa|sarl|group|groupe|france)\b", " ", norm(company or ""))
    c = re.sub(r"[^a-z0-9]", "", c)
    return hashlib.sha1(f"{t}|{c}".encode()).hexdigest()[:16]


# ---------- localisation ----------
COMMUNES = {
    "nice": (43.7034, 7.2663), "saint laurent du var": (43.6731, 7.1907),
    "cagnes sur mer": (43.6638, 7.1488), "villeneuve loubet": (43.6589, 7.1222),
    "antibes": (43.5808, 7.1239), "juan les pins": (43.5683, 7.1100),
    "vallauris": (43.5781, 7.0547), "golfe juan": (43.5667, 7.0750), "biot": (43.6283, 7.0961),
    "valbonne": (43.6411, 7.0089), "sophia antipolis": (43.6163, 7.0553), "sophia": (43.6163, 7.0553),
    "mougins": (43.6000, 6.9953), "le cannet": (43.5769, 7.0194), "cannes": (43.5528, 7.0174),
    "mandelieu": (43.5467, 6.9383), "grasse": (43.6589, 6.9236), "mouans sartoux": (43.6206, 6.9706),
    "vence": (43.7225, 7.1119), "saint paul de vence": (43.6969, 7.1219),
    "la colle sur loup": (43.6861, 7.1036), "saint jeannet": (43.7475, 7.1431),
    "la gaude": (43.7214, 7.1531), "carros": (43.7883, 7.1872), "gattieres": (43.7594, 7.1756),
    "levens": (43.8597, 7.2253), "tourrette levens": (43.7869, 7.2758),
    "saint andre de la roche": (43.7336, 7.2878), "la trinite": (43.7408, 7.3125),
    "drap": (43.7553, 7.3214), "contes": (43.8128, 7.3147), "eze": (43.7283, 7.3617),
    "villefranche sur mer": (43.7039, 7.3106), "beaulieu sur mer": (43.7075, 7.3322),
    "saint jean cap ferrat": (43.6839, 7.3297), "cap d ail": (43.7214, 7.4044),
    "monaco": (43.7384, 7.4246), "monte carlo": (43.7397, 7.4275), "beausoleil": (43.7431, 7.4236),
    "la turbie": (43.7450, 7.4006), "roquebrune cap martin": (43.7600, 7.4700),
    "menton": (43.7747, 7.4975), "saint martin du var": (43.8186, 7.1914),
    "le bar sur loup": (43.7019, 6.9897), "tourrettes sur loup": (43.7161, 7.0597),
    "colomars": (43.7631, 7.2214), "aspremont": (43.7836, 7.2436), "falicon": (43.7522, 7.2789),
    "la colle": (43.6861, 7.1036), "villeneuve": (43.6589, 7.1222),
}
_COMMUNES_SORTED = sorted(COMMUNES, key=len, reverse=True)

LOIN = ["paris", "lyon", "marseille", "toulouse", "lille", "bordeaux", "nantes", "strasbourg",
        "montpellier", "rennes", "toulon", "aix en provence", "grenoble", "la defense", "nanterre",
        "boulogne billancourt", "courbevoie", "puteaux", "levallois", "saint denis", "roissy",
        "rouen", "le havre", "reims", "dijon", "tours", "orleans", "brest", "metz", "nancy",
        "clermont ferrand", "avignon", "nimes", "perpignan", "annecy", "geneve", "milan", "milano",
        "london", "londres", "madrid", "barcelona", "vitrolles", "marignane", "ile de france"]


def haversine(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def locate(location: str, cfg: dict, lat=None, lon=None) -> tuple[float | None, bool]:
    """Renvoie (distance_km ou None si inconnue, garder?)."""
    z = cfg["zone"]
    if lat is not None and lon is not None:
        try:
            d = haversine(z["latitude"], z["longitude"], float(lat), float(lon))
            return round(d, 1), d <= z["rayon_km"] + 3
        except (TypeError, ValueError):
            pass
    n = " " + re.sub(r"[^a-z0-9 ]", " ", norm(location)) + " "
    n = re.sub(r"\s+", " ", n)
    for c in _COMMUNES_SORTED:
        if f" {c} " in n:
            la, lo = COMMUNES[c]
            d = haversine(z["latitude"], z["longitude"], la, lo)
            return round(d, 1), d <= z["rayon_km"] + 3
    for far in LOIN:
        if f" {far} " in n:
            return None, False
    # Lieu vague ("Alpes-Maritimes", "Provence-Alpes-Côte d'Azur", "France", vide) : on garde
    return None, True
