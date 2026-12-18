# 04 - Préparation des données pour l'application web
# On résume les données propres dans de petits fichiers faciles à charger par le site :
#   - modeles/donnees_app.json : stats par ville, points de la carte, graphiques de la partie visualisation...
#   - modeles/annonces_recentes.csv : les annonces de la dernière date (pour trouver le quartier et les logements comparables)

import json
from pathlib import Path

import numpy as np
import pandas as pd

from outils import CENTRES, EQUIPEMENTS, NOMS_VILLES

RACINE = Path(__file__).parent
DOSSIER_PROPRE = RACINE / "data" / "propre"
DOSSIER_MODELES = RACINE / "modeles"

NB_POINTS_CARTE = 1500   # nombre d'annonces affichées sur la carte pour chaque ville


def prime_equipements(actuel):
    """Pour chaque équipement : prix médian avec, prix médian sans, et l'écart en %."""
    lignes = []
    for cle, (libelle, _) in EQUIPEMENTS.items():
        colonne = "eq_" + cle
        if colonne not in actuel.columns:
            continue
        avec = actuel[actuel[colonne] == 1]["prix"]
        sans = actuel[actuel[colonne] == 0]["prix"]
        # si presque personne n'a (ou n'a pas) l'équipement, la comparaison ne veut rien dire
        if len(avec) < 30 or len(sans) < 30:
            continue
        ecart = (avec.median() / sans.median() - 1) * 100
        lignes.append({"libelle": libelle, "avec": round(float(avec.median()), 1),
                       "sans": round(float(sans.median()), 1), "ecart_pct": round(float(ecart), 1)})
    return sorted(lignes, key=lambda x: -x["ecart_pct"])


def main():
    DOSSIER_MODELES.mkdir(exist_ok=True)

    fichiers = sorted(DOSSIER_PROPRE.glob("*.csv"))
    if not fichiers:
        print("Il n'y a rien dans data/propre, lance d'abord 02_nettoyage_features.py")
        return

    villes = {}
    recentes = []
    date_max = None   # la date la plus récente toutes villes confondues

    for fichier in fichiers:
        ville = fichier.stem
        df = pd.read_csv(fichier, parse_dates=["date_snapshot"])

        # pour la carte et les stats on prend seulement la date la plus récente
        derniere = df["date_snapshot"].max()
        if date_max is None or derniere > date_max:
            date_max = derniere
        actuel = df[df["date_snapshot"] == derniere]
        recentes.append(actuel[["id", "ville", "quartier", "latitude", "longitude", "capacite", "type_logement", "prix"]])

        # prix médian par quartier (on ignore les quartiers avec moins de 10 annonces, pas fiable)
        par_quartier = actuel.groupby("quartier")["prix"].agg(["count", "median"]).reset_index()
        fiables = par_quartier[par_quartier["count"] >= 10]
        if fiables.empty:
            fiables = par_quartier
        fiables = fiables.sort_values("median", ascending=False).head(10)
        quartiers = [
            {"nom": r.quartier, "nb": int(r.count), "prix_median": round(float(r.median), 1)}
            for r in fiables.itertuples()
        ]

        # répartition des prix en tranches
        bornes = [0, 50, 75, 100, 150, 200, 300, 500, 1000]
        etiquettes = ["moins de 50", "50 à 75", "75 à 100", "100 à 150", "150 à 200", "200 à 300", "300 à 500", "plus de 500"]
        tranches = pd.cut(actuel["prix"], bins=bornes, labels=etiquettes, right=False)
        pourcentages = (tranches.value_counts(normalize=True).reindex(etiquettes) * 100).round(1)

        # évolution du prix médian entre les dates
        evolution = df.groupby("date_snapshot")["prix"].agg(["median", "count"]).reset_index()
        evolution = [
            {"date": str(r.date_snapshot.date()), "prix_median": round(float(r.median), 1), "nb": int(r.count)}
            for r in evolution.itertuples()
        ]

        # prix médian selon la distance au centre
        bornes_km = [0, 1, 2, 4, 8, 1000]
        noms_km = ["moins de 1 km", "1 à 2 km", "2 à 4 km", "4 à 8 km", "plus de 8 km"]
        bandes = pd.cut(actuel["distance_centre_km"], bins=bornes_km, labels=noms_km, right=False)
        par_distance = actuel.groupby(bandes, observed=True)["prix"].agg(["count", "median"])
        distance = [
            {"bande": str(b), "prix_median": round(float(r["median"]), 1), "nb": int(r["count"])}
            for b, r in par_distance.iterrows() if r["count"] >= 10
        ]

        # prix médian selon le type de logement
        par_type = actuel.groupby("type_logement")["prix"].agg(["count", "median"]).reset_index()
        types = [
            {"nom": r.type_logement, "nb": int(r.count), "prix_median": round(float(r.median), 1)}
            for r in par_type.itertuples() if r.count >= 10
        ]

        # prix médian selon le nombre de voyageurs (on regroupe à partir de 7)
        cap = actuel["capacite"].clip(upper=7)
        par_cap = actuel.groupby(cap)["prix"].agg(["count", "median"])
        capacite = [
            {"voyageurs": ("7 et plus" if c >= 7 else str(int(c))), "prix_median": round(float(r["median"]), 1)}
            for c, r in par_cap.iterrows() if r["count"] >= 10
        ]

        # un échantillon d'annonces pour la carte : [lat, lon, prix, quartier, type, capacité]
        echantillon = actuel.sample(min(NB_POINTS_CARTE, len(actuel)), random_state=42)
        points = [
            [round(float(r.latitude), 5), round(float(r.longitude), 5), round(float(r.prix)),
             r.quartier, r.type_logement, int(r.capacite)]
            for r in echantillon.itertuples()
        ]

        # position de la bulle sur la carte de France : le milieu des points de référence de la ville
        reperes = np.array(CENTRES[ville])

        villes[ville] = {
            "nom": NOMS_VILLES.get(ville, ville),
            "centre": [round(float(actuel["latitude"].median()), 5), round(float(actuel["longitude"].median()), 5)],
            "position_france": [round(float(reperes[:, 0].mean()), 4), round(float(reperes[:, 1].mean()), 4)],
            "date": str(derniere.date()),
            "nb_annonces": int(len(actuel)),
            "nb_annonces_total": int(df["id"].nunique()),
            "prix_median": round(float(actuel["prix"].median()), 1),
            "prix_moyen": round(float(actuel["prix"].mean()), 1),
            "note_mediane": round(float(actuel["note_globale"].median()), 2) if actuel["note_globale"].notna().any() else None,
            "part_superhost": round(float(actuel["superhost"].mean() * 100), 1),
            "nb_equipements_median": int(actuel["nb_equipements"].median()),
            "quartiers": quartiers,
            "repartition": {"etiquettes": etiquettes, "pourcentages": [float(x) for x in pourcentages.fillna(0)]},
            "evolution": evolution,
            "distance": distance,
            "types": types,
            "capacite": capacite,
            "equipements": prime_equipements(actuel),
            "points": points,
        }
        print(f"{ville} : {len(actuel)} annonces au {derniere.date()}")

    # valeurs par défaut pour les champs "avancés" du formulaire
    toutes = pd.concat(recentes, ignore_index=True)
    defauts = {
        "mois": int(date_max.month),
        "nuits_min": 2,
        "nb_annonces_hote": 1,
        "anciennete_hote_ans": 3,
    }

    # les types possibles pour les listes déroulantes
    types_logement = sorted(toutes["type_logement"].unique().tolist())
    types_propriete = ["Appartement", "Maison", "Hôtel", "Chambre d'hôtes", "Autre"]

    donnees = {
        "villes": villes,
        "total": {
            "nb_annonces": int(sum(v["nb_annonces"] for v in villes.values())),
            "prix_median": round(float(toutes["prix"].median()), 1),
        },
        "equipements": [{"cle": cle, "libelle": libelle} for cle, (libelle, _) in EQUIPEMENTS.items()],
        "types_logement": types_logement,
        "types_propriete": types_propriete,
        "defauts": defauts,
    }
    (DOSSIER_MODELES / "donnees_app.json").write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    toutes.to_csv(DOSSIER_MODELES / "annonces_recentes.csv", index=False, encoding="utf-8")

    print("\nTerminé, fichiers créés dans le dossier modeles")


if __name__ == "__main__":
    main()
