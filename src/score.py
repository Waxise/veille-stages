"""Note de pertinence : CV (embeddings) + règles (domaine, début, durée) + modèle appris sur tes avis."""
from __future__ import annotations

import json
import math
import os
import re

import numpy as np

from .common import ROOT, norm

MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"

MOIS = {"janvier": "janvier", "january": "janvier", "fevrier": "fevrier", "february": "fevrier",
        "mars": "mars", "march": "mars", "avril": "avril", "april": "avril", "mai": "mai", "may": "mai",
        "juin": "juin", "june": "juin", "juillet": "juillet", "july": "juillet", "aout": "aout",
        "august": "aout", "septembre": "septembre", "september": "septembre", "octobre": "octobre",
        "october": "octobre", "novembre": "novembre", "november": "novembre",
        "decembre": "decembre", "december": "decembre"}
MOIS_NUM = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout",
            "septembre", "octobre", "novembre", "decembre"]
MOIS_AFF = {"fevrier": "février", "aout": "août", "decembre": "décembre"}
NOMBRES = {"deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8,
           "neuf": 9, "dix": 10, "douze": 12, "two": 2, "three": 3, "four": 4, "five": 5,
           "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}
_NB = "|".join(NOMBRES)

RE_STAGE = re.compile(r"\b(stage|stagiaire|intern|internship|stage de fin d etudes|convention de stage)\b")
RE_DEBUT = re.compile(
    r"\b(debut|demarrage|a partir d[eu]|a compter d[eu]|des|start\w*|from|commenc\w*|prise de poste|"
    r"disponib\w*|available|period\w*|periode|date)\b[^.\n]{0,45}?\b(" + "|".join(MOIS) + r")\b")
RE_DEBUT_NUM = re.compile(r"\b(debut|a partir du|des le|start\w*|demarrage|from)\b[^.\n]{0,20}?"
                          r"\b\d{1,2}[ .](\d{1,2})[ .](?:20)?\d{2}\b")
RE_MOIS_ANNEE = re.compile(r"\b(" + "|".join(MOIS) + r")\s+20(2[6-9])\b")
RE_ASAP = re.compile(r"\b(des que possible|asap|as soon as possible|immediat\w*)\b")
RE_RANGE = re.compile(r"\b(\d{1,2}|" + _NB + r")\s*(?:a|-|ou|to|/)\s*(\d{1,2}|" + _NB + r")\s*(mois|months?)\b")
RE_SINGLE = re.compile(r"\b(\d{1,2}|" + _NB + r")\s*(mois|months?)\b")


def _num(s):
    return int(s) if s.isdigit() else NOMBRES.get(s)


# ---------------------------------------------------------------- règles
def is_internship(j) -> bool:
    t = norm(f"{j['title']} {j.get('contract', '')} {j['description'][:2500]}")
    return bool(RE_STAGE.search(t))


def excluded_title(j, cfg) -> bool:
    t = f" {norm(j['title'])} "
    return any(f" {norm(w)} " in t for w in cfg["exclure_titre"]) and not RE_STAGE.search(t)


def extract_duree(text):
    """→ (min, max) en mois ou None."""
    t = norm(text)
    best = None
    for m in RE_RANGE.finditer(t):
        a, b = _num(m.group(1)), _num(m.group(2))
        if a and b and 1 <= a <= b <= 12:
            ctx = t[max(0, m.start() - 60):m.start()]
            if re.search(r"duree|stage|period|duration|intern|pour|for", ctx) or best is None:
                best = (a, b)
                if re.search(r"duree|stage|duration", ctx):
                    return best
    if best:
        return best
    for m in RE_SINGLE.finditer(t):
        a = _num(m.group(1))
        if a and 2 <= a <= 12:
            ctx = t[max(0, m.start() - 60):m.end() + 20]
            if re.search(r"duree|stage|period|duration|intern|pour|for|de \d", ctx):
                return (a, a)
    return None


def score_duree(d, cfg):
    if not d:
        return 0.6
    lo, hi = cfg["stage"]["duree_min_mois"], cfg["stage"]["duree_max_mois"]
    if d[1] >= lo and d[0] <= hi:
        return 1.0
    if d[1] < lo:
        return 0.35 if d[1] == lo - 1 else 0.15
    return 0.4


def extract_debut(text):
    t = norm(text)
    m = RE_DEBUT.search(t)
    if m:
        return MOIS[m.group(2)]
    m = RE_DEBUT_NUM.search(t)
    if m and 1 <= int(m.group(2)) <= 12:
        return MOIS_NUM[int(m.group(2)) - 1]
    m = RE_MOIS_ANNEE.search(t)
    if m and m.group(1) != "may":
        return MOIS[m.group(1)]
    if RE_ASAP.search(t):
        return "asap"
    return None


def score_debut(mois, cfg):
    if mois is None:
        return 0.5
    if mois == "asap":
        return 0.45
    return float(cfg["stage"]["mois_debut"].get(mois, 0.1))


def domain_score(j, cfg):
    """→ (score domaine 0-1, score titre 0-1, mots trouvés). Le titre compte beaucoup plus que la description."""
    title, desc = f" {norm(j['title'])} ", f" {norm(j['description'][:5000])} "
    pts, hits, t_strong, t_mid = 0.0, [], False, False
    for fort, mots in ((True, cfg["mots_domaine"]["fort"]), (False, cfg["mots_domaine"]["moyen"])):
        for w in mots:
            n = f" {norm(w)} "
            if n in title:
                pts += 3.0 if fort else 1.2
                t_strong |= fort
                t_mid |= not fort
                hits.append(w)
            elif n in desc:
                pts += 0.6 if fort else 0.12
                if fort:
                    hits.append(w)
    t = 1.0 if t_strong else 0.6 if t_mid else 0.0
    return 1 - math.exp(-pts / 3), t, hits


# ---------------------------------------------------------------- embeddings
class Embedder:
    def __init__(self):
        self.model = None
        if os.getenv("NO_EMBEDDINGS") != "1":
            try:
                from sentence_transformers import SentenceTransformer
                self.model = SentenceTransformer(MODEL_NAME)
                print(f"Embeddings : {MODEL_NAME}")
            except Exception as e:  # noqa: BLE001
                print(f"Embeddings indisponibles ({type(e).__name__}), repli sur TF-IDF")
        self.tfidf = None

    def fit_encode(self, texts: list[str]) -> np.ndarray:
        if self.model is not None:
            return np.asarray(self.model.encode(texts, batch_size=32, normalize_embeddings=True,
                                                show_progress_bar=False))
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.tfidf = TfidfVectorizer(preprocessor=norm, ngram_range=(1, 2), min_df=1, sublinear_tf=True)
        X = self.tfidf.fit_transform(texts).toarray()
        n = np.linalg.norm(X, axis=1, keepdims=True)
        return X / np.where(n == 0, 1, n)


def job_text(j):
    return f"{j['title']}. {j['title']}. {j.get('company', '')}. {j['description'][:2500]}"


# ---------------------------------------------------------------- scoring global
def score_all(jobs: list[dict], feedback: dict, cfg: dict) -> dict:
    if not jobs:
        return {"n_avis": 0, "poids_appris": 0}
    prof = [(ROOT / "profile" / "cv_fr.txt").read_text(encoding="utf-8"),
            (ROOT / "profile" / "cv_en.txt").read_text(encoding="utf-8"),
            cfg["cible"]]
    emb = Embedder()
    E = emb.fit_encode(prof + [job_text(j) for j in jobs])
    P, X = E[:3], E[3:]
    pv = 0.3 * P[0] + 0.2 * P[1] + 0.5 * P[2]
    pv /= np.linalg.norm(pv) or 1
    sims = X @ pv
    order = sims.argsort().argsort()
    pct = order / max(1, len(jobs) - 1)

    feats = []
    for i, j in enumerate(jobs):
        full = f"{j['title']}\n{j['description']}"
        dom, tdom, hits = domain_score(j, cfg)
        d = extract_duree(full)
        m = extract_debut(full)
        sd, sm = score_duree(d, cfg), score_debut(m, cfg)
        cv = float(0.7 * pct[i] + 0.3 * min(1, max(0, (sims[i] - 0.1) / 0.5)))
        base = (0.25 * cv + 0.45 * dom + 0.15 * sm + 0.15 * sd) * (0.6 + 0.4 * tdom)
        j["parts"] = {"cv": round(cv, 3), "domaine": round(dom, 3), "titre": tdom, "debut": sm, "duree": sd}
        j["duree_txt"] = (f"{d[0]} mois" if d[0] == d[1] else f"{d[0]} à {d[1]} mois") if d else ""
        j["debut_txt"] = ("dès que possible" if m == "asap" else MOIS_AFF.get(m, m)) if m else ""
        j["mots"] = hits[:6]
        j["_base"] = base
        feats.append([cv, dom, tdom, sm, sd])

    # ---- apprentissage sur tes avis
    F = np.hstack([X, np.asarray(feats)])
    idx = {j["id"]: i for i, j in enumerate(jobs)}
    lab = [(idx[k], 1 if v.get("v", 0) > 0 else 0) for k, v in feedback.items()
           if k in idx and v.get("v", 0) != 0]
    npos = sum(y for _, y in lab)
    nneg = len(lab) - npos
    w, proba = 0.0, None
    if npos >= 3 and nneg >= 3:
        from sklearn.linear_model import LogisticRegression
        clf = LogisticRegression(C=2.0, class_weight="balanced", max_iter=2000)
        rows = [i for i, _ in lab]
        clf.fit(F[rows], [y for _, y in lab])
        proba = clf.predict_proba(F)[:, 1]
        w = min(0.6, len(lab) / 60)
    for i, j in enumerate(jobs):
        s = j.pop("_base")
        if proba is not None:
            j["parts"]["appris"] = round(float(proba[i]), 3)
            s = (1 - w) * s + w * float(proba[i])
        if j.get("ia") and isinstance(j["ia"].get("note"), (int, float)):
            s = 0.8 * s + 0.2 * (j["ia"]["note"] / 10)
        j["score"] = round(100 * s)
    return {"n_avis": len(lab), "n_pos": npos, "n_neg": nneg, "poids_appris": round(w, 2),
            "methode": "embeddings" if emb.model is not None else "tfidf"}


# ---------------------------------------------------------------- note IA (optionnelle)
def ai_review(jobs: list[dict], cfg: dict):
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return 0
    try:
        import anthropic
    except ImportError:
        return 0
    client = anthropic.Anthropic(api_key=key)
    cv = (ROOT / "profile" / "cv_fr.txt").read_text(encoding="utf-8")
    todo = [j for j in sorted(jobs, key=lambda j: -j["score"]) if not j.get("ia")][:cfg["ia"]["nb_offres_par_run"]]
    done = 0
    for j in todo:
        prompt = (f"Profil du candidat :\n{cv}\n\nCe qu'il cherche : {cfg['cible']}\n\n"
                  f"Offre : {j['title']} — {j['company']} — {j['location']}\n{j['description'][:3500]}\n\n"
                  "Note la pertinence de cette offre pour ce candidat de 0 à 10 et explique en une phrase "
                  "courte en français (points forts / points bloquants : domaine, dates, durée, niveau). "
                  'Réponds uniquement en JSON : {"note": <entier>, "avis": "<phrase>"}')
        try:
            r = client.messages.create(model=cfg["ia"]["modele"], max_tokens=200,
                                       messages=[{"role": "user", "content": prompt}])
            txt = r.content[0].text
            data = json.loads(txt[txt.find("{"):txt.rfind("}") + 1])
            j["ia"] = {"note": int(data["note"]), "avis": str(data["avis"])[:300]}
            done += 1
        except Exception as e:  # noqa: BLE001
            print(f"  IA : {type(e).__name__}: {str(e)[:120]}")
            break
    return done
