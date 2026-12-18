"use strict";

// =====================================================
// Réglages et petites fonctions
// =====================================================
const BLEU = "#4C6FFF", ROSE = "#FF5C8D", JAUNE = "#FFC93C", VIOLET = "#8B5CF6", ENCRE = "#1E2347", GRIS = "#A7ADCB";
const COULEURS_VILLES = { paris: BLEU, lyon: ROSE, bordeaux: JAUNE, "pays-basque": VIOLET };
const COULEURS_MODELES = { baseline: GRIS, ridge: JAUNE, lightgbm: BLEU, catboost: ROSE };
const DESCRIPTIONS_MODELES = {
  baseline: "prix médian du quartier",
  ridge: "modèle linéaire",
  lightgbm: "arbres de décision",
  catboost: "arbres de décision",
};
const MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
  "septembre", "octobre", "novembre", "décembre"];
const EQUIPEMENTS_COCHES = ["wifi", "cuisine", "tv", "chauffage"];   // cochés au départ

// les métriques du tableau (meilleur : "min" si plus petit = mieux, "max" sinon)
const METRIQUES = [
  { cle: "mae_euros", nom: "Erreur moyenne", court: "MAE", meilleur: "min", format: (x) => euros(x),
    aide: "MAE : écart moyen, en euros, entre le prix prédit et le vrai prix." },
  { cle: "rmse_euros", nom: "RMSE", court: "RMSE", meilleur: "min", format: (x) => euros(x),
    aide: "RMSE : comme la MAE, mais les grosses erreurs comptent beaucoup plus." },
  { cle: "r2", nom: "R2", court: "R2", meilleur: "max", format: (x) => dec(x, 3),
    aide: "R2 : part des différences de prix que le modèle explique. 1 serait parfait." },
  { cle: "mediane_erreur_pct", nom: "Erreur médiane", court: "Erreur médiane", meilleur: "min", format: (x) => pct(x),
    aide: "Écart typique, en pourcentage du prix. La moitié des annonces ont une erreur plus petite." },
  { cle: "pct_dans_20pct", nom: "Prix à moins de 20 %", court: "Moins de 20 %", meilleur: "max", format: (x) => pct(x, 0),
    aide: "Part des annonces dont le prix prédit est à moins de 20 % du vrai prix." },
];

let DONNEES = null;
let RESULTATS = null;
let carteFrance = null, bullesVilles = {};
let carteVille = null, couchePoints = null;
let carteAdresse = null, marqueurAdresse = null;
const etat = {
  ville: null,
  adresse: null,                 // l'adresse trouvée (latitude, longitude, ville, quartier...)
  modeles: new Set(),            // les modèles cochés dans les filtres
  metrique: "mae_euros",         // la métrique du graphique par ville
};
const graphiques = {};

const $ = (sel) => document.querySelector(sel);
const nbFr = (n) => Math.round(n).toLocaleString("fr-FR");
const euros = (n) => nbFr(n) + " €";
const dec = (n, d = 1) => Number(n).toFixed(d).replace(".", ",");
const pct = (n, d = 1) => dec(n, d) + " %";
const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const dateCourte = (iso) => { const [a, m, j] = iso.split("-"); return `${j}/${m}/${a.slice(2)}`; };
const dateLongue = (iso) => { const [a, m, j] = iso.split("-"); return `${Number(j)} ${MOIS[Number(m) - 1]} ${a}`; };

// fait défiler un chiffre de 0 jusqu'à sa valeur (petite animation)
function compter(element, valeur, formater = nbFr, duree = 1000) {
  const debut = performance.now();
  function image(maintenant) {
    const t = Math.min(1, (maintenant - debut) / duree);
    const douce = 1 - Math.pow(1 - t, 3);
    element.textContent = formater(valeur * douce);
    if (t < 1) requestAnimationFrame(image);
  }
  requestAnimationFrame(image);
}

// dégradé de couleur bleu, rose, jaune selon le prix (par rapport à la médiane de la ville)
const C_BLEU = [76, 111, 255], C_ROSE = [255, 92, 141], C_JAUNE = [255, 201, 60];
function melange(a, b, t) { return a.map((v, i) => Math.round(v + (b[i] - v) * t)); }
function couleurPrix(prix, mediane) {
  const t = Math.max(0, Math.min(1, prix / (2.5 * mediane)));
  const rgb = t < 0.5 ? melange(C_BLEU, C_ROSE, t * 2) : melange(C_ROSE, C_JAUNE, (t - 0.5) * 2);
  return `rgb(${rgb.join(",")})`;
}

function ajouterFond(carte) {
  L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
    attribution: "&copy; OpenStreetMap, &copy; CARTO", maxZoom: 19,
  }).addTo(carte);
}

function nouveauGraphique(id, config) {
  if (graphiques[id]) graphiques[id].destroy();
  graphiques[id] = new Chart($("#" + id), config);
}

// options d'axes qu'on réutilise partout
const axeX = { grid: { display: false } };
const axeY = (suffixe) => ({ grid: { color: "#F0F1FB" }, ticks: { callback: (x) => x + suffixe } });

// =====================================================
// Animations de la page
// =====================================================

// les blocs apparaissent quand on arrive dessus
function prepareApparitions() {
  const cibles = document.querySelectorAll(".reveal, #decoupage");
  if (!("IntersectionObserver" in window)) {
    cibles.forEach((c) => c.classList.add("visible"));
    return;
  }
  const observateur = new IntersectionObserver((entrees) => {
    entrees.forEach((e) => {
      if (e.isIntersecting) {
        e.target.classList.add("visible");
        observateur.unobserve(e.target);
      }
    });
  }, { threshold: 0.08 });
  cibles.forEach((c) => observateur.observe(c));
}

// le menu surligne la section qu'on est en train de lire
function prepareMenu() {
  const liens = document.querySelectorAll(".lien-menu");
  function majMenu() {
    let actuelle = "visualisation";
    document.querySelectorAll(".section").forEach((s) => {
      if (s.getBoundingClientRect().top < window.innerHeight * 0.4) actuelle = s.id;
    });
    liens.forEach((l) => l.classList.toggle("actif", l.dataset.section === actuelle));
  }
  window.addEventListener("scroll", majMenu, { passive: true });
  majMenu();
}

// les gros chiffres tout en haut
function remplirEntete() {
  const meilleurs = Object.keys(RESULTATS.modeles).filter((c) => c !== "baseline");
  const erreurMin = Math.min(...meilleurs.map((c) => RESULTATS.modeles[c].global.mae_euros));
  compter($("#haut-annonces"), DONNEES.total.nb_annonces);
  compter($("#haut-villes"), Object.keys(DONNEES.villes).length);
  compter($("#haut-modeles"), meilleurs.length);
  compter($("#haut-erreur"), erreurMin, euros);
}

// =====================================================
// Section 1 : visualisation
// =====================================================
function prepareVisualisation() {
  const villes = DONNEES.villes;
  const cles = Object.keys(villes);
  const maxAnnonces = Math.max(...cles.map((c) => villes[c].nb_annonces));
  const maxPrix = Math.max(...cles.map((c) => villes[c].prix_median));

  // --- carte de France avec une bulle par ville ---
  carteFrance = L.map("carte-france", { zoomSnap: 0.1, scrollWheelZoom: false }).setView([46.2, 1.2], 5.9);
  ajouterFond(carteFrance);

  cles.forEach((cle) => {
    const v = villes[cle];
    const taille = Math.round(34 + 48 * Math.sqrt(v.nb_annonces / maxAnnonces));
    const icone = L.divIcon({
      className: "icone-ville",
      html: `<div class="bulle" style="--c:${COULEURS_VILLES[cle]}">${(v.nb_annonces / 1000).toFixed(1).replace(".", ",")}k</div><div class="nom-bulle${cle === "bordeaux" ? " gauche" : ""}">${esc(v.nom)}</div>`,   // Bordeaux a son nom à gauche pour ne pas être caché par le Pays Basque
      
      iconSize: [taille, taille],
      iconAnchor: [taille / 2, taille / 2],
    });
    const marqueur = L.marker(v.position_france, { icon: icone })
      .bindTooltip(`<b>${esc(v.nom)}</b><br>${nbFr(v.nb_annonces)} annonces<br>Prix médian : ${euros(v.prix_median)}`, { direction: "top", offset: [0, -taille / 2] })
      .addTo(carteFrance);
    marqueur.on("click", () => choisirVille(cle, true));
    bullesVilles[cle] = marqueur;
  });

  // --- liste des villes avec une barre de prix ---
  const liste = $("#liste-villes");
  cles.slice().sort((a, b) => villes[b].prix_median - villes[a].prix_median).forEach((cle) => {
    const v = villes[cle];
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "ville-ligne";
    bouton.dataset.ville = cle;
    bouton.style.setProperty("--c", COULEURS_VILLES[cle]);
    bouton.innerHTML = `
      <div class="ville-haut"><i></i><b>${esc(v.nom)}</b><strong>${euros(v.prix_median)}</strong></div>
      <small>${nbFr(v.nb_annonces)} annonces au ${dateLongue(v.date)}</small>
      <div class="ville-barre"><div data-largeur="${(v.prix_median / maxPrix * 100).toFixed(0)}"></div></div>`;
    bouton.addEventListener("click", () => choisirVille(cle, true));
    liste.appendChild(bouton);
  });
  // les barres se remplissent un peu après l'affichage
  setTimeout(() => {
    document.querySelectorAll(".ville-barre div").forEach((b) => { b.style.width = b.dataset.largeur + "%"; });
  }, 400);

  // --- choix de la ville pour le détail ---
  const pills = $("#pills-ville");
  cles.forEach((cle) => {
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "pill";
    bouton.dataset.ville = cle;
    bouton.textContent = villes[cle].nom;
    bouton.addEventListener("click", () => choisirVille(cle, false));
    pills.appendChild(bouton);
  });

  // --- carte de la ville ---
  carteVille = L.map("carte-ville", { preferCanvas: true }).setView(villes[cles[0]].centre, 12);
  ajouterFond(carteVille);
  couchePoints = L.layerGroup().addTo(carteVille);

  dessinerEvolution();
  choisirVille(cles.includes("paris") ? "paris" : cles[0], false);
}

// affiche le détail d'une ville (depuis la carte de France, la liste ou les boutons)
function choisirVille(cle, defiler) {
  const premiere = etat.ville === null;
  etat.ville = cle;
  const v = DONNEES.villes[cle];

  document.querySelectorAll("#pills-ville .pill").forEach((p) => p.classList.toggle("actif", p.dataset.ville === cle));
  document.querySelectorAll(".ville-ligne").forEach((l) => l.classList.toggle("choisie", l.dataset.ville === cle));
  Object.entries(bullesVilles).forEach(([c, m]) => {
    const element = m.getElement() && m.getElement().querySelector(".bulle");
    if (element) element.classList.toggle("choisie", c === cle);
  });

  // chiffres clés
  compter($("#kpi-nb"), v.nb_annonces, nbFr, 800);
  compter($("#kpi-prix"), v.prix_median, euros, 800);
  compter($("#kpi-super"), v.part_superhost, (x) => pct(x, 0), 800);
  $("#kpi-quartier").textContent = v.quartiers.length ? v.quartiers[0].nom : "-";

  // la carte zoome sur la ville
  couchePoints.clearLayers();
  if (premiere) carteVille.setView(v.centre, 12);
  else carteVille.flyTo(v.centre, 12, { duration: 1.4 });
  v.points.forEach((p) => {
    L.circleMarker([p[0], p[1]], {
      radius: 5, weight: 1, color: "#fff", fillColor: couleurPrix(p[2], v.prix_median), fillOpacity: 0.9,
    })
      .bindTooltip(`<b>${euros(p[2])}</b> par nuit<br>${esc(p[3])}<br>${esc(p[4])}, ${p[5]} voyageurs`)
      .addTo(couchePoints);
  });

  dessinerGraphiquesVille(v);
  mettreAJourEvolution();

  if (defiler) $("#detail-ville").scrollIntoView({ behavior: "smooth" });
}

function dessinerGraphiquesVille(v) {
  // quartiers les plus chers
  nouveauGraphique("graph-quartiers", {
    type: "bar",
    data: {
      labels: v.quartiers.map((q) => q.nom),
      datasets: [{ data: v.quartiers.map((q) => q.prix_median), backgroundColor: ROSE, borderRadius: 8 }],
    },
    options: {
      indexAxis: "y", responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (c) => `${euros(c.raw)} (médiane), ${v.quartiers[c.dataIndex].nb} annonces` } },
      },
      scales: { x: axeY(" €"), y: axeX },
    },
  });

  // répartition des prix
  nouveauGraphique("graph-repartition", {
    type: "bar",
    data: {
      labels: v.repartition.etiquettes,
      datasets: [{ data: v.repartition.pourcentages, backgroundColor: BLEU, borderRadius: 8 }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { title: (c) => c[0].label + " € par nuit", label: (c) => `${dec(c.raw)} % des annonces` } },
      },
      scales: { y: axeY(" %"), x: axeX },
    },
  });

  // prix selon la distance au centre
  nouveauGraphique("graph-distance", {
    type: "bar",
    data: {
      labels: v.distance.map((d) => d.bande),
      datasets: [{ data: v.distance.map((d) => d.prix_median), backgroundColor: VIOLET, borderRadius: 8 }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (c) => `${euros(c.raw)} (médiane), ${v.distance[c.dataIndex].nb} annonces` } },
      },
      scales: { y: axeY(" €"), x: axeX },
    },
  });

  // types de logement (anneau)
  nouveauGraphique("graph-types", {
    type: "doughnut",
    data: {
      labels: v.types.map((t) => t.nom),
      datasets: [{ data: v.types.map((t) => t.nb), backgroundColor: [BLEU, ROSE, JAUNE, VIOLET, GRIS], borderWidth: 3, borderColor: "#fff" }],
    },
    options: {
      responsive: true, maintainAspectRatio: false, cutout: "58%",
      plugins: {
        legend: { position: "bottom" },
        tooltip: { callbacks: { label: (c) => `${nbFr(c.raw)} annonces, médiane ${euros(v.types[c.dataIndex].prix_median)}` } },
      },
    },
  });

  // prix selon le nombre de voyageurs
  nouveauGraphique("graph-capacite", {
    type: "line",
    data: {
      labels: v.capacite.map((c) => c.voyageurs),
      datasets: [{
        data: v.capacite.map((c) => c.prix_median),
        borderColor: JAUNE, backgroundColor: "rgba(255, 201, 60, .25)", fill: true,
        tension: 0.35, borderWidth: 4, pointRadius: 6, pointBackgroundColor: "#fff", pointBorderWidth: 3,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { title: (c) => c[0].label + " voyageurs", label: (c) => `Prix médian : ${euros(c.raw)}` } },
      },
      scales: { y: axeY(" €"), x: axeX },
    },
  });

  // ce que rapporte un équipement (les 10 plus gros écarts)
  const eq = v.equipements.slice(0, 10);
  nouveauGraphique("graph-equipements", {
    type: "bar",
    data: {
      labels: eq.map((e) => e.libelle),
      datasets: [{ data: eq.map((e) => e.ecart_pct), backgroundColor: eq.map((e) => (e.ecart_pct >= 0 ? ROSE : BLEU)), borderRadius: 8 }],
    },
    options: {
      indexAxis: "y", responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (c) => [`${c.raw > 0 ? "+" : ""}${dec(c.raw)} % de prix en plus`,
              `Avec : ${euros(eq[c.dataIndex].avec)} / sans : ${euros(eq[c.dataIndex].sans)}`],
          },
        },
      },
      scales: { x: axeY(" %"), y: axeX },
    },
  });
}

// la courbe d'évolution : une ligne par ville, la ville choisie est plus épaisse
function dessinerEvolution() {
  const villes = DONNEES.villes;
  const dates = [...new Set(Object.values(villes).flatMap((v) => v.evolution.map((e) => e.date)))].sort();
  if (dates.length < 2) {
    $("#evolution-note").textContent = "Il n'y a qu'une seule date de données pour le moment, la courbe apparaîtra avec plusieurs dates.";
  }
  const datasets = Object.entries(villes).map(([cle, v]) => {
    const parDate = Object.fromEntries(v.evolution.map((e) => [e.date, e]));
    return {
      cle,
      label: v.nom,
      data: dates.map((d) => (parDate[d] ? parDate[d].prix_median : null)),
      borderColor: COULEURS_VILLES[cle], backgroundColor: COULEURS_VILLES[cle],
      tension: 0.35, borderWidth: 3, pointRadius: 5, pointHoverRadius: 8, spanGaps: true,
    };
  });
  nouveauGraphique("graph-evolution", {
    type: "line",
    data: { labels: dates.map(dateCourte), datasets },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: { tooltip: { callbacks: { label: (c) => `${c.dataset.label} : ${euros(c.raw)}` } } },
      scales: { y: axeY(" €"), x: axeX },
    },
  });
}

function mettreAJourEvolution() {
  const graphique = graphiques["graph-evolution"];
  if (!graphique) return;
  graphique.data.datasets.forEach((d) => {
    const choisie = d.cle === etat.ville;
    d.borderWidth = choisie ? 6 : 2;
    d.pointRadius = choisie ? 7 : 3;
    d.borderColor = COULEURS_VILLES[d.cle] + (choisie ? "" : "88");
  });
  graphique.update();
}

// =====================================================
// Section 2 : performance des modèles
// =====================================================
function preparePerformance() {
  const ordre = RESULTATS.ordre;
  ordre.forEach((c) => etat.modeles.add(c));

  // les filtres : un gros bouton par modèle
  const zone = $("#filtres-modeles");
  ordre.forEach((cle) => {
    const m = RESULTATS.modeles[cle];
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "filtre actif";
    bouton.dataset.modele = cle;
    bouton.style.setProperty("--c", COULEURS_MODELES[cle]);
    bouton.innerHTML = `<span class="rond"></span><span><b>${esc(m.nom)}</b><small>${esc(DESCRIPTIONS_MODELES[cle])}</small></span>`;
    bouton.addEventListener("click", () => basculerModele(cle));
    zone.appendChild(bouton);
  });
  const tout = document.createElement("button");
  tout.type = "button";
  tout.className = "filtre tout";
  tout.innerHTML = `<span class="rond"></span><span><b>Tous</b><small>tout sélectionner</small></span>`;
  tout.addEventListener("click", () => { ordre.forEach((c) => etat.modeles.add(c)); majFiltres(); dessinerPerformance(); });
  zone.appendChild(tout);

  // le choix de la métrique du graphique par ville
  const zoneMetrique = $("#pills-metrique");
  METRIQUES.forEach((m) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip" + (m.cle === etat.metrique ? " actif" : "");
    chip.dataset.metrique = m.cle;
    chip.textContent = m.court;
    chip.title = m.aide;
    chip.addEventListener("click", () => {
      etat.metrique = m.cle;
      zoneMetrique.querySelectorAll(".chip").forEach((c) => c.classList.toggle("actif", c === chip));
      dessinerGraphVilles();
    });
    zoneMetrique.appendChild(chip);
  });

  // les infos sur le découpage
  const n = RESULTATS.nb_annonces, l = RESULTATS.nb_lignes;
  $("#m-details").textContent =
    `${nbFr(n.total)} annonces au total. Entraînement : ${nbFr(l.train)} lignes (annonces vues à plusieurs dates). ` +
    `Validation : ${nbFr(l.validation)} annonces. Test : ${nbFr(l.test)} annonces. ` +
    `Dernières données : ${dateLongue(RESULTATS.date_derniere)}.`;

  dessinerPerformance();
}

function basculerModele(cle) {
  if (etat.modeles.has(cle)) {
    if (etat.modeles.size === 1) return;   // il en faut toujours au moins un
    etat.modeles.delete(cle);
  } else {
    etat.modeles.add(cle);
  }
  majFiltres();
  dessinerPerformance();
}

function majFiltres() {
  document.querySelectorAll(".filtre[data-modele]").forEach((b) => b.classList.toggle("actif", etat.modeles.has(b.dataset.modele)));
  const tout = document.querySelector(".filtre.tout");
  tout.classList.toggle("actif", etat.modeles.size === RESULTATS.ordre.length);
}

function modelesActifs() {
  return RESULTATS.ordre.filter((c) => etat.modeles.has(c));
}

function dessinerPerformance() {
  majFiltres();
  dessinerTableau();
  dessinerGraphVilles();
  dessinerPoints();
  dessinerImportance();
}

function dessinerTableau() {
  const actifs = modelesActifs();

  // le meilleur de chaque colonne parmi les modèles affichés
  const meilleurs = {};
  METRIQUES.forEach((m) => {
    const valeurs = actifs.map((c) => RESULTATS.modeles[c].global[m.cle]);
    meilleurs[m.cle] = m.meilleur === "min" ? Math.min(...valeurs) : Math.max(...valeurs);
  });

  let html = "<thead><tr><th>Modèle</th>" +
    METRIQUES.map((m) => `<th>${esc(m.nom)}<span class="info" data-aide="${esc(m.aide)}">?</span></th>`).join("") +
    "</tr></thead><tbody>";
  actifs.forEach((cle, i) => {
    const g = RESULTATS.modeles[cle].global;
    html += `<tr class="ligne" style="animation-delay:${i * 0.07}s"><td><span class="point" style="background:${COULEURS_MODELES[cle]}"></span>${esc(RESULTATS.modeles[cle].nom)}</td>` +
      METRIQUES.map((m) => {
        const meilleur = actifs.length > 1 && g[m.cle] === meilleurs[m.cle];
        return `<td class="${meilleur ? "meilleur" : ""}">${m.format(g[m.cle])}</td>`;
      }).join("") + "</tr>";
  });
  $("#tableau-metriques").innerHTML = html + "</tbody>";
}

// la métrique choisie, pour chaque ville et chaque modèle affiché
function dessinerGraphVilles() {
  const metrique = METRIQUES.find((m) => m.cle === etat.metrique);
  const villes = Object.keys(RESULTATS.modeles.baseline.par_ville);
  const noms = villes.map((v) => RESULTATS.modeles.baseline.par_ville[v].nom);

  nouveauGraphique("graph-villes", {
    type: "bar",
    data: {
      labels: noms,
      datasets: modelesActifs().map((cle) => ({
        label: RESULTATS.modeles[cle].nom,
        data: villes.map((v) => RESULTATS.modeles[cle].par_ville[v][metrique.cle]),
        backgroundColor: COULEURS_MODELES[cle],
        borderRadius: 8,
      })),
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        tooltip: { callbacks: { label: (c) => `${c.dataset.label} : ${metrique.format(c.raw)}` } },
      },
      scales: {
        y: { grid: { color: "#F0F1FB" }, title: { display: true, text: metrique.nom }, ticks: { callback: (x) => metrique.format(x) } },
        x: axeX,
      },
    },
  });
}

// prix réel contre prix prédit
function dessinerPoints() {
  const MAX = 500;
  const echantillon = RESULTATS.points.slice(0, 350);   // pas besoin de tout afficher
  const nuages = modelesActifs().map((cle) => ({
    label: RESULTATS.modeles[cle].nom,
    data: echantillon.map((p) => ({ x: p.reel, y: p[cle], quartier: p.quartier, type: p.type })),
    backgroundColor: COULEURS_MODELES[cle] + "99",
    pointRadius: 4, pointHoverRadius: 7,
  }));
  nuages.push({
    type: "line", label: "Prédiction parfaite",
    data: [{ x: 0, y: 0 }, { x: MAX, y: MAX }],
    borderColor: ENCRE, borderDash: [6, 6], borderWidth: 2, pointRadius: 0,
  });

  nouveauGraphique("graph-points", {
    type: "scatter",
    data: { datasets: nuages },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        tooltip: {
          filter: (c) => c.dataset.type !== "line",
          callbacks: {
            label: (c) => [`${c.dataset.label} : ${c.raw.quartier} (${c.raw.type})`, `Réel : ${euros(c.raw.x)}, prédit : ${euros(c.raw.y)}`],
          },
        },
      },
      scales: {
        x: { min: 0, max: MAX, title: { display: true, text: "Prix réel (€)" }, grid: { color: "#F0F1FB" } },
        y: { min: 0, max: MAX, title: { display: true, text: "Prix prédit (€)" }, grid: { color: "#F0F1FB" } },
      },
    },
  });
}

// importance des variables (seulement pour les modèles à base d'arbres)
function dessinerImportance() {
  const avecImportance = modelesActifs().filter((c) => RESULTATS.modeles[c].importance);
  const note = $("#note-importance");

  if (avecImportance.length === 0) {
    note.textContent = "Ce classement existe seulement pour LightGBM et CatBoost. Ajoute l'un des deux dans les filtres.";
    if (graphiques["graph-importance"]) { graphiques["graph-importance"].destroy(); delete graphiques["graph-importance"]; }
    return;
  }
  note.textContent = "Part de chaque variable dans les décisions du modèle (le total fait 100 %).";

  // on garde les 12 variables les plus importantes, tous modèles affichés confondus
  const totaux = {};
  avecImportance.forEach((cle) => {
    RESULTATS.modeles[cle].importance.forEach((i) => {
      totaux[i.libelle] = Math.max(totaux[i.libelle] || 0, i.importance);
    });
  });
  const labels = Object.keys(totaux).sort((a, b) => totaux[b] - totaux[a]).slice(0, 12);

  nouveauGraphique("graph-importance", {
    type: "bar",
    data: {
      labels,
      datasets: avecImportance.map((cle) => {
        const parLibelle = Object.fromEntries(RESULTATS.modeles[cle].importance.map((i) => [i.libelle, i.importance]));
        return {
          label: RESULTATS.modeles[cle].nom,
          data: labels.map((l) => parLibelle[l] || 0),
          backgroundColor: COULEURS_MODELES[cle], borderRadius: 6,
        };
      }),
    },
    options: {
      indexAxis: "y", responsive: true, maintainAspectRatio: false,
      plugins: { tooltip: { callbacks: { label: (c) => `${c.dataset.label} : ${dec(c.raw)} %` } } },
      scales: { x: axeY(" %"), y: axeX },
    },
  });
}

// =====================================================
// Section 3 : prédiction
// =====================================================
function preparePrediction() {
  // les listes du formulaire
  const remplir = (select, valeurs, parDefaut) => {
    valeurs.forEach((v) => select.add(new Option(v, v)));
    if (valeurs.includes(parDefaut)) select.value = parDefaut;
  };
  remplir($("#type-logement"), DONNEES.types_logement, "Logement entier");
  remplir($("#type-propriete"), DONNEES.types_propriete, "Appartement");
  MOIS.forEach((nom, i) => $("#mois").add(new Option(nom, i + 1)));
  $("#mois").value = DONNEES.defauts.mois;
  $("#nuits-min").value = DONNEES.defauts.nuits_min;
  $("#nb-annonces-hote").value = DONNEES.defauts.nb_annonces_hote;
  $("#anciennete").value = DONNEES.defauts.anciennete_hote_ans;

  // les équipements sont des boutons qu'on active ou non
  const zone = $("#chips-equipements");
  DONNEES.equipements.forEach((eq) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip" + (EQUIPEMENTS_COCHES.includes(eq.cle) ? " actif" : "");
    chip.dataset.cle = eq.cle;
    chip.textContent = eq.libelle;
    chip.addEventListener("click", () => chip.classList.toggle("actif"));
    zone.appendChild(chip);
  });

  // petite carte qui montre où se trouve l'adresse
  carteAdresse = L.map("carte-adresse", { zoomSnap: 0.1, scrollWheelZoom: false }).setView([46.6, 2.4], 5.2);
  ajouterFond(carteAdresse);

  $("#form-adresse").addEventListener("submit", (e) => { e.preventDefault(); chercherAdresse(); });
  $("#btn-predire").addEventListener("click", predire);
}

function montrerStatut(type, texte) {
  const zone = $("#statut-adresse");
  zone.className = "statut " + type;
  zone.innerHTML = texte;
}

function verrouillerFormulaire(verrouille) {
  $("#formulaire").classList.toggle("verrouille", verrouille);
  $("#btn-predire").disabled = verrouille;
}

async function chercherAdresse() {
  const texte = $("#adresse").value.trim();
  const bouton = $("#btn-adresse");

  if (texte.length < 3) {
    etat.adresse = null;
    verrouillerFormulaire(true);
    montrerStatut("introuvable", "Adresse introuvable");
    return;
  }

  bouton.disabled = true;
  bouton.textContent = "Recherche...";
  montrerStatut("attente", "Recherche de l'adresse en cours...");

  try {
    const rep = await fetch("/api/adresse?q=" + encodeURIComponent(texte));
    const d = await rep.json();

    if (d.statut === "ok") {
      etat.adresse = d;
      montrerStatut("ok", `Adresse trouvée : <b>${esc(d.label)}</b><br>${esc(d.ville_nom)}, ${esc(d.quartier)}`);
      verrouillerFormulaire(false);
      $("#nb-equipements").value = DONNEES.villes[d.ville].nb_equipements_median;
      placerAdresse(d);
    } else {
      etat.adresse = null;
      verrouillerFormulaire(true);
      if (marqueurAdresse) { carteAdresse.removeLayer(marqueurAdresse); marqueurAdresse = null; }
      if (d.statut === "hors_zone") {
        montrerStatut("attention", `<b>${esc(d.label)}</b> est trouvée, mais elle est en dehors des zones étudiées (Paris, Lyon, Bordeaux et Pays Basque).`);
      } else if (d.statut === "erreur") {
        montrerStatut("attention", "Le service de recherche d'adresse ne répond pas pour le moment. Vérifie ta connexion internet et réessaie.");
      } else {
        montrerStatut("introuvable", "Adresse introuvable");
      }
    }
  } catch (e) {
    etat.adresse = null;
    verrouillerFormulaire(true);
    montrerStatut("attention", "Impossible de joindre le serveur de l'application.");
  } finally {
    bouton.disabled = false;
    bouton.textContent = "Rechercher";
  }
}

function placerAdresse(d) {
  if (marqueurAdresse) carteAdresse.removeLayer(marqueurAdresse);
  marqueurAdresse = L.circleMarker([d.latitude, d.longitude], {
    radius: 12, color: "#fff", weight: 4, fillColor: ROSE, fillOpacity: 1,
  }).addTo(carteAdresse).bindTooltip(esc(d.label), { permanent: false });
  carteAdresse.flyTo([d.latitude, d.longitude], 15, { duration: 1.5 });
}

function lireFormulaire() {
  return {
    latitude: etat.adresse.latitude,
    longitude: etat.adresse.longitude,
    type_logement: $("#type-logement").value,
    type_propriete: $("#type-propriete").value,
    capacite: $("#capacite").value,
    chambres: $("#chambres").value,
    lits: $("#lits").value,
    salles_de_bain: $("#salles-de-bain").value,
    salle_de_bain_partagee: $("#partagee").checked,
    nb_equipements: $("#nb-equipements").value,
    equipements: [...document.querySelectorAll("#chips-equipements .chip.actif")].map((c) => c.dataset.cle),
    mois: $("#mois").value,
    nuits_min: $("#nuits-min").value,
    nb_annonces_hote: $("#nb-annonces-hote").value,
    anciennete_hote_ans: $("#anciennete").value,
    nb_avis: $("#nb-avis").value,
    note_globale: $("#note").value,
    superhost: $("#superhost").checked,
  };
}

async function predire() {
  if (!etat.adresse) return;
  const bouton = $("#btn-predire");
  const erreur = $("#erreur-prediction");
  erreur.classList.add("cache");
  bouton.disabled = true;
  bouton.textContent = "Calcul en cours...";
  try {
    const rep = await fetch("/api/predire", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(lireFormulaire()),
    });
    const data = await rep.json();
    if (!rep.ok) throw new Error(data.erreur || "Le calcul a échoué");
    afficherResultat(data);
  } catch (e) {
    erreur.textContent = e.message;
    erreur.classList.remove("cache");
  } finally {
    bouton.disabled = false;
    bouton.textContent = "Prédire le prix";
  }
}

function afficherResultat(r) {
  $("#resultat-vide").classList.add("cache");
  $("#resultat-contenu").classList.remove("cache");

  $("#quartier-info").innerHTML =
    `${esc(r.ville_nom)}, <b>${esc(r.quartier)}</b>. Prix médian des annonces de ce quartier : <b>${euros(r.prix_median_quartier)}</b>.`;

  // une carte par modèle, avec le prix qui défile et la fourchette
  const cles = ["ridge", "lightgbm", "catboost"];
  $("#cartes-prix").innerHTML = cles.map((cle) => {
    const p = r.predictions[cle];
    const pos = p.haut > p.bas ? Math.max(0, Math.min(1, (p.prix - p.bas) / (p.haut - p.bas))) : 0.5;
    return `<div class="prix-carte" style="--c:${COULEURS_MODELES[cle]}">
      <span class="prix-nom">${esc(p.nom)}</span>
      <span class="prix-valeur" data-prix="${p.prix}">0 €</span>
      <div class="jauge"><div class="jauge-marqueur" data-pos="${pos}"></div></div>
      <small>Fourchette : ${euros(p.bas)} à ${euros(p.haut)}</small>
      <small>Erreur moyenne du modèle : ${euros(p.mae)}</small>
    </div>`;
  }).join("");

  document.querySelectorAll(".prix-valeur").forEach((el) => compter(el, Number(el.dataset.prix), euros, 1100));
  setTimeout(() => {
    document.querySelectorAll(".jauge-marqueur").forEach((m) => { m.style.left = (Number(m.dataset.pos) * 100) + "%"; });
  }, 200);

  // est-ce que les 3 modèles sont d'accord ?
  const prix = cles.map((c) => r.predictions[c].prix);
  const ecart = Math.max(...prix) - Math.min(...prix);
  const moyenne = prix.reduce((a, b) => a + b, 0) / prix.length;
  $("#accord").innerHTML = ecart / moyenne < 0.1
    ? `Les 3 modèles sont d'accord : il y a seulement <b>${euros(ecart)}</b> d'écart entre le plus bas et le plus haut.`
    : `Les modèles ne sont pas tout à fait d'accord : <b>${euros(ecart)}</b> d'écart entre le plus bas et le plus haut. Ce logement a des caractéristiques moins courantes.`;

  // ce qui fait monter ou baisser le prix (explication CatBoost)
  const maxEffet = Math.max(...r.effets.map((e) => Math.abs(e.effet_pct)), 1);
  $("#effets").innerHTML = r.effets.map((e) => {
    const sens = e.effet_pct >= 0 ? "monte" : "baisse";
    const signe = e.effet_pct >= 0 ? "+" : "";
    const largeur = Math.max(4, Math.abs(e.effet_pct) / maxEffet * 100);
    return `<div class="effet">
      <div>${esc(e.nom)}<small>${esc(e.valeur)}</small></div>
      <div class="effet-barre"><div class="${sens}" style="width:${largeur}%"></div></div>
      <div class="effet-pct ${sens}">${signe}${dec(e.effet_pct)} %</div>
    </div>`;
  }).join("");

  // les annonces proches
  $("#comparables").innerHTML = r.comparables.length
    ? r.comparables.map((c) => `<div class="comparable">
        <div><b>${euros(c.prix)}</b> <span class="petit">par nuit</span><br>
        <span class="petit">${esc(c.quartier)}, ${c.capacite} voyageurs, à ${dec(c.distance_km)} km</span></div>
        <a href="${esc(c.lien)}" target="_blank" rel="noopener">Voir l'annonce</a>
      </div>`).join("")
    : `<p class="aide">Pas d'annonce comparable trouvée.</p>`;

  // on remonte sur le résultat pour qu'on le voie tout de suite
  $("#resultat-contenu").scrollIntoView({ behavior: "smooth", block: "start" });
}

// =====================================================
// Démarrage
// =====================================================
async function demarrer() {
  Chart.defaults.font.family = "Poppins, sans-serif";
  Chart.defaults.color = "#6B7194";

  const [donnees, resultats] = await Promise.all([
    fetch("/api/donnees").then((r) => r.json()),
    fetch("/api/resultats").then((r) => r.json()),
  ]);
  DONNEES = donnees;
  RESULTATS = resultats;

  remplirEntete();
  prepareVisualisation();
  preparePerformance();
  preparePrediction();
  prepareApparitions();
  prepareMenu();
}

demarrer().catch((e) => {
  document.querySelector("main").innerHTML =
    `<div class="carte-blanche"><h3>Oups</h3><p>L'application n'a pas pu charger les données (${esc(e.message)}). ` +
    `As-tu bien lancé les scripts 01 à 04 avant le 05 ?</p></div>`;
});
