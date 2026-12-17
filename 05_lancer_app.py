# 05 - Lancement de l'application web
# Petit serveur Flask : il sert la page du dossier web/ et répond à la demande d'estimation.
# Pour lancer : python 05_lancer_app.py puis ouvrir http://127.0.0.1:5000

import json
import threading
import webbrowser
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostRegressor, Pool
from flask import Flask, jsonify, request, send_from_directory

from outils import EQUIPEMENTS, NOMS_VILLES, distance_au_centre, distance_km, nom_variable

RACINE = Path(__file__).parent
DOSSIER_MODELES = RACINE / "modeles"

app = Flask(__name__, static_folder="web", static_url_path="/web")

# ---------- chargement au démarrage ----------
modele = CatBoostRegressor()
modele.load_model(str(DOSSIER_MODELES / "modele_catboost.cbm"))

RESULTATS = json.loads((DOSSIER_MODELES / "resultats.json").read_text(encoding="utf-8"))
DONNEES = json.loads((DOSSIER_MODELES / "donnees_app.json").read_text(encoding="utf-8"))
FEATURES = RESULTATS["features"]
CATEGORIES = RESULTATS["categories"]
Q_BAS = RESULTATS["intervalle"]["q_bas"]
Q_HAUT = RESULTATS["intervalle"]["q_haut"]

# annonces récentes, rangées par ville (pour trouver le quartier et les logements comparables)
ANNONCES = pd.read_csv(DOSSIER_MODELES / "annonces_recentes.csv")
PAR_VILLE = {v: g.reset_index(drop=True) for v, g in ANNONCES.groupby("ville")}


def nombre(donnees, cle, defaut):
    """Lit un nombre envoyé par le formulaire, et prend la valeur par défaut si c'est vide."""
    valeur = donnees.get(cle)
    if valeur is None or valeur == "":
        return defaut
    return float(valeur)


def afficher(nom, valeur):
    """Texte à montrer à côté d'une variable dans l'explication."""
    if nom.startswith("eq_") or nom in ("superhost", "reservation_instantanee", "salle_de_bain_partagee"):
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


@app.get("/")
def accueil():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/donnees")
def api_donnees():
    return jsonify(DONNEES)


@app.get("/api/resultats")
def api_resultats():
    return jsonify(RESULTATS)


@app.post("/api/estimer")
def api_estimer():
    d = request.get_json(silent=True) or {}

    ville = d.get("ville")
    if ville not in PAR_VILLE:
        return jsonify(erreur="Ville inconnue"), 400

    centre = DONNEES["villes"][ville]["centre"]
    lat = nombre(d, "latitude", centre[0])
    lon = nombre(d, "longitude", centre[1])
    sous = PAR_VILLE[ville]

    # le quartier : celui de l'annonce la plus proche du point cliqué sur la carte
    ecart = (sous["latitude"] - lat) ** 2 + ((sous["longitude"] - lon) * np.cos(np.radians(lat))) ** 2
    quartier = sous.loc[ecart.idxmin(), "quartier"]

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
        "reservation_instantanee": int(bool(d.get("reservation_instantanee"))),
        "anciennete_hote_ans": nombre(d, "anciennete_hote_ans", defauts["anciennete_hote_ans"]),
        "nb_annonces_hote": nombre(d, "nb_annonces_hote", defauts["nb_annonces_hote"]),
        "nuits_min": nombre(d, "nuits_min", defauts["nuits_min"]),
        "mois": int(nombre(d, "mois", defauts["mois"])),
    }
    for cle in EQUIPEMENTS:
        ligne["eq_" + cle] = int(cle in equipements_choisis)

    x = pd.DataFrame([ligne])[FEATURES]

    # prix prédit (le modèle travaille en log) et fourchette
    pred_log = float(modele.predict(x)[0])
    prix = float(np.expm1(pred_log))
    bas = float(np.expm1(pred_log + Q_BAS))
    haut = float(np.expm1(pred_log + Q_HAUT))

    # explication : les valeurs SHAP disent combien chaque variable a poussé le prix vers le haut ou le bas
    shap = modele.get_feature_importance(Pool(x, cat_features=CATEGORIES), type="ShapValues")[0]
    effets = []
    for nom, valeur_shap in zip(FEATURES, shap[:-1]):
        effets.append({
            "nom": nom_variable(nom),
            "valeur": afficher(nom, ligne[nom]),
            "effet_pct": round(float((np.exp(valeur_shap) - 1) * 100), 1),
        })
    effets = sorted(effets, key=lambda e: -abs(e["effet_pct"]))[:7]

    # logements comparables : même type, capacité proche, les plus proches géographiquement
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

    mediane_quartier = sous[sous["quartier"] == quartier]["prix"].median()

    return jsonify(
        prix=round(prix),
        bas=round(bas),
        haut=round(haut),
        quartier=quartier,
        prix_median_quartier=round(float(mediane_quartier)),
        effets=effets,
        comparables=comparables,
    )


if __name__ == "__main__":
    adresse = "http://127.0.0.1:5000"
    print(f"Application disponible sur {adresse} (Ctrl+C pour arrêter)")
    threading.Timer(1.5, lambda: webbrowser.open(adresse)).start()   # ouvre le navigateur tout seul
    app.run(host="127.0.0.1", port=5000, debug=False)
