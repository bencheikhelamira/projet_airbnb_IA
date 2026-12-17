"use strict";

// ---------- réglages ----------
const BLEU = "#4C6FFF", ROSE = "#FF5C8D", JAUNE = "#FFC93C", VIOLET = "#8B5CF6", ENCRE = "#1E2347";
const COULEURS_VILLES = { paris: BLEU, lyon: ROSE, bordeaux: JAUNE, "pays-basque": VIOLET };
const MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
  "septembre", "octobre", "novembre", "décembre"];
const EQUIPEMENTS_COCHES = ["wifi", "cuisine", "tv", "chauffage"];   // cochés au départ

let DONNEES = null;
let RESULTATS = null;
let carteEstimer = null, marqueur = null;
let carteMarche = null, couchePoints = null;
let etat = { ville: null, lat: null, lon: null, dejaEstime: false };
const graphiques = {};

// ---------- petites fonctions ----------
const $ = (sel) => document.querySelector(sel);
const euros = (n) => Math.round(n).toLocaleString("fr-FR") + " €";
const nbFr = (n) => Math.round(n).toLocaleString("fr-FR");
const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const dateCourte = (iso) => { const [a, m, j] = iso.split("-"); return `${j}/${m}/${a.slice(2)}`; };
const dateLongue = (iso) => { const [a, m, j] = iso.split("-"); return `${Number(j)} ${MOIS[Number(m) - 1]} ${a}`; };

// dégradé de couleur bleu -> rose -> jaune selon le prix (par rapport à la médiane de la ville)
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

function creerPills(conteneur, villeActive, surChoix) {
  conteneur.innerHTML = "";
  Object.entries(DONNEES.villes).forEach(([cle, v]) => {
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "pill" + (cle === villeActive ? " actif" : "");
    bouton.textContent = v.nom;
    bouton.addEventListener("click", () => {
      conteneur.querySelectorAll(".pill").forEach((p) => p.classList.toggle("actif", p === bouton));
      surChoix(cle);
    });
    conteneur.appendChild(bouton);
  });
}

function remplirSelect(select, valeurs, parDefaut) {
  select.innerHTML = "";
  valeurs.forEach((v) => select.add(new Option(v, v)));
  if (valeurs.includes(parDefaut)) select.value = parDefaut;
}

function nouveauGraphique(id, config) {
  if (graphiques[id]) graphiques[id].destroy();
  graphiques[id] = new Chart($("#" + id), config);
}

// ---------- onglets ----------
function prepareOnglets() {
  document.querySelectorAll(".onglet").forEach((bouton) => {
    bouton.addEventListener("click", () => {
      document.querySelectorAll(".onglet").forEach((b) => b.classList.toggle("actif", b === bouton));
      document.querySelectorAll(".page").forEach((p) => p.classList.toggle("actif", p.id === "page-" + bouton.dataset.page));
      // les cartes et les graphiques doivent recalculer leur taille quand on les affiche
      setTimeout(() => {
        carteEstimer.invalidateSize();
        carteMarche.invalidateSize();
        Object.values(graphiques).forEach((g) => g.resize());
      }, 60);
    });
  });
}

// =====================================================
// Page 1 : estimer
// =====================================================
function prepareEstimer() {
  const villes = DONNEES.villes;
  etat.ville = Object.keys(villes)[0];
  const centre = villes[etat.ville].centre;
  etat.lat = centre[0];
  etat.lon = centre[1];

  creerPills($("#pills-ville-estimer"), etat.ville, changerVilleEstimer);
  remplirSelect($("#type-logement"), DONNEES.types_logement, "Logement entier");
  remplirSelect($("#type-propriete"), DONNEES.types_propriete, "Appartement");
  MOIS.forEach((nom, i) => $("#mois").add(new Option(nom, i + 1)));
  $("#mois").value = DONNEES.defauts.mois;
  $("#nb-equipements").value = villes[etat.ville].nb_equipements_median;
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

  // la carte : un clic place le logement
  carteEstimer = L.map("carte-estimer").setView(centre, 12);
  ajouterFond(carteEstimer);
  marqueur = L.circleMarker(centre, { radius: 11, color: "#fff", weight: 3, fillColor: ROSE, fillOpacity: 1 }).addTo(carteEstimer);
  carteEstimer.on("click", (e) => {
    placer(e.latlng.lat, e.latlng.lng);
    estimer();
  });

  $("#btn-estimer").addEventListener("click", estimer);
}

function placer(lat, lon) {
  etat.lat = lat;
  etat.lon = lon;
  marqueur.setLatLng([lat, lon]);
}

function changerVilleEstimer(cle) {
  etat.ville = cle;
  const v = DONNEES.villes[cle];
  placer(v.centre[0], v.centre[1]);
  carteEstimer.setView(v.centre, 12);
  $("#nb-equipements").value = v.nb_equipements_median;
  if (etat.dejaEstime) estimer();
}

function lireFormulaire() {
  return {
    ville: etat.ville,
    latitude: etat.lat,
    longitude: etat.lon,
    type_logement: $("#type-logement").value,
    type_propriete: $("#type-propriete").value,
    capacite: $("#capacite").value,
    chambres: $("#chambres").value,
    lits: $("#lits").value,
    salles_de_bain: $("#salles-de-bain").value,
    salle_de_bain_partagee: $("#partagee").checked,
    nb_equipements: $("#nb-equipements").value,
    equipements: [...document.querySelectorAll(".chip.actif")].map((c) => c.dataset.cle),
    mois: $("#mois").value,
    nuits_min: $("#nuits-min").value,
    nb_annonces_hote: $("#nb-annonces-hote").value,
    anciennete_hote_ans: $("#anciennete").value,
    nb_avis: $("#nb-avis").value,
    note_globale: $("#note").value,
    superhost: $("#superhost").checked,
    reservation_instantanee: $("#instantanee").checked,
  };
}

async function estimer() {
  const bouton = $("#btn-estimer");
  const erreur = $("#erreur-estimation");
  erreur.classList.add("cache");
  bouton.disabled = true;
  bouton.textContent = "Calcul en cours...";
  try {
    const rep = await fetch("/api/estimer", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(lireFormulaire()),
    });
    const data = await rep.json();
    if (!rep.ok) throw new Error(data.erreur || "Le calcul a échoué");
    etat.dejaEstime = true;
    afficherResultat(data);
  } catch (e) {
    erreur.textContent = e.message;
    erreur.classList.remove("cache");
  } finally {
    bouton.disabled = false;
    bouton.textContent = "Estimer le prix";
  }
}

function afficherResultat(r) {
  $("#resultat-vide").classList.add("cache");
  $("#resultat-contenu").classList.remove("cache");

  $("#prix-grand").textContent = euros(r.prix);
  $("#quartier-info").innerHTML =
    `Quartier : <b>${esc(r.quartier)}</b>. Prix médian des annonces de ce quartier : <b>${euros(r.prix_median_quartier)}</b>.`;

  // la jauge : où se situe le prix dans la fourchette
  $("#jauge-bas").textContent = euros(r.bas);
  $("#jauge-haut").textContent = euros(r.haut);
  const etendue = r.haut - r.bas;
  const pos = etendue > 0 ? Math.max(0, Math.min(1, (r.prix - r.bas) / etendue)) : 0.5;
  $("#jauge-marqueur").style.left = (pos * 100) + "%";

  // ce qui fait monter ou baisser le prix
  const maxEffet = Math.max(...r.effets.map((e) => Math.abs(e.effet_pct)), 1);
  $("#effets").innerHTML = r.effets.map((e) => {
    const sens = e.effet_pct >= 0 ? "monte" : "baisse";
    const signe = e.effet_pct >= 0 ? "+" : "";
    const largeur = Math.max(4, Math.abs(e.effet_pct) / maxEffet * 100);
    return `<div class="effet">
      <div>${esc(e.nom)}<small>${esc(e.valeur)}</small></div>
      <div class="effet-barre"><div class="${sens}" style="width:${largeur}%"></div></div>
      <div class="effet-pct ${sens}">${signe}${String(e.effet_pct).replace(".", ",")} %</div>
    </div>`;
  }).join("");

  // les annonces proches
  $("#comparables").innerHTML = r.comparables.length
    ? r.comparables.map((c) => `<div class="comparable">
        <div><b>${euros(c.prix)}</b> <span class="petit">par nuit</span><br>
        <span class="petit">${esc(c.quartier)}, ${c.capacite} voyageurs, à ${String(c.distance_km).replace(".", ",")} km</span></div>
        <a href="${esc(c.lien)}" target="_blank" rel="noopener">Voir l'annonce</a>
      </div>`).join("")
    : `<p class="aide">Pas d'annonce comparable trouvée.</p>`;
}

// =====================================================
// Page 2 : marché
// =====================================================
function prepareMarche() {
  const cles = Object.keys(DONNEES.villes);
  const premiere = cles[0];

  creerPills($("#pills-ville-marche"), premiere, afficherVille);

  carteMarche = L.map("carte-marche", { preferCanvas: true }).setView(DONNEES.villes[premiere].centre, 12);
  ajouterFond(carteMarche);
  couchePoints = L.layerGroup().addTo(carteMarche);

  afficherVille(premiere);
  dessinerEvolution();
}

function afficherVille(cle) {
  const v = DONNEES.villes[cle];

  $("#kpi-nb").textContent = nbFr(v.nb_annonces);
  $("#kpi-prix").textContent = euros(v.prix_median);
  $("#kpi-quartier").textContent = v.quartiers.length ? v.quartiers[0].nom : "-";
  $("#kpi-date").textContent = dateLongue(v.date);

  // la carte : un point par annonce, coloré selon le prix
  couchePoints.clearLayers();
  carteMarche.setView(v.centre, 12);
  v.points.forEach((p) => {
    L.circleMarker([p[0], p[1]], {
      radius: 5, weight: 1, color: "#fff", fillColor: couleurPrix(p[2], v.prix_median), fillOpacity: 0.9,
    })
      .bindTooltip(`<b>${euros(p[2])}</b> par nuit<br>${esc(p[3])}<br>${esc(p[4])}, ${p[5]} voyageurs`)
      .addTo(couchePoints);
  });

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
        tooltip: {
          callbacks: {
            label: (c) => `${euros(c.raw)} (médiane), ${v.quartiers[c.dataIndex].nb} annonces`,
          },
        },
      },
      scales: { x: { grid: { color: "#F0F1FB" }, ticks: { callback: (x) => x + " €" } }, y: { grid: { display: false } } },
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
        tooltip: { callbacks: { title: (c) => c[0].label + " € par nuit", label: (c) => `${String(c.raw).replace(".", ",")} % des annonces` } },
      },
      scales: { y: { grid: { color: "#F0F1FB" }, ticks: { callback: (x) => x + " %" } }, x: { grid: { display: false } } },
    },
  });
}

function dessinerEvolution() {
  const villes = DONNEES.villes;
  const dates = [...new Set(Object.values(villes).flatMap((v) => v.evolution.map((e) => e.date)))].sort();

  if (dates.length < 2) {
    $("#evolution-note").textContent = "Il n'y a qu'une seule date de données pour le moment, la courbe apparaîtra avec plusieurs dates.";
  }

  const datasets = Object.entries(villes).map(([cle, v]) => {
    const parDate = Object.fromEntries(v.evolution.map((e) => [e.date, e]));
    return {
      label: v.nom,
      data: dates.map((d) => (parDate[d] ? parDate[d].prix_median : null)),
      borderColor: COULEURS_VILLES[cle] || ENCRE,
      backgroundColor: COULEURS_VILLES[cle] || ENCRE,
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
      scales: { y: { grid: { color: "#F0F1FB" }, ticks: { callback: (x) => x + " €" } }, x: { grid: { display: false } } },
    },
  });
}

// =====================================================
// Page 3 : modèle
// =====================================================
function prepareModele() {
  const g = RESULTATS.global;
  const gain = (1 - g.modele.mae_euros / g.baseline.mae_euros) * 100;

  $("#m-mae").textContent = euros(g.modele.mae_euros);
  $("#m-base").textContent = euros(g.baseline.mae_euros);
  $("#m-gain").textContent = "-" + Math.round(gain) + " %";
  $("#m-pct").textContent = Math.round(g.modele.pct_dans_20pct) + " %";
  $("#m-details").textContent =
    `${nbFr(RESULTATS.nb_train)} lignes pour l'entraînement, ${nbFr(RESULTATS.nb_test)} annonces pour le test. ` +
    `La fourchette contient le vrai prix pour ${String(RESULTATS.intervalle.couverture_test).replace(".", ",")} % des annonces de test. ` +
    `Dernières données : ${dateLongue(RESULTATS.date_derniere)}.`;

  // erreur moyenne par ville : baseline contre modèle
  const cles = Object.keys(RESULTATS.par_ville);
  nouveauGraphique("graph-villes", {
    type: "bar",
    data: {
      labels: cles.map((c) => RESULTATS.par_ville[c].nom),
      datasets: [
        { label: "Baseline (médiane du quartier)", data: cles.map((c) => RESULTATS.par_ville[c].baseline.mae_euros), backgroundColor: JAUNE, borderRadius: 8 },
        { label: "Modèle CatBoost", data: cles.map((c) => RESULTATS.par_ville[c].modele.mae_euros), backgroundColor: BLEU, borderRadius: 8 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { tooltip: { callbacks: { label: (c) => `${c.dataset.label} : ${euros(c.raw)} d'erreur en moyenne` } } },
      scales: { y: { grid: { color: "#F0F1FB" }, ticks: { callback: (x) => x + " €" } }, x: { grid: { display: false } } },
    },
  });

  // prix réel contre prix prédit
  const MAX = 500;
  const parVille = {};
  RESULTATS.points.forEach((p) => {
    (parVille[p.ville] = parVille[p.ville] || []).push({ x: p.reel, y: p.predit, quartier: p.quartier, type: p.type });
  });
  const nuages = Object.entries(parVille).map(([cle, pts]) => ({
    label: (RESULTATS.par_ville[cle] || {}).nom || cle,
    data: pts,
    backgroundColor: (COULEURS_VILLES[cle] || ENCRE) + "AA",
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
            label: (c) => [`${c.raw.quartier} (${c.raw.type})`, `Réel : ${euros(c.raw.x)}, prédit : ${euros(c.raw.y)}`],
          },
        },
      },
      scales: {
        x: { min: 0, max: MAX, title: { display: true, text: "Prix réel (€)" }, grid: { color: "#F0F1FB" } },
        y: { min: 0, max: MAX, title: { display: true, text: "Prix prédit (€)" }, grid: { color: "#F0F1FB" } },
      },
    },
  });

  // importance des variables
  const imp = RESULTATS.importance;
  nouveauGraphique("graph-importance", {
    type: "bar",
    data: {
      labels: imp.map((i) => i.libelle),
      datasets: [{ data: imp.map((i) => i.importance), backgroundColor: ROSE, borderRadius: 8 }],
    },
    options: {
      indexAxis: "y", responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (c) => `Importance : ${String(c.raw).replace(".", ",")} %` } },
      },
      scales: { x: { grid: { color: "#F0F1FB" }, ticks: { callback: (x) => x + " %" } }, y: { grid: { display: false } } },
    },
  });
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

  prepareEstimer();
  prepareMarche();
  prepareModele();
  prepareOnglets();
}

demarrer().catch((e) => {
  document.querySelector("main").innerHTML =
    `<div class="carte-blanche"><h2>Oups</h2><p>L'application n'a pas pu charger les données (${esc(e.message)}). ` +
    `As-tu bien lancé les scripts 01 à 04 avant le 05 ?</p></div>`;
});
