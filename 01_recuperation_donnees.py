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


# Les anciennes dates n'apparaissent sur le site qu'après un clic sur "show archived data" :
# requests ne les voit pas, donc on les ajoute à la main (région, dates).
ARCHIVES = {
    "bordeaux": ("nouvelle-aquitaine", ["2025-12-22", "2026-03-25", "2026-06-22"]),
    "lyon": ("auvergne-rhone-alpes", ["2025-12-22", "2026-03-25", "2026-06-22"]),
    "paris": ("ile-de-france", ["2025-12-13", "2026-03-21", "2026-06-16"]),
    # %C3%A9 est la façon d'écrire "é" dans une adresse web
    "pays-basque": ("pyr%C3%A9n%C3%A9es-atlantiques", ["2025-12-25", "2026-03-26", "2026-06-23"]),
}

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
    reponse.encoding = "utf-8"  # sinon les accents de "pyrénées" sont mal lus
    liens = trouver_liens(reponse.text)

    if not liens:
        print("Je n'ai trouvé aucun lien, le site a peut-être changé de forme.")
        return

    # on ajoute les anciennes dates
    for ville, (region, dates) in ARCHIVES.items():
        for date in dates:
            liens[(ville, date)] = (
                f"https://data.insideairbnb.com/france/{region}/{ville}/{date}/data/listings.csv.gz"
            )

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