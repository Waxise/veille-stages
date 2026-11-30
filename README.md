# Veille stages · Nice + 30 km

Toutes les 6 heures, ce dépôt :
1. récupère les nouvelles offres de stage autour de Nice : **France Travail** (API officielle), **LinkedIn**, **Indeed**, **Google Jobs** (via JobSpy), **HelloWork**, plus les **alertes email** que tu reçois (LinkedIn, Indeed, HelloWork, Welcome to the Jungle, APEC…) ;
2. garde uniquement les stages dans la zone, fusionne les doublons entre sites ;
3. donne à chaque offre une note sur 100 : proximité avec ton CV (40 %), domaine supply chain / achats / commerce (30 %), mois de début (15 %), durée 4 à 6 mois (15 %) ;
4. apprend de tes avis 👍 / ✅ / 👎 : après 3 avis positifs et 3 négatifs, un modèle personnel entre dans la note. Son poids monte jusqu'à 60 % à mesure que tu notes ;
5. publie le tout sur une page web (GitHub Pages) consultable sur ordi et téléphone.

Coût : 0 €. Tout tourne sur GitHub (Actions + Pages).

---

## Mise en ligne (≈ 20 minutes, une seule fois)

### 1. Le dépôt
Déjà fait : le code est sur <https://github.com/Waxise/veille-stages>.

> Le dépôt est public : n'importe qui ayant l'adresse pourrait voir la liste d'offres et un résumé de ton parcours (`profile/`). Ton téléphone et ton email n'y figurent pas.

### 2. Activer la page web
**Settings → Pages** → *Source* : **Deploy from a branch** → branche `main`, dossier **`/docs`** → *Save*.
Ta page sera disponible quelques minutes plus tard à : <https://waxise.github.io/veille-stages/>

### 3. Brancher les sources (Settings → Secrets and variables → Actions → *New repository secret*)

| Secret | Où le trouver | Obligatoire ? |
|---|---|---|
| `FT_CLIENT_ID` et `FT_CLIENT_SECRET` | <https://francetravail.io> → créer un compte → *Mes applications* → créer une application → s'abonner à l'API **« Offres d'emploi v2 »** → copier l'identifiant client et la clé secrète | Fortement conseillé (source officielle et fiable) |
| `GMAIL_USER` | ton adresse Gmail qui reçoit les alertes | Conseillé |
| `GMAIL_APP_PASSWORD` | <https://myaccount.google.com/apppasswords> (la validation en 2 étapes doit être activée) → créer un mot de passe d'application « veille » → coller les 16 caractères | Conseillé |
| `ANTHROPIC_API_KEY` | <https://console.anthropic.com> : facultatif, ajoute une note IA + une phrase d'avis sur les 15 meilleures offres de chaque collecte (quelques centimes par jour) | Non |

LinkedIn, Indeed, Google et HelloWork n'ont besoin d'aucun secret.

**Alertes email** : crée des alertes quotidiennes « stage supply chain / achats / logistique / commerce international — Nice » sur LinkedIn, Indeed, HelloWork, Welcome to the Jungle et APEC, envoyées à ce Gmail. Le robot les lit (en lecture seule) et récupère les offres. C'est la source la plus robuste pour LinkedIn et HelloWork : si ces sites bloquent un jour la collecte directe depuis GitHub, les alertes prennent le relais.

### 4. Lancer la première collecte
Onglet **Actions** → *Mise à jour des offres* → **Run workflow**. Compte ~10 minutes la première fois (téléchargement du modèle d'IA). Ensuite, ça tourne seul vers 6 h, 12 h, 18 h et 23 h.

### 5. Brancher tes avis (pour l'apprentissage)
1. <https://github.com/settings/personal-access-tokens/new> → nom « veille-stages » → expiration 1 an → **Only select repositories** → `veille-stages` → *Permissions* → **Contents : Read and write** → *Generate token*.
2. Sur ta page → **Réglages** → colle le jeton → *Enregistrer*. À faire une fois par appareil (ordi, téléphone).

À chaque avis, la page l'enregistre dans `docs/data/feedback.json`, ce qui relance automatiquement le calcul du tri (≈ 2 min).

---

## Ajuster la recherche
Tout se règle dans **`config.yaml`** (modifiable directement sur GitHub avec le crayon ✏️) : rayon, mots-clés de recherche, mots du domaine, mots exclus, durée, note de chaque mois de début. Chaque modification relance un tri.
Pour changer de CV : remplace le texte de `profile/cv_fr.txt` et `profile/cv_en.txt`.

## Si une source est en rouge
Le bouton **Sources** de la page affiche l'état de chaque collecteur. Une source en panne n'empêche pas les autres de tourner. LinkedIn et Indeed limitent parfois les requêtes venant des serveurs de GitHub : dans ce cas, les alertes email compensent.

## Comment est calculée la note
- **CV** : ton CV FR, ton CV EN et ta cible (`config.yaml`) sont transformés en vecteurs par un modèle multilingue (`paraphrase-multilingual-MiniLM-L12-v2`), comparés à chaque offre, puis classés entre eux.
- **Domaine** : présence des mots-clés métier, comptés plus fort dans le titre.
- **Début** et **durée** : lus dans le texte de l'offre (« à partir de février », « 4 à 6 mois », « 01/03/2027 »…). Sans information, la note est neutre.
- **Tes goûts** : régression logistique entraînée à chaque passage sur tes 👍 / ✅ (positifs) et 👎 (négatifs).
Passe la souris sur la note d'une offre pour voir le détail.

## Lancer en local (facultatif)
```bash
pip install -r requirements.txt
python -m src.run                 # collecte + tri
RESCORE_ONLY=1 python -m src.run  # tri seul
python -m http.server -d docs     # puis http://localhost:8000
```
