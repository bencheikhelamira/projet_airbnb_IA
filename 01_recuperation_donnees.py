# 01 - Récupération des données Inside Airbnb
# Le script va sur la page "get the data", repère tous les fichiers listings.csv.gz
# des 4 villes (toutes les dates dispo) et les télécharge dans data/brut
# Si on le relance, il ne retélécharge pas ce qu'on a déjà.

import re
import time
from pathlib import Path

import requests

URL_PAGE = "https://insideairbnb.com/fr/get-the-data/"

# les villes qu'on veut, écrites comme dans les liens du site
VILLES = ["bordeaux", "lyon", "paris", "pays-basque"]

DOSSIER_BRUT = Path(__file__).parent / "data" / "brut"

# le site répond mieux quand on se présente comme un navigateur
ENTETES = {"User-Agent": "Mozilla/5.0"}


def trouver_liens(html):
    """Cherche dans le code de la page tous les liens listings.csv.gz des villes choisies."""
    motif = re.compile(
        r"https://data\.insideairbnb\.com/france/[^/\"'\s<>]+/("
        + "|".join(VILLES)
        + r")/(\d{4}-\d{2}-\d{2})/data/listings\.csv\.gz"
    )
    liens = {}
    for m in motif.finditer(html):
        ville, date = m.group(1), m.group(2)
        liens[(ville, date)] = m.group(0)  # un seul lien par ville et par date
    return liens


def telecharger(url, destination):
    """Télécharge un fichier. On écrit dans un .part puis on renomme pour éviter les fichiers coupés."""
    temporaire = destination.with_suffix(".part")
    with requests.get(url, headers=ENTETES, stream=True, timeout=120) as reponse:
        reponse.raise_for_status()
        with open(temporaire, "wb") as f:
            for morceau in reponse.iter_content(chunk_size=1024 * 1024):
                f.write(morceau)
    temporaire.replace(destination)


def main():
    DOSSIER_BRUT.mkdir(parents=True, exist_ok=True)

    print("Je récupère la liste des fichiers sur le site...")
    reponse = requests.get(URL_PAGE, headers=ENTETES, timeout=60)
    reponse.raise_for_status()
    liens = trouver_liens(reponse.text)

    if not liens:
        print("Je n'ai trouvé aucun lien, le site a peut-être changé de forme.")
        return

    # petit résumé : combien de dates par ville
    for ville in VILLES:
        dates = sorted(d for (v, d) in liens if v == ville)
        print(f"{ville} : {len(dates)} dates ({dates[0] if dates else '-'} à {dates[-1] if dates else '-'})")

    print(f"\n{len(liens)} fichiers à avoir au total\n")

    for (ville, date), url in sorted(liens.items()):
        destination = DOSSIER_BRUT / f"{ville}_{date}.csv.gz"

        if destination.exists() and destination.stat().st_size > 0:
            print(f"déjà là : {destination.name}")
            continue

        print(f"téléchargement : {destination.name}")
        try:
            telecharger(url, destination)
        except Exception as erreur:
            # si un fichier plante on continue avec les autres, on relancera le script après
            print(f"  problème avec {destination.name} : {erreur}")
        time.sleep(1)  # on laisse souffler le site

    print("\nTerminé, les fichiers sont dans data/brut")


if __name__ == "__main__":
    main()
