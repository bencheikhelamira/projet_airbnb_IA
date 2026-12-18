# Petites infos et fonctions qu'on réutilise dans plusieurs scripts
import numpy as np

# noms propres pour l'affichage (les clés sont celles utilisées dans les noms de fichiers)
NOMS_VILLES = {
    "bordeaux": "Bordeaux",
    "lyon": "Lyon",
    "paris": "Paris",
    "pays-basque": "Pays Basque",
}

# les modèles, dans l'ordre où on les affiche
MODELES = {
    "baseline": "Baseline",
    "ridge": "Ridge",
    "lightgbm": "LightGBM",
    "catboost": "CatBoost",
}

# points de référence pour calculer la distance au centre
# pour le Pays Basque j'en mets plusieurs car la zone est très étalée
CENTRES = {
    "bordeaux": [(44.8412, -0.5698)],   # place de la Bourse
    "lyon": [(45.7578, 4.8320)],        # place Bellecour
    "paris": [(48.8530, 2.3499)],       # Notre-Dame
    "pays-basque": [
        (43.4833, -1.5586),  # Biarritz
        (43.4933, -1.4750),  # Bayonne
        (43.3883, -1.6606),  # Saint-Jean-de-Luz
        (43.3606, -1.7745),  # Hendaye
    ],
}

# équipements : clé -> (nom affiché, mots à chercher dans la colonne amenities)
# les mots sont en minuscules, on cherche en anglais (langue du site) et en français au cas où
EQUIPEMENTS = {
    "wifi": ("Wifi", ["wifi", "wi-fi"]),
    "cuisine": ("Cuisine", ["kitchen", "cuisine"]),
    "lave_linge": ("Lave-linge", ["(?<!dish)washer", "lave-linge"]),   # le (?<!dish) évite de compter "dishwasher"
    "lave_vaisselle": ("Lave-vaisselle", ["dishwasher", "lave-vaisselle"]),
    "climatisation": ("Climatisation", ["air conditioning", "climatisation"]),
    "chauffage": ("Chauffage", ["heating", "chauffage"]),
    "tv": ("Télé", ["tv", "télé"]),
    "parking": ("Parking", ["parking", "garage"]),
    "ascenseur": ("Ascenseur", ["elevator", "ascenseur"]),
    "balcon_terrasse": ("Balcon ou terrasse", ["balcony", "patio", "terrace", "balcon", "terrasse"]),
    "jardin": ("Jardin", ["garden", "backyard", "jardin"]),
    "piscine": ("Piscine", ["pool", "piscine"]),
    "jacuzzi": ("Jacuzzi", ["hot tub", "jacuzzi"]),
    "vue": ("Belle vue", ["view", "vue"]),
    "vue_mer": ("Vue mer", ["sea view", "ocean view", "beach view", "vue mer", "vue sur la mer"]),
    "acces_plage": ("Accès plage", ["beach access", "beachfront", "plage"]),
    "arrivee_autonome": ("Arrivée autonome", ["self check-in", "lockbox", "keypad", "smart lock"]),
    "bebe": ("Équipement bébé", ["crib", "high chair", "lit bébé"]),
}

# noms lisibles des variables du modèle (pour les graphiques et les explications)
NOMS_VARIABLES = {
    "ville": "Ville",
    "quartier": "Quartier",
    "type_logement": "Type de logement",
    "type_propriete": "Type de bien",
    "latitude": "Position (nord / sud)",
    "longitude": "Position (est / ouest)",
    "distance_centre_km": "Distance au centre",
    "capacite": "Nombre de voyageurs",
    "chambres": "Chambres",
    "lits": "Lits",
    "salles_de_bain": "Salles de bain",
    "salle_de_bain_partagee": "Salle de bain partagée",
    "nb_equipements": "Nombre d'équipements",
    "nb_avis": "Nombre d'avis",
    "note_globale": "Note des voyageurs",
    "superhost": "Superhôte",
    "anciennete_hote_ans": "Ancienneté de l'hôte",
    "nb_annonces_hote": "Annonces de l'hôte",
    "nuits_min": "Nuits minimum",
    "mois": "Mois",
}


def nom_variable(nom):
    """Renvoie un nom lisible pour une variable du modèle."""
    if nom.startswith("eq_"):
        cle = nom[3:]
        if cle in EQUIPEMENTS:
            return EQUIPEMENTS[cle][0]
    return NOMS_VARIABLES.get(nom, nom)


def distance_km(lat1, lon1, lat2, lon2):
    """Distance à vol d'oiseau en km (formule de haversine), marche avec des tableaux numpy."""
    rayon = 6371
    p1 = np.radians(lat1)
    p2 = np.radians(lat2)
    dp = p2 - p1
    dl = np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * rayon * np.arcsin(np.sqrt(a))


def distance_au_centre(ville, lat, lon):
    """Distance au centre le plus proche de la ville."""
    distances = [distance_km(lat, lon, c[0], c[1]) for c in CENTRES[ville]]
    return np.min(distances, axis=0)
