# 03 - Entraînement du modèle
# On sépare train / validation / test, on compare une baseline toute simple
# avec un modèle CatBoost, puis on sauvegarde le modèle et les résultats.

import json
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostRegressor, Pool

from outils import NOMS_VILLES, nom_variable

RACINE = Path(__file__).parent
DOSSIER_PROPRE = RACINE / "data" / "propre"
DOSSIER_MODELES = RACINE / "modeles"

# colonnes de texte, CatBoost les gère tout seul sans qu'on ait besoin de les transformer
CATEGORIES = ["ville", "quartier", "type_logement", "type_propriete"]

# colonnes qui ne servent pas à prédire
PAS_FEATURES = ["id", "date_snapshot", "prix"]


def mesures(vrai, prediction):
    """Les 3 mesures qu'on utilise pour comparer les modèles."""
    erreur = np.abs(prediction - vrai)
    erreur_pct = erreur / vrai
    return {
        "mae_euros": round(float(erreur.mean()), 2),                      # erreur moyenne en euros
        "mediane_erreur_pct": round(float(np.median(erreur_pct) * 100), 2),  # erreur typique en %
        "pct_dans_20pct": round(float((erreur_pct <= 0.2).mean() * 100), 2),  # part des prix à moins de 20% d'écart
    }


def main():
    DOSSIER_MODELES.mkdir(exist_ok=True)

    # ---------- 1. chargement ----------
    fichiers = sorted(DOSSIER_PROPRE.glob("*.csv"))
    if not fichiers:
        print("Il n'y a rien dans data/propre, lance d'abord 02_nettoyage_features.py")
        return

    df = pd.concat(
        [pd.read_csv(f, parse_dates=["date_snapshot"]) for f in fichiers], ignore_index=True
    )
    for col in CATEGORIES:
        df[col] = df[col].fillna("inconnu").astype(str)

    features = [c for c in df.columns if c not in PAS_FEATURES]
    print(f"{len(df)} lignes, {df['id'].nunique()} annonces, {len(features)} variables")

    # ---------- 2. découpage train / validation / test ----------
    # Une même annonce apparaît à plusieurs dates. Si on mélangeait tout au hasard,
    # le modèle verrait la même annonce en train et en test et ça serait de la triche.
    # Donc on découpe par annonce : 70% train, 10% validation, 20% test.
    # Pour la validation et le test on garde seulement la date la plus récente de chaque ville,
    # c'est ce qui ressemble le plus au vrai prix affiché aujourd'hui.
    rng = np.random.default_rng(42)
    ids = df["id"].unique()
    rng.shuffle(ids)
    n = len(ids)
    ids_test = ids[: int(0.2 * n)]
    ids_valid = ids[int(0.2 * n): int(0.3 * n)]

    derniere_date = df.groupby("ville")["date_snapshot"].transform("max")
    est_recent = df["date_snapshot"] == derniere_date

    dans_test = df["id"].isin(ids_test)
    dans_valid = df["id"].isin(ids_valid)

    test = df[dans_test & est_recent]
    valid = df[dans_valid & est_recent]
    train = df[~dans_test & ~dans_valid]
    print(f"train : {len(train)} lignes | validation : {len(valid)} | test : {len(test)}")

    # ---------- 3. baseline ----------
    # le prix médian des annonces du même quartier et du même type de logement
    # si un modèle compliqué ne fait pas mieux que ça, il ne sert à rien
    cles = ["ville", "quartier", "type_logement"]
    medianes = train.groupby(cles)["prix"].median().rename("baseline").reset_index()
    resultats = test[cles + ["type_propriete", "prix"]].merge(medianes, on=cles, how="left")
    # si le quartier n'existe pas dans le train, on prend la médiane de la ville
    mediane_ville = train.groupby("ville")["prix"].median()
    resultats["baseline"] = resultats["baseline"].fillna(resultats["ville"].map(mediane_ville))

    # ---------- 4. le modèle CatBoost ----------
    # on prédit le log du prix : les prix sont très étalés (quelques logements à 800 euros)
    # et le log rend ça plus facile à apprendre. On remet en euros après.
    modele = CatBoostRegressor(
        iterations=1500,
        learning_rate=0.08,
        depth=8,
        loss_function="RMSE",
        cat_features=CATEGORIES,
        early_stopping_rounds=100,   # on s'arrête quand la validation ne s'améliore plus
        random_seed=42,
        verbose=200,
    )
    print("\nEntraînement (ça peut prendre quelques minutes)...")
    modele.fit(
        train[features], np.log1p(train["prix"]),
        eval_set=(valid[features], np.log1p(valid["prix"])),
    )

    pred_log = modele.predict(test[features])
    resultats["modele"] = np.expm1(pred_log)

    # ---------- 5. résultats ----------
    vrai = resultats["prix"].to_numpy()
    global_ = {
        "baseline": mesures(vrai, resultats["baseline"].to_numpy()),
        "modele": mesures(vrai, resultats["modele"].to_numpy()),
    }

    par_ville = {}
    for ville, g in resultats.groupby("ville"):
        par_ville[ville] = {
            "nom": NOMS_VILLES.get(ville, ville),
            "nb_test": int(len(g)),
            "baseline": mesures(g["prix"].to_numpy(), g["baseline"].to_numpy()),
            "modele": mesures(g["prix"].to_numpy(), g["modele"].to_numpy()),
        }

    print("\nBaseline :", global_["baseline"])
    print("CatBoost :", global_["modele"])

    # ---------- 6. fourchette de prix ----------
    # on regarde les erreurs (en log) sur la validation et on garde les quantiles 10% et 90%
    # ça donne une fourchette dans laquelle le vrai prix tombe environ 8 fois sur 10
    residus = np.log1p(valid["prix"].to_numpy()) - modele.predict(valid[features])
    q_bas, q_haut = np.quantile(residus, [0.1, 0.9])
    borne_basse = np.expm1(pred_log + q_bas)
    borne_haute = np.expm1(pred_log + q_haut)
    couverture = float(((vrai >= borne_basse) & (vrai <= borne_haute)).mean() * 100)
    print(f"Fourchette : le vrai prix est dedans pour {couverture:.1f}% des annonces test")

    # ---------- 7. importance des variables ----------
    importances = modele.get_feature_importance()
    classement = sorted(zip(features, importances), key=lambda x: -x[1])[:15]
    importance = [
        {"variable": nom, "libelle": nom_variable(nom), "importance": round(float(v), 2)}
        for nom, v in classement
    ]

    # ---------- 8. sauvegarde ----------
    modele.save_model(str(DOSSIER_MODELES / "modele_catboost.cbm"))

    # un échantillon pour le graphique prix réel / prix prédit de l'application
    echantillon = resultats.sample(min(1500, len(resultats)), random_state=1)
    points = [
        {
            "ville": r.ville, "quartier": r.quartier, "type": r.type_logement,
            "reel": round(float(r.prix), 1), "predit": round(float(r.modele), 1),
        }
        for r in echantillon.itertuples()
    ]

    sortie = {
        "features": features,
        "categories": CATEGORIES,
        "global": global_,
        "par_ville": par_ville,
        "intervalle": {
            "q_bas": float(q_bas), "q_haut": float(q_haut), "couverture_test": round(couverture, 1),
        },
        "importance": importance,
        "points": points,
        "nb_train": int(len(train)),
        "nb_test": int(len(test)),
        "date_derniere": str(df["date_snapshot"].max().date()),
    }
    (DOSSIER_MODELES / "resultats.json").write_text(
        json.dumps(sortie, ensure_ascii=False), encoding="utf-8"
    )
    print("\nModèle et résultats sauvegardés dans le dossier modeles")


if __name__ == "__main__":
    main()
