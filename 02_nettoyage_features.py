# 02 - Nettoyage et création des colonnes
# On lit tous les fichiers de data/brut, on garde les colonnes utiles, on nettoie
# et on ajoute des colonnes qui aident à expliquer le prix.
# Résultat : un CSV propre par ville dans data/propre (avec toutes les dates dedans)

import json
from pathlib import Path

import numpy as np
import pandas as pd

from outils import EQUIPEMENTS, distance_au_centre

DOSSIER_BRUT = Path(__file__).parent / "data" / "brut"
DOSSIER_PROPRE = Path(__file__).parent / "data" / "propre"

# on enlève les prix bizarres (0 euro, ou des prix de 20000 euros qui sont sûrement des erreurs)
PRIX_MIN = 15
PRIX_MAX = 1000

# les colonnes du fichier brut dont on a besoin (il y en a plus de 70, on ne garde pas tout)
COLONNES_BRUTES = [
    "id", "price", "neighbourhood_cleansed", "latitude", "longitude",
    "room_type", "property_type", "accommodates", "bathrooms", "bathrooms_text",
    "bedrooms", "beds", "amenities", "minimum_nights", "number_of_reviews",
    "review_scores_rating", "host_is_superhost", "hosts_time_as_host_years",
    "hosts_time_as_host_months", "calculated_host_listings_count",
]

# room_type en français
TYPES_LOGEMENT = {
    "Entire home/apt": "Logement entier",
    "Private room": "Chambre privée",
    "Shared room": "Chambre partagée",
    "Hotel room": "Chambre d'hôtel",
}


def regrouper_type_propriete(serie):
    """property_type a plein de valeurs différentes, on les regroupe en 5 grandes familles."""
    t = serie.fillna("").str.lower()
    conditions = [
        t.str.contains("bed and breakfast"),
        t.str.contains("hotel|hostel"),
        t.str.contains("house|home|villa|cottage|bungalow|chalet|cabin"),
        t.str.contains("apartment|rental unit|condo|loft|flat"),
    ]
    choix = ["Chambre d'hôtes", "Hôtel", "Maison", "Appartement"]
    return pd.Series(np.select(conditions, choix, default="Autre"), index=serie.index)


def compter_equipements(texte):
    """La colonne amenities est une liste écrite en texte, on compte les éléments."""
    try:
        return len(json.loads(texte))
    except Exception:
        return 0


def nettoyer_fichier(chemin):
    # le nom du fichier contient la ville et la date, par exemple paris_2026-09-16.csv.gz
    nom = chemin.name.replace(".csv.gz", "")
    ville, date = nom.rsplit("_", 1)

    df = pd.read_csv(chemin, usecols=lambda c: c in COLONNES_BRUTES, low_memory=False)

    # certaines colonnes n'existent pas dans les vieux fichiers, on les crée vides
    for col in COLONNES_BRUTES:
        if col not in df.columns:
            df[col] = np.nan

    df["ville"] = ville
    df["date_snapshot"] = pd.to_datetime(date)

    # --- le prix (ce qu'on veut prédire) ---
    # il est écrit comme du texte : "$1,234.00", on garde juste les chiffres et le point
    df["prix"] = pd.to_numeric(
        df["price"].astype(str).str.replace(r"[^0-9.]", "", regex=True), errors="coerce"
    )
    avant = len(df)

    # certains fichiers n'ont aucun prix (ceux de décembre 2025), on les ignore
    if df["prix"].notna().sum() == 0:
        print(f"  {nom} : aucun prix dans ce fichier, on l'ignore")
        return None

    df = df[df["prix"].between(PRIX_MIN, PRIX_MAX)]

    # on enlève les lignes où il manque la position ou le quartier, impossible de les utiliser
    df = df.dropna(subset=["latitude", "longitude", "neighbourhood_cleansed", "accommodates"])
    df = df.drop_duplicates(subset="id").copy()

    # --- infos de base du logement ---
    df["quartier"] = df["neighbourhood_cleansed"]
    df["type_logement"] = df["room_type"].map(TYPES_LOGEMENT).fillna("Autre")
    df["type_propriete"] = regrouper_type_propriete(df["property_type"])
    df["capacite"] = df["accommodates"]
    df["chambres"] = df["bedrooms"]   # on laisse les valeurs manquantes, CatBoost sait les gérer
    df["lits"] = df["beds"]

    # salles de bain : la colonne bathrooms est parfois vide, dans ce cas on lit le texte ("1.5 baths")
    texte_sdb = df["bathrooms_text"].astype(str).str.lower()
    nb_sdb = texte_sdb.str.extract(r"(\d+\.?\d*)")[0].astype(float)
    demi = texte_sdb.str.contains("half")           # "half-bath" n'a pas de chiffre
    nb_sdb = nb_sdb.fillna(demi.map({True: 0.5, False: np.nan}))
    df["salles_de_bain"] = df["bathrooms"].fillna(nb_sdb)
    df["salle_de_bain_partagee"] = texte_sdb.str.contains("shared|partag").astype(int)

    # --- distance au centre-ville (en km) ---
    df["distance_centre_km"] = distance_au_centre(ville, df["latitude"], df["longitude"]).round(3)

    # --- équipements ---
    df["nb_equipements"] = df["amenities"].fillna("[]").apply(compter_equipements)
    equip = df["amenities"].fillna("[]").str.lower()
    equip = equip.str.replace("pool table", "", regex=False)  # sinon un billard compte comme une piscine
    for cle, (libelle, mots) in EQUIPEMENTS.items():
        df["eq_" + cle] = equip.str.contains("|".join(mots)).astype(int)

    # --- avis et hôte ---
    df["nb_avis"] = df["number_of_reviews"]
    df["note_globale"] = df["review_scores_rating"]   # vide quand il n'y a pas d'avis
    df["superhost"] = (df["host_is_superhost"] == "t").astype(int)
    # dans les fichiers récents la date host_since est vide, mais on a l'ancienneté en années et en mois
    df["anciennete_hote_ans"] = (df["hosts_time_as_host_years"] + df["hosts_time_as_host_months"] / 12).round(2)
    df["nb_annonces_hote"] = df["calculated_host_listings_count"]
    df["nuits_min"] = df["minimum_nights"].clip(upper=365)

    # --- la saison : le mois du fichier ---
    df["mois"] = df["date_snapshot"].dt.month

    print(f"  {nom} : {len(df)} annonces gardées sur {avant}")
    return df


def main():
    DOSSIER_PROPRE.mkdir(parents=True, exist_ok=True)

    fichiers = sorted(DOSSIER_BRUT.glob("*.csv.gz"))
    if not fichiers:
        print("Il n'y a rien dans data/brut, lance d'abord 01_recuperation_donnees.py")
        return

    print("Nettoyage des fichiers :")
    morceaux = [nettoyer_fichier(f) for f in fichiers]
    morceaux = [m for m in morceaux if m is not None]   # on retire les fichiers ignorés
    tout = pd.concat(morceaux, ignore_index=True)

    colonnes_finales = (
        ["id", "date_snapshot", "ville", "quartier", "type_logement", "type_propriete",
         "latitude", "longitude", "distance_centre_km", "capacite", "chambres", "lits",
         "salles_de_bain", "salle_de_bain_partagee", "nb_equipements"]
        + ["eq_" + cle for cle in EQUIPEMENTS]
        + ["nb_avis", "note_globale", "superhost",
           "anciennete_hote_ans", "nb_annonces_hote", "nuits_min", "mois", "prix"]
    )
    tout = tout[colonnes_finales]

    # un fichier propre par ville, avec toutes les dates dedans
    for ville, groupe in tout.groupby("ville"):
        groupe.to_csv(DOSSIER_PROPRE / f"{ville}.csv", index=False, encoding="utf-8")
        print(f"{ville} : {len(groupe)} lignes, {groupe['id'].nunique()} annonces différentes")

    print("\nTerminé, les fichiers sont dans data/propre")


if __name__ == "__main__":
    main()
