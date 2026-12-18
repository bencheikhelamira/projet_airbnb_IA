# 05 - Lancement de l'application web
# Petit serveur Flask : il sert la page du dossier web/ et répond à trois choses :
#   - /api/adresse : cherche une adresse (service de géocodage de l'IGN) et trouve la ville et le quartier
#   - /api/predire : donne le prix prédit par Ridge, LightGBM et CatBoost
#   - /api/donnees et /api/resultats : les chiffres pour les graphiques
# Pour lancer : python 05_lancer_app.py puis ouvrir http://127.0.0.1:5000

import json
import threading
import webbrowser
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import requests
from catboost import CatBoostRegressor, Pool
from flask import Flask, jsonify, request, send_from_directory

from outils import EQUIPEMENTS, MODELES, NOMS_VILLES, distance_au_centre, distance_km, nom_variable

RACINE = Path(__file__).parent
DOSSIER_MODELES = RACINE / "modeles"

URL_GEOCODAGE = "https://data.geopf.fr/geocodage/search/"
SCORE_MINI = 0.5          # en dessous, on considère que l'adresse n'a pas vraiment été trouvée
DISTANCE_MAX_KM = 5       # si l'adresse est à plus de 5 km de toutes nos annonces, elle est hors zone

app = Flask(__name__, static_folder="web", static_url_path="/web")

# ---------- chargement au démarrage ----------
modele_catboost = CatBoostRegressor()
modele_catboost.load_model(str(DOSSIER_MODELES / "modele_catboost.cbm"))
modele_lightgbm = lgb.Booster(model_file=str(DOSSIER_MODELES / "modele_lightgbm.txt"))
fichier_ridge = joblib.load(DOSSIER_MODELES / "modele_ridge.joblib")   # la préparation des colonnes + le modèle

RESULTATS = json.loads((DOSSIER_MODELES / "resultats.json").read_text(encoding="utf-8"))
DONNEES = json.loads((DOSSIER_MODELES / "donnees_app.json").read_text(encoding="utf-8"))
FEATURES = RESULTATS["features"]
CATEGORIES = RESULTATS["categories"]

# annonces récentes de toutes les villes (pour trouver la ville, le quartier et les logements comparables)
ANNONCES = pd.read_csv(DOSSIER_MODELES / "annonces_recentes.csv")


def nombre(donnees, cle, defaut):
    """Lit un nombre envoyé par le formulaire, et prend la valeur par défaut si c'est vide."""
    valeur = donnees.get(cle)
    if valeur is None or valeur == "":
        return defaut
    return float(valeur)


def afficher(nom, valeur):
    """Texte à montrer à côté d'une variable dans l'explication."""
    if nom.startswith("eq_") or nom in ("superhost", "salle_de_bain_partagee"):
        return "oui" if valeur else "non"
    if nom == "mois":
        return ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
                "septembre", "octobre", "novembre", "décembre"][int(valeur) - 1]
    if nom == "ville":
        return NOMS_VILLES.get(valeur, valeur)
    if nom == "distance_centre_km":
        return f"{valeur:.1f} km"
    if isinstance(valeur, str):
        return valeur
    if isinstance(valeur, float) and np.isnan(valeur):
        return "pas d'info"
    return f"{round(float(valeur), 1):g}"


def geocoder(texte):
    """Cherche une adresse en France. Renvoie (label, latitude, longitude), ou None si introuvable."""
    reponse = requests.get(URL_GEOCODAGE, params={"q": texte, "limit": 1}, timeout=6)
    reponse.raise_for_status()
    resultats = reponse.json().get("features", [])
    if not resultats:
        return None
    meilleur = resultats[0]
    if meilleur["properties"].get("score", 0) < SCORE_MINI:
        return None
    lon, lat = meilleur["geometry"]["coordinates"]   # attention : longitude en premier
    return meilleur["properties"]["label"], float(lat), float(lon)


def annonce_la_plus_proche(lat, lon):
    """Renvoie la ligne de l'annonce la plus proche du point et sa distance en km."""
    distances = distance_km(lat, lon, ANNONCES["latitude"].to_numpy(), ANNONCES["longitude"].to_numpy())
    i = int(np.argmin(distances))
    return ANNONCES.iloc[i], float(distances[i])


@app.get("/")
def accueil():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/donnees")
def api_donnees():
    return jsonify(DONNEES)


@app.get("/api/resultats")
def api_resultats():
    return jsonify(RESULTATS)


@app.get("/api/adresse")
def api_adresse():
    texte = (request.args.get("q") or "").strip()
    if len(texte) < 3:
        return jsonify(statut="introuvable")

    try:
        trouve = geocoder(texte)
    except (requests.RequestException, ValueError):
        # ce n'est pas "introuvable" : c'est le service qui ne répond pas (pas d'internet par exemple)
        return jsonify(statut="erreur")

    if trouve is None:
        return jsonify(statut="introuvable")

    label, lat, lon = trouve
    proche, distance = annonce_la_plus_proche(lat, lon)
    if distance > DISTANCE_MAX_KM:
        return jsonify(statut="hors_zone", label=label)

    return jsonify(
        statut="ok",
        label=label,
        latitude=lat,
        longitude=lon,
        ville=proche["ville"],
        ville_nom=NOMS_VILLES.get(proche["ville"], proche["ville"]),
        quartier=proche["quartier"],
    )


@app.post("/api/predire")
def api_predire():
    d = request.get_json(silent=True) or {}
    try:
        lat = float(d["latitude"])
        lon = float(d["longitude"])
    except (KeyError, TypeError, ValueError):
        return jsonify(erreur="Il faut d'abord chercher une adresse"), 400

    # la ville et le quartier sont ceux de l'annonce la plus proche de l'adresse
    proche, distance = annonce_la_plus_proche(lat, lon)
    if distance > DISTANCE_MAX_KM:
        return jsonify(erreur="Adresse hors des zones étudiées"), 400
    ville = proche["ville"]
    quartier = proche["quartier"]
    sous = ANNONCES[ANNONCES["ville"] == ville]

    # on construit la ligne avec exactement les mêmes colonnes que pendant l'entraînement
    equipements_choisis = d.get("equipements") or []
    defauts = DONNEES["defauts"]
    note = d.get("note_globale")
    ligne = {
        "ville": ville,
        "quartier": quartier,
        "type_logement": d.get("type_logement") or "Logement entier",
        "type_propriete": d.get("type_propriete") or "Appartement",
        "latitude": lat,
        "longitude": lon,
        "distance_centre_km": float(distance_au_centre(ville, lat, lon)),
        "capacite": nombre(d, "capacite", 2),
        "chambres": nombre(d, "chambres", 1),
        "lits": nombre(d, "lits", 1),
        "salles_de_bain": nombre(d, "salles_de_bain", 1),
        "salle_de_bain_partagee": int(bool(d.get("salle_de_bain_partagee"))),
        "nb_equipements": nombre(d, "nb_equipements", DONNEES["villes"][ville]["nb_equipements_median"]),
        "nb_avis": nombre(d, "nb_avis", 0),
        "note_globale": np.nan if note in (None, "") else float(note),
        "superhost": int(bool(d.get("superhost"))),
        "anciennete_hote_ans": nombre(d, "anciennete_hote_ans", defauts["anciennete_hote_ans"]),
        "nb_annonces_hote": nombre(d, "nb_annonces_hote", defauts["nb_annonces_hote"]),
        "nuits_min": nombre(d, "nuits_min", defauts["nuits_min"]),
        "mois": int(nombre(d, "mois", defauts["mois"])),
    }
    for cle in EQUIPEMENTS:
        ligne["eq_" + cle] = int(cle in equipements_choisis)

    x = pd.DataFrame([ligne])[FEATURES]

    # prix prédit par chaque modèle (ils travaillent en log, on revient en euros avec expm1)
    x_lightgbm = x.copy()
    for col in CATEGORIES:
        x_lightgbm[col] = x_lightgbm[col].astype("category")
    x_ridge = fichier_ridge["preparation"].transform(x)

    predictions_log = {
        "ridge": float(fichier_ridge["ridge"].predict(x_ridge)[0]),
        "lightgbm": float(modele_lightgbm.predict(x_lightgbm)[0]),
        "catboost": float(modele_catboost.predict(x)[0]),
    }
    predictions = {}
    for cle, pred_log in predictions_log.items():
        # fourchette calculée dans 03 avec les erreurs de la validation
        intervalle = RESULTATS["modeles"][cle]["intervalle"]
        predictions[cle] = {
            "nom": MODELES[cle],
            "prix": round(float(np.expm1(pred_log))),
            "bas": round(float(np.expm1(pred_log + intervalle["q_bas"]))),
            "haut": round(float(np.expm1(pred_log + intervalle["q_haut"]))),
            "mae": RESULTATS["modeles"][cle]["global"]["mae_euros"],
        }

    # explication avec CatBoost : les valeurs SHAP disent combien chaque variable a poussé le prix vers le haut ou le bas
    shap = modele_catboost.get_feature_importance(Pool(x, cat_features=CATEGORIES), type="ShapValues")[0]
    effets = []
    for nom, valeur_shap in zip(FEATURES, shap[:-1]):
        effets.append({
            "nom": nom_variable(nom),
            "valeur": afficher(nom, ligne[nom]),
            "effet_pct": round(float((np.exp(valeur_shap) - 1) * 100), 1),
        })
    effets = sorted(effets, key=lambda e: -abs(e["effet_pct"]))[:7]

    # logements comparables : même type, capacité proche, les plus proches de l'adresse
    candidats = sous[(sous["type_logement"] == ligne["type_logement"])
                     & ((sous["capacite"] - ligne["capacite"]).abs() <= 1)].copy()
    candidats["distance"] = distance_km(lat, lon, candidats["latitude"], candidats["longitude"])
    comparables = [
        {
            "prix": round(float(r.prix)),
            "quartier": r.quartier,
            "capacite": int(r.capacite),
            "distance_km": round(float(r.distance), 1),
            "lien": f"https://www.airbnb.com/rooms/{int(r.id)}",
        }
        for r in candidats.nsmallest(5, "distance").itertuples()
    ]

    return jsonify(
        ville=ville,
        ville_nom=NOMS_VILLES.get(ville, ville),
        quartier=quartier,
        predictions=predictions,
        prix_median_quartier=round(float(sous[sous["quartier"] == quartier]["prix"].median())),
        effets=effets,
        comparables=comparables,
    )


if __name__ == "__main__":
    adresse = "http://127.0.0.1:5000"
    print(f"Application disponible sur {adresse} (Ctrl+C pour arrêter)")
    threading.Timer(1.5, lambda: webbrowser.open(adresse)).start()   # ouvre le navigateur tout seul
    app.run(host="127.0.0.1", port=5000, debug=False)
