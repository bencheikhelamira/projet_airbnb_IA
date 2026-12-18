# 03 - Entraînement des modèles
# On sépare train / validation / test, puis on compare 4 choses sur exactement les mêmes annonces :
#   - une baseline toute simple (prix médian du quartier)
#   - Ridge (modèle linéaire)
#   - LightGBM (arbres, gradient boosting)
#   - CatBoost (arbres, gradient boosting)
# On sauvegarde les modèles et toutes les métriques pour l'application.

import json
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from catboost import CatBoostRegressor
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from outils import MODELES, NOMS_VILLES, nom_variable

RACINE = Path(__file__).parent
DOSSIER_PROPRE = RACINE / "data" / "propre"
DOSSIER_MODELES = RACINE / "modeles"

# colonnes de texte (CatBoost et LightGBM savent les gérer, pour Ridge on les transforme en 0/1)
CATEGORIES = ["ville", "quartier", "type_logement", "type_propriete"]

# colonnes qui ne servent pas à prédire
PAS_FEATURES = ["id", "date_snapshot", "prix"]


def mesures(vrai, prediction):
    """Les métriques qu'on utilise pour comparer les modèles (en euros ou en pourcentage)."""
    erreur = prediction - vrai
    erreur_abs = np.abs(erreur)
    erreur_pct = erreur_abs / vrai
    return {
        "mae_euros": round(float(erreur_abs.mean()), 2),                          # erreur moyenne en euros
        "rmse_euros": round(float(np.sqrt((erreur ** 2).mean())), 2),             # pénalise plus les grosses erreurs
        "r2": round(float(1 - (erreur ** 2).sum() / ((vrai - vrai.mean()) ** 2).sum()), 3),
        "mediane_erreur_pct": round(float(np.median(erreur_pct) * 100), 2),       # erreur typique en %
        "pct_dans_20pct": round(float((erreur_pct <= 0.2).mean() * 100), 2),      # part des prix à moins de 20% d'écart
    }


def pour_lightgbm(x):
    """LightGBM veut les colonnes de texte au format 'category'."""
    x = x.copy()
    for col in CATEGORIES:
        x[col] = x[col].astype("category")
    return x


def importance_en_pourcent(noms, valeurs, nombre=15):
    """Classement des variables les plus importantes, ramené à un total de 100%."""
    valeurs = np.asarray(valeurs, dtype=float)
    valeurs = valeurs / valeurs.sum() * 100
    classement = sorted(zip(noms, valeurs), key=lambda x: -x[1])[:nombre]
    return [
        {"variable": nom, "libelle": nom_variable(nom), "importance": round(float(v), 2)}
        for nom, v in classement
    ]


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
    colonnes_num = [c for c in features if c not in CATEGORIES]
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

    # on prédit le log du prix : les prix sont très étalés (quelques logements à 800 euros)
    # et le log rend ça plus facile à apprendre. On remet en euros après.
    y_train = np.log1p(train["prix"])
    y_valid = np.log1p(valid["prix"])

    # on garde ici les prédictions (en log) de chaque modèle sur la validation et sur le test
    pred_valid = {}
    pred_test = {}

    # ---------- 3. baseline ----------
    # le prix médian des annonces du même quartier et du même type de logement
    # si un modèle compliqué ne fait pas mieux que ça, il ne sert à rien
    cles = ["ville", "quartier", "type_logement"]
    medianes = train.groupby(cles)["prix"].median().rename("baseline").reset_index()
    mediane_ville = train.groupby("ville")["prix"].median()

    def baseline(x):
        fusion = x[cles].merge(medianes, on=cles, how="left")
        prix = fusion["baseline"].to_numpy().copy()
        # si le quartier n'existe pas dans le train, on prend la médiane de la ville
        manquants = np.isnan(prix)
        prix[manquants] = x["ville"].map(mediane_ville).to_numpy()[manquants]
        return np.log1p(prix)

    pred_valid["baseline"] = baseline(valid)
    pred_test["baseline"] = baseline(test)

    # ---------- 4. Ridge ----------
    # un modèle linéaire a besoin de nombres : on remplace les valeurs manquantes par la médiane,
    # on met les colonnes à la même échelle et on transforme les textes en colonnes 0/1
    print("\nEntraînement de Ridge...")
    preparation = ColumnTransformer([
        ("nombres", make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), colonnes_num),
        ("textes", OneHotEncoder(handle_unknown="ignore"), CATEGORIES),
    ])
    x_train = preparation.fit_transform(train[features])
    x_valid = preparation.transform(valid[features])
    x_test = preparation.transform(test[features])

    # on teste plusieurs forces de régularisation (alpha) et on garde la meilleure sur la validation
    meilleur_ridge, meilleure_erreur = None, np.inf
    for alpha in [0.1, 1, 10, 100]:
        ridge = Ridge(alpha=alpha).fit(x_train, y_train)
        erreur = np.abs(ridge.predict(x_valid) - y_valid).mean()
        print(f"  alpha = {alpha} : erreur de validation {erreur:.4f}")
        if erreur < meilleure_erreur:
            meilleur_ridge, meilleure_erreur = ridge, erreur
    pred_valid["ridge"] = meilleur_ridge.predict(x_valid)
    pred_test["ridge"] = meilleur_ridge.predict(x_test)

    # ---------- 5. LightGBM ----------
    print("\nEntraînement de LightGBM...")
    modele_lgb = lgb.LGBMRegressor(
        n_estimators=3000,
        learning_rate=0.05,
        num_leaves=63,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        random_state=42,
        verbose=-1,
    )
    modele_lgb.fit(
        pour_lightgbm(train[features]), y_train,
        eval_set=[(pour_lightgbm(valid[features]), y_valid)],
        callbacks=[lgb.early_stopping(100, verbose=False)],   # on s'arrête quand la validation ne s'améliore plus
    )
    pred_valid["lightgbm"] = modele_lgb.predict(pour_lightgbm(valid[features]))
    pred_test["lightgbm"] = modele_lgb.predict(pour_lightgbm(test[features]))

    # ---------- 6. CatBoost ----------
    print("\nEntraînement de CatBoost (ça peut prendre quelques minutes)...")
    modele_cb = CatBoostRegressor(
        iterations=1500,
        learning_rate=0.08,
        depth=8,
        loss_function="RMSE",
        cat_features=CATEGORIES,
        early_stopping_rounds=100,
        random_seed=42,
        verbose=200,
        allow_writing_files=False,   # sinon CatBoost crée un dossier catboost_info dans le projet
    )
    modele_cb.fit(train[features], y_train, eval_set=(valid[features], y_valid))
    pred_valid["catboost"] = modele_cb.predict(valid[features])
    pred_test["catboost"] = modele_cb.predict(test[features])

    # ---------- 7. métriques de chaque modèle ----------
    vrai = test["prix"].to_numpy()
    ville_test = test["ville"].to_numpy()
    resultats = {}

    for cle, nom in MODELES.items():
        prix_predit = np.expm1(pred_test[cle])
        par_ville = {}
        for ville in np.unique(ville_test):
            masque = ville_test == ville
            par_ville[ville] = mesures(vrai[masque], prix_predit[masque])
            par_ville[ville]["nom"] = NOMS_VILLES.get(ville, ville)

        # fourchette : on regarde les erreurs (en log) sur la validation et on garde les quantiles 10% et 90%
        # ça donne une fourchette dans laquelle le vrai prix tombe environ 8 fois sur 10
        residus = y_valid.to_numpy() - pred_valid[cle]
        q_bas, q_haut = np.quantile(residus, [0.1, 0.9])
        bas = np.expm1(pred_test[cle] + q_bas)
        haut = np.expm1(pred_test[cle] + q_haut)
        couverture = float(((vrai >= bas) & (vrai <= haut)).mean() * 100)

        resultats[cle] = {
            "nom": nom,
            "global": mesures(vrai, prix_predit),
            "par_ville": par_ville,
            "intervalle": {"q_bas": float(q_bas), "q_haut": float(q_haut), "couverture_test": round(couverture, 1)},
        }
        g = resultats[cle]["global"]
        print(f"{nom:10s} erreur moyenne {g['mae_euros']:6.1f} euros | erreur médiane {g['mediane_erreur_pct']:5.1f}% | R2 {g['r2']:.3f}")

    # importance des variables (pour les deux modèles à base d'arbres)
    resultats["lightgbm"]["importance"] = importance_en_pourcent(
        features, modele_lgb.booster_.feature_importance(importance_type="gain")
    )
    resultats["catboost"]["importance"] = importance_en_pourcent(features, modele_cb.get_feature_importance())

    # ---------- 8. sauvegarde ----------
    modele_cb.save_model(str(DOSSIER_MODELES / "modele_catboost.cbm"))
    modele_lgb.booster_.save_model(str(DOSSIER_MODELES / "modele_lightgbm.txt"))
    joblib.dump({"preparation": preparation, "ridge": meilleur_ridge}, DOSSIER_MODELES / "modele_ridge.joblib")
    medianes.to_csv(DOSSIER_MODELES / "baseline_medianes.csv", index=False, encoding="utf-8")

    # un échantillon d'annonces test avec les prédictions des 4 modèles, pour le graphique prix réel / prix prédit
    echantillon = test.sample(min(800, len(test)), random_state=1)
    position = test.index.get_indexer(echantillon.index)
    points = []
    for i, ligne in zip(position, echantillon.itertuples()):
        point = {"ville": ligne.ville, "quartier": ligne.quartier, "type": ligne.type_logement, "reel": round(float(ligne.prix), 1)}
        for cle in MODELES:
            point[cle] = round(float(np.expm1(pred_test[cle][i])), 1)
        points.append(point)

    sortie = {
        "features": features,
        "categories": CATEGORIES,
        "ordre": list(MODELES),
        "modeles": resultats,
        "mediane_ville": {v: float(m) for v, m in mediane_ville.items()},
        "points": points,
        "nb_annonces": {
            "total": int(n),
            "train": int(train["id"].nunique()),
            "validation": int(valid["id"].nunique()),
            "test": int(test["id"].nunique()),
        },
        "nb_lignes": {"train": int(len(train)), "validation": int(len(valid)), "test": int(len(test))},
        "dates": sorted(df["date_snapshot"].dt.strftime("%Y-%m-%d").unique().tolist()),
        "date_derniere": str(df["date_snapshot"].max().date()),
    }
    (DOSSIER_MODELES / "resultats.json").write_text(json.dumps(sortie, ensure_ascii=False), encoding="utf-8")
    print("\nModèles et résultats sauvegardés dans le dossier modeles")


if __name__ == "__main__":
    main()
