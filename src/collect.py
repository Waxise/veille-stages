"""Collecte des offres : France Travail (API), LinkedIn / Indeed / Google (JobSpy),
HelloWork (pages publiques) et alertes email (LinkedIn, Indeed, HelloWork, WTTJ...).

Chaque collecteur renvoie une liste de dicts au format commun et ne fait jamais
planter l'ensemble : en cas d'erreur, il renvoie ce qu'il a et un message.
"""
from __future__ import annotations

import email
import imaplib
import json
import os
import random
import re
import time
from datetime import date, datetime, timedelta


import requests

from .common import UA, clean_html, make_id, norm

S = requests.Session()
S.headers.update({"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"})


def job(source, title, company="", location="", url="", description="", date_posted="",
        lat=None, lon=None, contract="", jid=None):
    return {
        "id": jid or make_id(source, title, company, location),
        "source": source, "title": (title or "").strip(), "company": (company or "").strip(),
        "location": (location or "").strip(), "url": url, "description": description or "",
        "date_posted": str(date_posted or "")[:10], "lat": lat, "lon": lon, "contract": contract or "",
    }


# ---------------------------------------------------------------- France Travail
FT_TOKEN_URL = "https://entreprise.francetravail.fr/connexion/oauth2/access_token?realm=%2Fpartenaire"
FT_SEARCH_URL = "https://api.francetravail.io/partenaire/offresdemploi/v2/offres/search"


def collect_france_travail(cfg) -> tuple[list, str]:
    cid, secret = os.getenv("FT_CLIENT_ID"), os.getenv("FT_CLIENT_SECRET")
    if not cid or not secret:
        return collect_france_travail_site(cfg, known=_KNOWN)
    r = requests.post(FT_TOKEN_URL, data={
        "grant_type": "client_credentials", "client_id": cid, "client_secret": secret,
        "scope": "api_offresdemploiv2 o2dsoffre"}, timeout=30)
    r.raise_for_status()
    token = r.json()["access_token"]
    jours = cfg["collecte"]["jours_max"]
    depuis = next((d for d in (1, 3, 7, 14, 31) if d >= jours), 31)
    out, seen = [], set()
    for q in cfg["recherches"]:
        mots = ",".join(w for w in re.split(r"\s+", q) if len(w) >= 2)[:120]
        params = {"motsCles": mots, "commune": cfg["zone"]["code_insee"],
                  "distance": cfg["zone"]["rayon_km"], "publieeDepuis": depuis, "range": "0-149"}
        resp = requests.get(FT_SEARCH_URL, params=params, timeout=30,
                            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        if resp.status_code == 204:
            continue
        if resp.status_code not in (200, 206):
            print(f"  France Travail '{q}': HTTP {resp.status_code}")
            continue
        for o in resp.json().get("resultats", []):
            if o["id"] in seen:
                continue
            seen.add(o["id"])
            lieu = o.get("lieuTravail") or {}
            url = (o.get("origineOffre") or {}).get("urlOrigine") or \
                f"https://candidat.francetravail.fr/offres/recherche/detail/{o['id']}"
            out.append(job("francetravail", o.get("intitule"), (o.get("entreprise") or {}).get("nom", ""),
                           lieu.get("libelle", ""), url, o.get("description", ""), o.get("dateCreation", ""),
                           lieu.get("latitude"), lieu.get("longitude"),
                           o.get("typeContratLibelle", ""), jid=f"francetravail-{o['id']}"))
        time.sleep(0.3)
    return out, f"{len(out)} offres"


_KNOWN: set = set()


def collect_france_travail_site(cfg, known: set) -> tuple[list, str]:
    """Sans accès à l'API : lit les pages publiques de recherche de candidat.francetravail.fr."""
    ids = []
    for q in cfg["recherches"]:
        try:
            r = S.get("https://candidat.francetravail.fr/offres/recherche",
                      params={"motsCles": q, "lieux": cfg["zone"]["code_insee"],
                              "rayon": cfg["zone"]["rayon_km"], "tri": 0, "offresPartenaires": "true"},
                      timeout=25)
        except requests.RequestException as e:
            print(f"  francetravail '{q}': {e}")
            continue
        if r.status_code != 200:
            print(f"  francetravail '{q}': HTTP {r.status_code}")
            continue
        for m in re.finditer(r"/offres/recherche/detail/([0-9A-Z]{6,9})", r.text):
            if m.group(1) not in ids:
                ids.append(m.group(1))
        time.sleep(random.uniform(1, 2.5))
    out = []
    for i in [i for i in ids if f"francetravail-{i}" not in known][:80]:
        url = f"https://candidat.francetravail.fr/offres/recherche/detail/{i}"
        d = fetch_jobposting(url)
        if d and d["title"]:
            out.append(job("francetravail", url=url, jid=f"francetravail-{i}", **d))
        time.sleep(random.uniform(0.8, 2))
    return out, f"{len(out)} nouvelles offres via le site ({len(ids)} vues)"


# ---------------------------------------------------------------- JobSpy
def _jobspy_id(site, url, title, company, location):
    if site == "linkedin":
        m = re.search(r"/jobs/view/(?:[^/?]*-)?(\d{6,})", url or "")
        if m:
            return f"linkedin-{m.group(1)}"
    if site == "indeed":
        m = re.search(r"jk=([0-9a-f]{16})", url or "")
        if m:
            return f"indeed-{m.group(1)}"
    return make_id(site, title, company, location)


def collect_jobspy(cfg, site: str) -> tuple[list, str]:
    from jobspy import scrape_jobs  # import tardif : lourd

    c = cfg["collecte"]
    out, errors = {}, 0
    queries = cfg["recherches"]
    for q in queries:
        kw = dict(site_name=[site], search_term=q, location=f"{cfg['zone']['ville']}, France",
                  distance=max(5, round(cfg["zone"]["rayon_km"] / 1.609)),
                  results_wanted=c["resultats_par_recherche"], hours_old=24 * c["jours_max"],
                  country_indeed="France", verbose=0)
        if site == "linkedin":
            kw["linkedin_fetch_description"] = True
        if site == "google":
            kw["google_search_term"] = f"{q} near {cfg['zone']['ville']}, France since last week"
        try:
            df = scrape_jobs(**kw)
        except Exception as e:  # noqa: BLE001
            errors += 1
            print(f"  {site} '{q}': {type(e).__name__}: {str(e)[:150]}")
            if errors >= 3:
                break
            time.sleep(10)
            continue
        for r in df.to_dict("records"):
            def g(k):
                v = r.get(k)
                return "" if v is None or (isinstance(v, float) and v != v) else v
            url = g("job_url_direct") or g("job_url") if site == "google" else g("job_url")
            jid = _jobspy_id(site, g("job_url"), g("title"), g("company"), g("location"))
            out[jid] = job(site, g("title"), g("company"), g("location"), url, g("description"),
                           g("date_posted"), contract=str(g("job_type")), jid=jid)
        time.sleep(random.uniform(2, 5))
    msg = f"{len(out)} offres" + (f" ({errors} recherches en erreur)" if errors else "")
    return list(out.values()), msg


# ---------------------------------------------------------------- pages d'offres (JSON-LD)
def _walk_jsonld(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk_jsonld(n)
    elif isinstance(node, dict):
        t = node.get("@type")
        if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
            yield node
        for k in ("@graph", "mainEntity"):
            if k in node:
                yield from _walk_jsonld(node[k])


def fetch_jobposting(url: str) -> dict | None:
    """Lit une page d'offre et en extrait le bloc JSON-LD JobPosting (standard Google for Jobs)."""
    try:
        r = S.get(url, timeout=25)
        if r.status_code != 200:
            return None
    except requests.RequestException:
        return None
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', r.text, re.S | re.I):
        try:
            data = json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            continue
        for jp in _walk_jsonld(data):
            loc = jp.get("jobLocation") or {}
            loc = loc[0] if isinstance(loc, list) and loc else loc
            addr = (loc.get("address") or {}) if isinstance(loc, dict) else {}
            geo = (loc.get("geo") or {}) if isinstance(loc, dict) else {}
            org = jp.get("hiringOrganization") or {}
            et = jp.get("employmentType") or ""
            return {
                "title": clean_html(jp.get("title", "")),
                "company": org.get("name", "") if isinstance(org, dict) else str(org),
                "location": " ".join(str(addr.get(k, "")) for k in ("addressLocality", "postalCode")).strip(),
                "description": clean_html(jp.get("description", "")),
                "date_posted": str(jp.get("datePosted", ""))[:10],
                "lat": geo.get("latitude"), "lon": geo.get("longitude"),
                "contract": ", ".join(et) if isinstance(et, list) else str(et),
            }
    return _fallback_page(r.text)


def _fallback_page(page: str) -> dict | None:
    """Page sans JSON-LD : titre (h1 / <title>), lieu « 06 - NICE », description (meta ou corps)."""
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S | re.I)
    title_tag = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    h1_lines = [l.strip() for l in clean_html(h1.group(1)).split("\n") if l.strip()] if h1 else []
    title = h1_lines[0] if h1_lines else ""
    company_h1 = h1_lines[1] if len(h1_lines) > 1 else ""
    full = clean_html(title_tag.group(1)) if title_tag else ""
    full = re.split(r"\s\|\s", full)[0].strip()
    if (not title or len(title) < 12 or norm(title) in ("offres partenaires", "offre d emploi", "detail de l offre")) and full:
        title = re.sub(r"\s+\d{2}\s*-\s*[\w'’ -]+$", "", full).strip() or full
    title = re.sub(r"^offre d[’'\s]emploi\s*[:-]?\s*", "", title, flags=re.I)
    if not title:
        return None
    text = clean_html(page[:300000])
    loc = re.search(r"\b(\d{2} - [A-ZÀ-Ÿ][A-ZÀ-Ÿa-zà-ÿ' -]{1,40})", full) or \
        re.search(r"\b([A-ZÀ-Ÿ][\wÀ-ÿ'’ -]{1,40} - \d{2})\b", text) or \
        re.search(r"\b(\d{2} - [A-ZÀ-Ÿ' -]{2,40})", text)
    body = re.search(r'itemprop="description"[^>]*>(.*?)</(?:div|p|section)>', page, re.S | re.I)
    if body:
        desc = clean_html(body.group(1))
    else:
        main = re.search(r"<main[^>]*>(.*?)</main>", page, re.S | re.I)
        desc = clean_html(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", main.group(1) if main else page,
                                 flags=re.S | re.I))[:5000]
    comp = re.search(r'itemprop="(?:hiringOrganization|name)"[^>]*>(.*?)<', page, re.S | re.I)
    company = company_h1 or (clean_html(comp.group(1)) if comp else "")
    return {"title": title.strip()[:200], "company": company[:80],
            "location": loc.group(1).strip() if loc else "", "description": desc,
            "date_posted": "", "lat": None, "lon": None, "contract": ""}


# ---------------------------------------------------------------- HelloWork
def collect_hellowork(cfg, known: set) -> tuple[list, str]:
    ids = []
    for q in cfg["recherches"]:
        try:
            r = S.get("https://www.hellowork.com/fr-fr/emploi/recherche.html",
                      params={"k": q, "l": f"{cfg['zone']['ville']} 06000", "c": "Stage"}, timeout=25)
        except requests.RequestException as e:
            print(f"  hellowork '{q}': {e}")
            continue
        if r.status_code != 200:
            print(f"  hellowork '{q}': HTTP {r.status_code}")
            continue
        for m in re.finditer(r"/fr-fr/emplois/(\d{5,})\.html", r.text):
            if m.group(1) not in ids:
                ids.append(m.group(1))
        time.sleep(random.uniform(1.5, 3))
    out = []
    new_ids = [i for i in ids if f"hellowork-{i}" not in known][:60]
    for i in new_ids:
        url = f"https://www.hellowork.com/fr-fr/emplois/{i}.html"
        d = fetch_jobposting(url)
        if d and d["title"]:
            out.append(job("hellowork", url=url, jid=f"hellowork-{i}", **d))
        time.sleep(random.uniform(1, 2.5))
    return out, f"{len(out)} nouvelles offres ({len(ids)} vues)"


# ---------------------------------------------------------------- alertes email
SENDERS = ["linkedin.com", "indeed", "hellowork", "welcometothejungle", "francetravail",
           "apec.fr", "jobteaser", "glassdoor", "meteojob", "monster"]
PATTERNS = [
    ("linkedin", re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?\"]*-)?(\d{6,})"),
     "https://www.linkedin.com/jobs/view/{}"),
    ("indeed", re.compile(r"[?&]jk=([0-9a-f]{16})"), "https://fr.indeed.com/viewjob?jk={}"),
    ("hellowork", re.compile(r"hellowork\.com/fr-fr/emplois/(\d{5,})\.html"),
     "https://www.hellowork.com/fr-fr/emplois/{}.html"),
    ("wttj", re.compile(r"(welcometothejungle\.com/(?:fr|en)/companies/[\w-]+/jobs/[\w-]+)"), "https://www.{}"),
    ("apec", re.compile(r"apec\.fr/candidat/recherche-emploi\.html/emploi/detail-offre/(\w+)"),
     "https://www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/{}"),
]
GENERIC = re.compile(r"^(voir|postuler|view|apply|see|d[ée]couvrir|en savoir|plus d|toutes|all|"
                     r"modifier|g[ée]rer|unsubscribe|d[ée]sabonner|ouvrir|candidater)", re.I)


def _html_of(msg) -> str:
    parts = []
    for p in msg.walk():
        if p.get_content_type() in ("text/html", "text/plain"):
            try:
                parts.append(p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "replace"))
            except Exception:  # noqa: BLE001
                pass
    return "\n".join(parts)


def collect_emails(cfg, known: set) -> tuple[list, str]:
    raw_user = os.getenv("GMAIL_USER") or ""
    user = re.sub(r"\s+", "", raw_user)
    pwd = re.sub(r"\s+", "", os.getenv("GMAIL_APP_PASSWORD") or "")  # Google l'affiche en 4 blocs
    if not user or not pwd:
        return [], "non configuré (secrets GMAIL_USER / GMAIL_APP_PASSWORD absents)"
    host = os.getenv("IMAP_HOST", "imap.gmail.com")
    if "@" not in user:
        return [], "erreur : GMAIL_USER doit être ton adresse email complète (ex. prenom.nom@gmail.com)"
    M = imaplib.IMAP4_SSL(host)
    try:
        M.login(user, pwd)
    except imaplib.IMAP4.error as e:
        return [], (f"connexion Gmail refusée ({str(e)[:80]}). Vérifie GMAIL_USER (adresse complète) "
                    "et GMAIL_APP_PASSWORD (mot de passe d'application de 16 lettres)")
    M.select("INBOX", readonly=True)
    since = (date.today() - timedelta(days=cfg["collecte"]["jours_max"])).strftime("%d-%b-%Y")
    found: dict[str, dict] = {}
    n_mails = 0
    for sender in SENDERS:
        typ, data = M.search(None, f'(SINCE {since} FROM "{sender}")')
        if typ != "OK":
            continue
        for num in data[0].split()[-80:]:
            typ, raw = M.fetch(num, "(RFC822)")
            if typ != "OK":
                continue
            msg = email.message_from_bytes(raw[0][1])
            n_mails += 1
            body = _html_of(msg)
            for href, text in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', body, re.S | re.I):
                href = href.replace("&amp;", "&")
                for src, pat, tpl in PATTERNS:
                    m = pat.search(href)
                    if not m:
                        continue
                    jid = f"{src}-{m.group(1)}" if src != "wttj" else make_id("wttj", m.group(1))
                    t = clean_html(text).replace("\n", " ").strip()
                    if len(t) < 6 or GENERIC.match(t):
                        t = ""
                    cur = found.get(jid)
                    if not cur:
                        found[jid] = {"src": src, "url": tpl.format(m.group(1)), "title": t,
                                      "date": msg.get("Date", "")}
                    elif t and len(t) > len(cur["title"]):
                        cur["title"] = t
                    break
    M.logout()
    out = []
    for jid, f in found.items():
        if jid in known:
            continue
        d = fetch_jobposting(f["url"]) if f["src"] in ("linkedin", "hellowork", "wttj", "apec") else None
        if d and d["title"]:
            out.append(job(f["src"], url=f["url"], jid=jid, **d))
        elif f["title"]:
            out.append(job(f["src"], f["title"], url=f["url"], jid=jid,
                           description="(offre reçue par alerte email : description non récupérée)"))
        time.sleep(random.uniform(0.5, 1.5))
    return out, f"{len(out)} nouvelles offres ({n_mails} emails lus)"



# ---------------------------------------------------------------- orchestration
def collect_all(cfg, known: set) -> tuple[list, dict]:
    src = cfg["collecte"]["sources"]
    plan = []
    if src.get("france_travail"):
        plan.append(("France Travail", lambda: collect_france_travail(cfg)))
    for site in ("linkedin", "indeed", "google"):
        if src.get(site):
            plan.append((site.capitalize(), lambda s=site: collect_jobspy(cfg, s)))
    if src.get("hellowork"):
        plan.append(("HelloWork", lambda: collect_hellowork(cfg, known)))
    if src.get("emails"):
        plan.append(("Alertes email", lambda: collect_emails(cfg, known)))

    _KNOWN.clear()
    _KNOWN.update(known)
    jobs, status = [], {}
    for name, fn in plan:
        t0 = time.time()
        print(f"→ {name}")
        try:
            res, msg = fn()
            ok = not msg.startswith("non configuré")
        except Exception as e:  # noqa: BLE001
            res, msg, ok = [], f"erreur : {type(e).__name__}: {str(e)[:200]}", False
        print(f"  {msg} ({time.time() - t0:.0f}s)")
        status[name] = {"ok": ok, "message": msg, "n": len(res),
                        "at": datetime.now().isoformat(timespec="minutes")}
        jobs.extend(res)
    return jobs, status
