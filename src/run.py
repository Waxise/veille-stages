"""Point d'entrée : collecte → filtre → dédoublonnage → score → docs/data/jobs.json

    python -m src.run              # collecte + score
    RESCORE_ONLY=1 python -m src.run   # recalcul des scores seulement (après tes avis)
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from .collect import collect_all
from .common import DATA, fingerprint, load_config, locate, now_iso
from .score import ai_review, excluded_title, is_internship, score_all

JOBS = DATA / "jobs.json"
FEEDBACK = DATA / "feedback.json"
MAX_DESC = 6000


def load_json(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def main():
    cfg = load_config()
    store = load_json(JOBS, {"jobs": [], "ignored": {}, "status": {}})
    feedback = load_json(FEEDBACK, {})
    jobs = {j["id"]: j for j in store.get("jobs", [])}
    ignored = store.get("ignored", {})
    fps = {j.get("fp"): j["id"] for j in jobs.values()}
    now = now_iso()
    added = 0

    if os.getenv("RESCORE_ONLY") != "1":
        found, status = collect_all(cfg, set(jobs) | set(ignored))
        store["status"] = status
        for j in found:
            if j["id"] in jobs or j["id"] in ignored or not j["title"]:
                continue
            dist, keep = locate(j["location"], cfg, j.pop("lat"), j.pop("lon"))
            why = None
            if not keep:
                why = "hors zone"
            elif excluded_title(j, cfg):
                why = "intitulé exclu"
            elif not is_internship(j):
                why = "pas un stage"
            if why:
                ignored[j["id"]] = now[:10]
                continue
            j["distance_km"] = dist
            j["description"] = j["description"][:MAX_DESC]
            j["fp"] = fingerprint(j["title"], j["company"])
            if j["fp"] in fps and fps[j["fp"]] in jobs:   # même offre déjà vue sur un autre site
                old = jobs[fps[j["fp"]]]
                srcs = old.setdefault("autres_sources", [])
                if j["source"] != old["source"] and all(s["source"] != j["source"] for s in srcs):
                    srcs.append({"source": j["source"], "url": j["url"]})
                if len(j["description"]) > len(old["description"]) + 200:
                    old["description"] = j["description"]
                ignored[j["id"]] = now[:10]
                continue
            j["first_seen"] = now
            jobs[j["id"]] = j
            fps[j["fp"]] = j["id"]
            added += 1
        print(f"\n{added} nouvelles offres retenues")

    # ménage : offres trop anciennes sans avis
    limit = (datetime.now(timezone.utc) - timedelta(days=cfg["collecte"]["garder_jours"])).isoformat()
    jobs = {k: j for k, j in jobs.items() if j.get("first_seen", now) >= limit or k in feedback}
    lim_d = limit[:10]
    ignored = {k: d for k, d in ignored.items() if d >= lim_d}

    jl = list(jobs.values())
    learn = score_all(jl, feedback, cfg)
    n_ai = ai_review(jl, cfg) if os.getenv("RESCORE_ONLY") != "1" else 0
    if n_ai:
        learn = score_all(jl, feedback, cfg)
    jl.sort(key=lambda j: -j["score"])

    store.update({"updated": now, "jobs": jl, "ignored": ignored, "apprentissage": learn,
                  "zone": f"{cfg['zone']['ville']} + {cfg['zone']['rayon_km']} km"})
    if os.getenv("RESCORE_ONLY") != "1":
        store["last_collect"] = now
        store["last_added"] = added
    JOBS.write_text(json.dumps(store, ensure_ascii=False, indent=0), encoding="utf-8")
    if not FEEDBACK.exists():
        FEEDBACK.write_text("{}", encoding="utf-8")
    print(f"{len(jl)} offres en base · apprentissage : {learn}")


if __name__ == "__main__":
    main()
