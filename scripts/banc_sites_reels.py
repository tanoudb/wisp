"""Banc sur les sites d'entraînement réels : `wisp "<demande>" <adresse>` contre la recette écrite à la main.

Pour chaque site : (1) la recette de référence de `exemples/` est lancée (récolte bornée), (2) la commande est lancée avec une
demande en langage simple, (3) les deux sorties sont comparées champ par champ, enregistrement par enregistrement (appariés
par une clé). Le rapport (`docs/essais/sites-reels-AAAA-MM-JJ.md`) donne, par site : complétude, exactitude, rappel,
méthode, temps, pages.

Ces sites sont publiés pour s'entraîner à la récolte : ce sont les **seules adresses extérieures permises**. Une passe
chacun, au rythme par défaut de la commande (`rapide`), plus 3 s entre deux sites ; robots.txt est ignoré par défaut (décision
du 05/12 : ni Disallow ni Crawl-delay), le ralentissement sur 429 et Retry-After reste actif.

    uv run python scripts/banc_sites_reels.py            # tous les sites
    uv run python scripts/banc_sites_reels.py books quotes
    uv run python scripts/banc_sites_reels.py debit --empreinte   # le cas de débit avec le cran à empreinte forcé

Définitions (écrites avant toute mesure) :
- **complétude** : part des valeurs remplies, sur les champs de la demande, dans toutes les lignes lues par la commande ;
- **exactitude** : parmi les valeurs remplies des lignes retrouvées dans la référence (même clé) et dont le champ a un
  équivalent dans la référence, part de celles qui sont égales à la référence ;
- **rappel** : part des lignes de la référence que la commande a aussi lues.
Un champ sans équivalent dans la référence (« non comparable ») compte dans la complétude, pas dans l'exactitude.
Le critère de fin : complétude ≥ 90 %, exactitude ≥ 95 % et rappel ≥ 95 % (un site qui passe les trois est « tenu »).
Les cas de la liste puis des fiches (M9) et de la page rendue par Chrome (M7) ont les mêmes seuils.

Une référence est une recette de `exemples/` écrite à la main, ou (`reference_jsonl`) un fichier lu hors de Wisp par
`scripts/references_banc.py` quand le site exige des en-têtes ou un POST qu'une recette ne sait pas envoyer. Le banc de
la pagination (04/12) lit chaque liste en entier : plus aucune borne d'une page sur une liste qui en a plusieurs.
"""

from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parent.parent
AUTORISATION = "site bac à sable publié pour l'entraînement au scraping (banc des sites d'entraînement)"
PAUSE_ENTRE_SITES_S = 3.0
SEUIL_COMPLETUDE, SEUIL_EXACTITUDE, SEUIL_RAPPEL = 0.90, 0.95, 0.95
# Étape 8 : la 2ᵉ passe ne doit pas être plus lente que la 1ʳᵉ (5 % de bruit de réseau permis) ; le gain du total, lui,
# doit être positif. Un site d'une seule page (le profil lit la page que la récolte relit) ne laisse rien à gagner.
TOLERANCE_TEMPS = 1.05
# ... et d'une marge fixe : 5 % de 0,3 s font 15 ms, moins que le bruit du réseau sur un cas d'une seule requête.
MARGE_TEMPS_S = 0.15


def plus_lente(passe2_s: float, passe1_s: float) -> bool:
    """La 2ᵉ passe est plus lente seulement au-delà de 5 % ET de la marge fixe (le total des cas, lui, doit gagner)."""
    return passe2_s > passe1_s * TOLERANCE_TEMPS and passe2_s > passe1_s + MARGE_TEMPS_S


@dataclass
class Site:
    nom: str
    adresse: str
    demande: str
    collection: str  # celle de la commande (l'entité de la demande au pluriel)
    recette: str  # la référence écrite à la main
    collection_ref: str
    cle: tuple[str, str]  # (champ de la commande, champ de la référence) qui apparie les lignes
    equivalents: dict[str, str | None]  # champ de la commande → champ de la référence (None : non comparable)
    pages_commande: int
    pages_reference: int
    remarque: str = ""
    options: tuple[str, ...] = ()  # options de la commande (`--navigateur` pour une page rendue par JavaScript)
    reference_jsonl: str | None = None  # fichier de `docs/essais/references/` lu hors de Wisp (sinon, `recette`)


SITES = [
    Site(
        "books-toscrape",
        "https://books.toscrape.com/",
        "titre, prix, note et lien de chaque livre",
        "livres",
        "books-toscrape.yaml",
        "livres",
        ("lien", "adresse"),
        {"titre": "titre", "prix": "prix", "note": "note", "lien": "adresse"},
        3,
        21,
        "liste de 20 livres par page ; la référence lit la fiche de chaque livre",
    ),
    Site(
        "quotes-toscrape",
        "https://quotes.toscrape.com/",
        "texte, auteur et étiquettes de chaque citation",
        "citations",
        "quotes-toscrape.yaml",
        "citations",
        ("texte", "texte"),
        {"texte": "texte", "auteur": "auteur", "etiquettes": "etiquettes"},
        10,
        10,
        "les 10 pages du site HTML (100 citations), la page suivante par le lien « Next »",
    ),
    Site(
        "pays-scrapethissite",
        "https://www.scrapethissite.com/pages/simple/",
        "nom, capitale, population et superficie de chaque pays",
        "pays",
        "pays-scrapethissite.yaml",
        "pays",
        ("nom", "nom"),
        {"nom": "nom", "capitale": "capitale", "population": "population", "surface": "superficie"},
        1,
        1,
        "250 pays sur une page",
    ),
    Site(
        "web-scraping-dev",
        "https://web-scraping.dev/products",
        "titre, prix, lien et image de chaque produit",
        "produits",
        "web-scraping-dev-sitemap.yaml",
        "produits",
        ("lien", "lien"),
        # Le prix de la liste (celui de la variante par défaut) n'est pas le `lowPrice` de la fiche : non comparable.
        {"titre": "nom", "prix": None, "lien": "lien", "image": None},
        2,
        8,
        "la référence lit les fiches du sitemap (ld+json), la commande la liste HTML",
    ),
    Site(
        "books-toscrape-fiches",
        "https://books.toscrape.com/",
        "titre, prix, upc, stock et description de chaque livre",
        "livres",
        "books-toscrape-fiches.yaml",
        "livres",
        ("lien", "lien"),
        {"titre": "titre", "prix": "prix", "reference": "reference", "stock": "stock", "description": "description"},
        21,
        21,
        "M9 : la liste ne donne que les liens ; UPC, stock et description sont dans la fiche (libellés, pas de classe). "
        "Le stock est comparé tel que la page l'écrit (« In stock (22 available) »), la demande ne disant pas un nombre",
    ),
    Site(
        "web-scraping-dev-produits",
        "https://web-scraping.dev/products",
        "titre, prix, marque et description de chaque produit",
        "produits",
        "web-scraping-dev-produits.yaml",
        "produits",
        ("lien", "lien"),
        # Comme pour la liste seule : le prix de la liste (24,99) n'est pas celui de la fiche (9,99, « from 12,99 ») ; la
        # fiche a deux prix aussi sûrs l'un que l'autre, la commande ne choisit pas et prend celui de la liste.
        {"titre": "titre", "prix": None, "marque": "marque", "description": "description"},
        12,
        12,
        "M9 : la marque est une ligne du tableau des caractéristiques (libellé « brand »)",
    ),
    Site(
        "web-scraping-dev-avis",
        "https://web-scraping.dev/reviews",
        "texte et date de chaque avis",
        "avis",
        "web-scraping-dev-avis.yaml",
        "avis",
        ("texte", "texte"),
        {"texte": "texte", "date": "date"},
        8,
        1,
        "M3 : le HTML servi n'a aucun avis (un JavaScript les écrit, 20 par lot, bouton « Load More ») ; le profil voit "
        "le POST GraphQL (au chargement, ou en cliquant seul le bouton, sans `--cliquer`), la recette le rejoue de "
        "curseur en curseur par HTTP (96 avis). Référence : le même POST lu lot par lot hors de Wisp",
        ("--navigateur",),
        "web-scraping-dev-avis.jsonl",
    ),
    Site(
        "web-scraping-dev-temoignages",
        "https://web-scraping.dev/testimonials",
        "texte de chaque témoignage",
        "temoignages",
        "",
        "temoignages",
        ("texte", "texte"),
        {"texte": "texte"},
        8,
        6,
        "défilement infini htmx (10 témoignages par lot, 60 en tout) : les lots sont des fragments HTML que le site ne "
        "sert qu'avec un `referer` ; le profil relève l'appel (hx-get, hx-headers), essaie sans puis avec les en-têtes, "
        "écrit les nécessaires : les 6 lots se lisent en HTTP, sans Chrome (le Crawl-delay de 2 s du site fixe le "
        "plancher : 5 requêtes de récolte = 10 s). Référence : les 6 lots lus hors de Wisp avec les en-têtes du site",
        (),
        "web-scraping-dev-temoignages.jsonl",
    ),
    Site(
        "quotes-toscrape-scroll",
        "https://quotes.toscrape.com/scroll",
        "texte, auteur et étiquettes de chaque citation",
        "citations",
        "quotes-toscrape-api.yaml",
        "citations",
        ("texte", "texte"),
        {"texte": "texte", "auteur": "auteur", "etiquettes": "etiquettes"},
        30,
        10,
        "page à défilement infini écrite par JavaScript : la commande trouve l'API de la page (`/api/quotes?page=1`), en "
        "reconnaît la pagination (`page`, `has_next`) et lit les 10 lots (100 citations). Référence écrite à la main : les "
        "10 adresses de l'API en départs, sans la pagination de Wisp",
        ("--navigateur",),
    ),
    Site(
        "quotes-toscrape-api",
        "https://quotes.toscrape.com/api/quotes?page=1",
        "texte, auteur et étiquettes de chaque citation",
        "citations",
        "quotes-toscrape-api.yaml",
        "citations",
        ("texte", "texte"),
        {"texte": "texte", "auteur": "auteur", "etiquettes": "etiquettes"},
        30,
        10,
        "l'appel JSON de la page à défilement, adresse donnée à la commande : 10 pages d'API (100 citations)",
    ),
    Site(
        "oscars-scrapethissite",
        "https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015",
        "titre, nominations et année de chaque film",
        "films",
        "oscars-scrapethissite.yaml",
        "films",
        ("titre", "titre"),
        {"titre": "titre", "nominations": "nominations", "annee": "annee"},
        1,
        1,
        "l'appel JSON de la page des Oscars (année 2015), adresse donnée à la commande",
    ),
    Site(
        "quotes-toscrape-js",
        "https://quotes.toscrape.com/js/",
        "texte, auteur et étiquettes de chaque citation",
        "citations",
        "quotes-toscrape-json.yaml",
        "citations",
        ("texte", "texte"),
        {"texte": "texte", "auteur": "auteur", "etiquettes": "etiquettes"},
        10,
        10,
        "page rendue par JavaScript : les citations sont dans un `var data` du HTML, 10 pages (100 citations)",
    ),
]


# Le banc n'impose aucun rythme : il mesure le défaut de la commande (`rythme.RYTHME_PAR_DEFAUT`, `rapide`).

# Le cas de débit : books.toscrape.com en entier (50 listes, 1 000 fiches), une passe, rythme par défaut, 8 pages à la fois.
# La référence (qualité) est lue sans Wisp, dans les pages que le client nu a téléchargées ; le client nu ne fait aucune
# extraction pendant la mesure (elle vient après, hors chronomètre).
CONCURRENCE_DEBIT = 8  # un site d'entraînement, pas un banc de charge : jamais plus
SEUIL_DEBIT = 0.80  # Wisp doit tenir au moins 80 % des pages par seconde du client nu
DEBIT = Site(
    "books-toscrape-debit",
    "https://books.toscrape.com/",
    "titre, prix, upc, stock et description de chaque livre",
    "livres",
    "",
    "livres",
    ("lien", "lien"),
    {"titre": "titre", "prix": "prix", "reference": "reference", "stock": "stock", "description": "description"},
    1050,
    1050,
    "M9, 50 listes puis 1 000 fiches, 8 pages à la fois, rythme par défaut",
    ("--concurrence", str(CONCURRENCE_DEBIT)),
)


@dataclass
class MesureDebit:
    mesure: Mesure
    pages_wisp: int = 0
    secondes_recolte: float = 0.0
    secondes_commande: float = 0.0
    pages_nu: int = 0
    secondes_nu: float = 0.0
    erreurs_nu: int = 0

    @property
    def pages_par_s_wisp(self) -> float:
        return self.pages_wisp / self.secondes_recolte if self.secondes_recolte else 0.0

    @property
    def pages_par_s_commande(self) -> float:
        return self.pages_wisp / self.secondes_commande if self.secondes_commande else 0.0

    @property
    def pages_par_s_nu(self) -> float:
        return self.pages_nu / self.secondes_nu if self.secondes_nu else 0.0

    @property
    def rapport(self) -> float | None:
        return self.pages_par_s_wisp / self.pages_par_s_nu if self.pages_par_s_nu else None

    def reussi(self) -> bool:
        return self.mesure.reussi() and self.rapport is not None and self.rapport >= SEUIL_DEBIT


@dataclass
class Passe2:
    """La 2ᵉ commande identique (étape 8) : elle doit partir de la méthode gardée, plus vite, à qualité égale."""

    code: int | None = None
    secondes: float = 0.0
    lignes: int = 0
    completude: float = 0.0
    exactitude: float | None = None
    rappel: float = 0.0
    requetes: str = ""
    requetes_total: int | None = None
    etat: str = "—"  # verification_passee · reparee · plan_complet · absente
    gain_secondes: float | None = None
    gain_requetes: int | None = None
    memes_valeurs: bool = False  # les lignes de la 2ᵉ passe sont celles de la 1ʳᵉ (champs de la demande)


@dataclass
class Mesure:
    site: str
    methode: str = "—"
    lignes: int = 0
    lignes_reference: int = 0
    appariees: int = 0
    completude: float = 0.0
    exactitude: float | None = None
    rappel: float = 0.0
    par_champ: dict[str, str] = field(default_factory=dict)
    secondes: float = 0.0
    secondes_reference: float = 0.0
    plancher_s: float = 0.0  # une requête nue vers la même adresse, même client HTTP (médiane de 3)
    pages: str = "?"
    requetes: str = ""  # la ligne « Requêtes » du rapport de la commande
    code: int | None = None
    arret: str = ""
    ecarts: list[str] = field(default_factory=list)
    requetes_total: int | None = None
    passe2: Passe2 | None = None  # la même commande relancée : elle repart de la mémoire des méthodes

    @property
    def rapport_plancher(self) -> float | None:
        """Temps de la commande / temps d'une requête nue (None sans plancher)."""
        return self.secondes / self.plancher_s if self.plancher_s else None

    def reussi(self) -> bool:
        return (
            self.exactitude is not None
            and self.completude >= SEUIL_COMPLETUDE
            and self.exactitude >= SEUIL_EXACTITUDE
            and self.rappel >= SEUIL_RAPPEL
        )

    def memoire_tenue(self) -> bool:
        """Étape 8 : la 2ᵉ passe part de la mémoire (vérification passée), elle est plus rapide, la qualité est égale."""
        p = self.passe2
        return (
            p is not None
            and p.code == 0
            and p.etat == "verification_passee"
            and not plus_lente(p.secondes, self.secondes)  # une page de profil à sauter : rien à gagner, pas de perte
            and p.memes_valeurs
            and p.completude >= self.completude - 1e-9
            and (p.exactitude or 0.0) >= (self.exactitude or 0.0) - 1e-9
            and p.rappel >= self.rappel - 1e-9
        )


def _total_requetes(ligne: str) -> int | None:
    trouve = re.search(r"(\d+) au total", ligne)
    return int(trouve.group(1)) if trouve else None


def _lignes(dossier: Path, collection: str) -> list[dict[str, Any]]:
    passes = sorted(dossier.glob(f"passe-*/{collection}.jsonl"))
    if not passes:
        return []
    return [json.loads(ligne) for ligne in passes[-1].read_text(encoding="utf-8").splitlines() if ligne.strip()]


def _vide(valeur: Any) -> bool:
    return valeur is None or valeur == "" or valeur == []


def _egal(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(float(a) - float(b)) < 1e-9
    if isinstance(a, str) and isinstance(b, str):
        return " ".join(a.split()) == " ".join(b.split())
    return a == b


def comparer(site: Site, ours: list[dict[str, Any]], ref: list[dict[str, Any]]) -> Mesure:
    m = Mesure(site.nom, lignes=len(ours), lignes_reference=len(ref))
    champs = list(site.equivalents)
    if ours:
        remplies = {c: sum(not _vide(ligne.get(c)) for ligne in ours) for c in champs}
        m.par_champ = {c: f"{remplies[c]}/{len(ours)}" for c in champs}
        m.completude = sum(remplies.values()) / (len(ours) * len(champs))
    cle_ours, cle_ref = site.cle
    par_cle = {str(ligne.get(cle_ours)): ligne for ligne in ours if not _vide(ligne.get(cle_ours))}
    comparees = justes = 0
    for r in ref:
        o = par_cle.get(str(r.get(cle_ref)))
        if o is None:
            continue
        m.appariees += 1
        for champ, equivalent in site.equivalents.items():
            if equivalent is None or _vide(o.get(champ)):
                continue
            comparees += 1
            if _egal(o.get(champ), r.get(equivalent)):
                justes += 1
            elif len(m.ecarts) < 8:
                m.ecarts.append(
                    f"{r.get(cle_ref)!s:.50} · {champ} : « {o.get(champ)!s:.60} » ≠ « {r.get(equivalent)!s:.60} »"
                )
    m.exactitude = justes / comparees if comparees else None
    m.rappel = m.appariees / len(ref) if ref else 0.0
    return m


def requete_nue(adresse: str, essais: int = 3) -> float:
    """Le plancher du réseau : une requête GET toute nue vers `adresse`, avec le client HTTP de Wisp (`curl_cffi`,
    empreinte de Chrome), session neuve à chaque essai (connexion et TLS compris, comme la première requête de Wisp).
    Rend la médiane de `essais` essais, en secondes."""
    from curl_cffi import requests

    durees = []
    for _ in range(essais):
        with requests.Session(impersonate="chrome") as session:
            debut = time.perf_counter()
            session.get(adresse, timeout=30, allow_redirects=True)
            durees.append(time.perf_counter() - debut)
    return sorted(durees)[len(durees) // 2]


def adresses_lues(dossier: Path) -> list[str]:
    """Les adresses que la récolte de Wisp a lues (état de la passe), dans l'ordre : le client nu lit les mêmes."""
    import sqlite3

    con = sqlite3.connect(f"file:{dossier / 'etat.sqlite3'}?mode=ro", uri=True)
    try:
        lignes = con.execute("SELECT adresse FROM pages WHERE etat = 'faite' ORDER BY seq DESC").fetchall()
    finally:
        con.close()
    return [ligne[0] for ligne in lignes]


async def _lire_nu(adresses: list[str], concurrence: int) -> tuple[dict[str, str], float, int]:
    """Un client nu : `httpx` asynchrone, `concurrence` requêtes à la fois, connexions gardées, aucune extraction. Rend
    (corps par adresse, secondes, erreurs)."""
    import asyncio

    import httpx

    corps: dict[str, str] = {}
    erreurs = 0
    place = asyncio.Semaphore(concurrence)

    async def lire(client: httpx.AsyncClient, adresse: str) -> None:
        nonlocal erreurs
        async with place:
            try:
                reponse = await client.get(adresse)
                if reponse.status_code == 200:
                    corps[adresse] = reponse.text
                else:
                    erreurs += 1
            except httpx.HTTPError:
                erreurs += 1

    limites = httpx.Limits(max_connections=concurrence, max_keepalive_connections=concurrence)
    async with httpx.AsyncClient(timeout=30, limits=limites, follow_redirects=True) as client:
        debut = time.perf_counter()
        await asyncio.gather(*(lire(client, a) for a in adresses))
        return corps, time.perf_counter() - debut, erreurs


def reference_des_fiches(corps: dict[str, str]) -> list[dict[str, Any]]:
    """Les livres lus dans les fiches téléchargées par le client nu, avec `parsel` : une référence sans Wisp."""
    from parsel import Selector

    lignes = []
    for adresse, html in corps.items():
        if not re.search(r"/catalogue/[^/]+_\d+/index\.html$", adresse):
            continue  # une liste
        s = Selector(text=html)
        titre = (s.css(".product_main h1::text").get() or "").strip()
        if not titre:
            continue
        prix = (s.css(".product_main p.price_color::text").get() or "").replace("£", "").replace("Â", "").strip()
        lignes.append(
            {
                "lien": adresse,
                "titre": titre,
                "prix": float(prix) if prix else None,
                "reference": (s.css("table.table-striped tr:nth-child(1) td::text").get() or "").strip(),
                "stock": " ".join("".join(s.css(".product_main p.availability *::text").getall()).split()),
                "description": (s.css("#product_description + p::text").get() or "").strip(),
            }
        )
    return lignes


def mesurer_debit(dossier: Path) -> MesureDebit:
    """Wisp (la commande, rythme par défaut, 8 pages à la fois) puis le client nu sur les mêmes adresses."""
    import asyncio

    from wisp import cli

    dossier.mkdir(parents=True, exist_ok=True)
    site = DEBIT
    tampon = io.StringIO()
    debut = time.perf_counter()
    with contextlib.redirect_stdout(tampon), contextlib.redirect_stderr(tampon):
        code = cli.main(
            [site.demande, site.adresse, "--sortie", str(dossier / "commande"), "--pages-max", str(site.pages_commande),
             "--autorisation", AUTORISATION, "--sans-memoire", *site.options]
        )  # fmt: skip  # le débit se mesure toujours depuis le plan complet, comme avant l'étape 8
    secondes = time.perf_counter() - debut
    sortie = tampon.getvalue()
    (dossier / "commande.txt").write_text(sortie, encoding="utf-8")
    journal = json.loads((dossier / "commande" / "essai.json").read_text(encoding="utf-8"))
    ours = _lignes(dossier / "commande", site.collection)
    adresses = adresses_lues(dossier / "commande")
    d = MesureDebit(Mesure(site.nom, lignes=len(ours)))
    d.pages_wisp, d.secondes_recolte, d.secondes_commande = (
        len(adresses),
        journal.get("secondes_recolte", 0.0),
        secondes,
    )
    print(
        f"  wisp      : code {code}, {len(ours)} lignes, {d.pages_wisp} pages en {d.secondes_recolte:.1f} s récolte "
        f"({d.secondes_commande:.1f} s commande) = {d.pages_par_s_wisp:.1f} pages/s",
        flush=True,
    )
    time.sleep(PAUSE_ENTRE_SITES_S)
    corps, d.secondes_nu, d.erreurs_nu = asyncio.run(_lire_nu(adresses, CONCURRENCE_DEBIT))
    d.pages_nu = len(corps)
    print(
        f"  client nu : {d.pages_nu}/{len(adresses)} pages en {d.secondes_nu:.1f} s = {d.pages_par_s_nu:.1f} pages/s "
        f"({d.erreurs_nu} erreurs) ; rapport Wisp / nu = {d.rapport or 0:.0%}",
        flush=True,
    )
    m = comparer(site, ours, reference_des_fiches(corps))
    m.code, m.secondes, m.pages, m.methode = code, secondes, str(d.pages_wisp), journal.get("methode", "—")
    m.requetes = next(
        (ligne.removeprefix("Requêtes").strip() for ligne in sortie.splitlines() if ligne.startswith("Requêtes")), ""
    )
    d.mesure = m
    print(
        f"  qualité   : complétude {m.completude:.0%}, exactitude "
        f"{'—' if m.exactitude is None else format(m.exactitude, '.0%')}, rappel {m.rappel:.0%} "
        f"({m.appariees}/{m.lignes_reference})",
        flush=True,
    )
    return d


def _pages_lues(sortie: str) -> str:
    trouve = re.search(r"(\d+) pages? faites|Terminée : (\d+) page", sortie)
    return next((g for g in trouve.groups() if g), "?") if trouve else "?"


def isoler_les_methodes(dossier: Path) -> None:
    """La mémoire des méthodes du banc est `<sortie>/methodes` (le dossier du site est `<sortie>/<site>`) : le banc n'écrit
    jamais dans celle de l'utilisateur, quelle que soit la façon dont ses fonctions sont appelées."""
    os.environ["WISP_METHODES"] = str(dossier.parent / "methodes")


def mesurer(site: Site, dossier: Path) -> Mesure:
    from wisp import cli

    isoler_les_methodes(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    if site.reference_jsonl is not None:
        fichier = RACINE / "docs" / "essais" / "references" / site.reference_jsonl
        ref = [json.loads(ligne) for ligne in fichier.read_text(encoding="utf-8").splitlines() if ligne.strip()]
        code_ref, secondes_ref = 0, 0.0
    else:
        tampon = io.StringIO()
        debut = time.perf_counter()
        with contextlib.redirect_stdout(tampon), contextlib.redirect_stderr(tampon):
            code_ref = cli.main(
                ["recolte", "lancer", str(RACINE / "exemples" / site.recette), "--sortie", str(dossier / "reference"),
                 "--pages-max", str(site.pages_reference)]
            )  # fmt: skip
        secondes_ref = time.perf_counter() - debut
        ref = _lignes(dossier / "reference", site.collection_ref)
    print(f"  référence : code {code_ref}, {len(ref)} lignes, {secondes_ref:.1f} s", flush=True)

    tampon = io.StringIO()
    debut = time.perf_counter()
    with contextlib.redirect_stdout(tampon), contextlib.redirect_stderr(tampon):
        code = cli.main(
            [site.demande, site.adresse, "--sortie", str(dossier / "commande"), "--pages-max", str(site.pages_commande),
             "--autorisation", AUTORISATION, *site.options]
        )  # fmt: skip
    secondes = time.perf_counter() - debut
    sortie = tampon.getvalue()
    (dossier / "commande.txt").write_text(sortie, encoding="utf-8")
    plancher = requete_nue(site.adresse)
    ours = _lignes(dossier / "commande", site.collection)
    m = comparer(site, ours, ref)
    m.code, m.secondes, m.secondes_reference, m.pages = code, secondes, secondes_ref, _pages_lues(sortie)
    m.plancher_s = plancher
    m.requetes = next(
        (ligne.removeprefix("Requêtes").strip() for ligne in sortie.splitlines() if ligne.startswith("Requêtes")), ""
    )
    journal = dossier / "commande" / "essai.json"
    if journal.is_file():
        m.methode = json.loads(journal.read_text(encoding="utf-8")).get("methode", "—")
    if not ours:
        arret = [ligne for ligne in sortie.splitlines() if ligne.startswith(("Arrêt", "Refus"))]
        m.arret = (arret[0] if arret else "aucune ligne lue")[:300]
    print(
        f"  commande  : code {code}, {len(ours)} lignes, méthode {m.methode}, complétude {m.completude:.0%}, "
        f"exactitude {'—' if m.exactitude is None else format(m.exactitude, '.0%')}, {secondes:.1f} s, "
        f"plancher {plancher:.2f} s (rapport {secondes / plancher:.1f})",
        flush=True,
    )
    m.requetes_total = _total_requetes(m.requetes)
    if code == 0 and ours:
        time.sleep(PAUSE_ENTRE_SITES_S)
        m.passe2 = deuxieme_passe(site, dossier, m, ours, ref)
    return m


def _sans_marques(lignes: list[dict[str, Any]]) -> list[str]:
    """Les lignes sans leurs champs de service (`_vu_le`…), triées : de quoi dire que deux passes ont lu la même chose."""
    return sorted(
        json.dumps({k: v for k, v in ligne.items() if not k.startswith("_")}, sort_keys=True, ensure_ascii=False)
        for ligne in lignes
    )


def deuxieme_passe(
    site: Site, dossier: Path, m: Mesure, ours: list[dict[str, Any]], ref: list[dict[str, Any]]
) -> Passe2:
    """La même commande, relancée dans un dossier neuf : la méthode gardée par la 1ʳᵉ passe doit la faire partir de la
    mémoire (le dossier des méthodes est celui du banc, jamais celui de l'utilisateur)."""
    from wisp import cli

    tampon = io.StringIO()
    debut = time.perf_counter()
    with contextlib.redirect_stdout(tampon), contextlib.redirect_stderr(tampon):
        code = cli.main(
            [site.demande, site.adresse, "--sortie", str(dossier / "commande-2"), "--pages-max", str(site.pages_commande),
             "--autorisation", AUTORISATION, *site.options]
        )  # fmt: skip
    secondes = time.perf_counter() - debut
    sortie = tampon.getvalue()
    (dossier / "commande-2.txt").write_text(sortie, encoding="utf-8")
    lignes = _lignes(dossier / "commande-2", site.collection)
    mesure = comparer(site, lignes, ref)
    p = Passe2(code=code, secondes=secondes, lignes=len(lignes), completude=mesure.completude)
    p.exactitude, p.rappel = mesure.exactitude, mesure.rappel
    p.memes_valeurs = _sans_marques(lignes) == _sans_marques(ours)
    p.requetes = next(
        (ligne.removeprefix("Requêtes").strip() for ligne in sortie.splitlines() if ligne.startswith("Requêtes")), ""
    )
    p.requetes_total = _total_requetes(p.requetes)
    journal = dossier / "commande-2" / "essai.json"
    if journal.is_file():
        memoire = json.loads(journal.read_text(encoding="utf-8")).get("memoire") or {}
        p.etat = memoire.get("etat", "—")
        p.gain_secondes, p.gain_requetes = memoire.get("gain_secondes"), memoire.get("gain_requetes")
    gagne = m.secondes - secondes
    print(
        f"  2ᵉ passe  : code {code}, {len(lignes)} lignes, mémoire : {p.etat}, {secondes:.1f} s (1ʳᵉ passe {m.secondes:.1f} s, "
        f"gain {gagne:.1f} s), requêtes {p.requetes_total}/{m.requetes_total}, mêmes valeurs : {p.memes_valeurs}, "
        f"complétude {p.completude:.0%}, exactitude {'—' if p.exactitude is None else format(p.exactitude, '.0%')}",
        flush=True,
    )
    return p


def rapport(mesures: list[Mesure], sites: list[Site], date: str, debit: MesureDebit | None = None) -> str:
    def pct(x: float | None) -> str:
        return "—" if x is None else f"{x:.1%}".replace(".", ",")

    reussis = [m for m in mesures if m.reussi()]
    lignes = [
        f'# Sites d\'entraînement réels : `wisp "<demande>" <adresse>` contre les recettes écrites à la main ({date})',
        "",
        "Banc reproductible : `uv run python scripts/banc_sites_reels.py` (une passe par site, petit débit, robots.txt ignoré par",
        "défaut). Sites : ceux de `exemples/`, publiés pour s'entraîner à la récolte, seules adresses extérieures permises.",
        "",
        "## Résultat",
        "",
        f"**{len(reussis)} site(s) sur {len(mesures)}** atteignent complétude ≥ {SEUIL_COMPLETUDE:.0%}, exactitude ≥ "
        f"{SEUIL_EXACTITUDE:.0%} et rappel ≥ {SEUIL_RAPPEL:.0%} (critère : tous) : "
        f"{'**critère tenu**' if len(reussis) == len(mesures) else '**critère non tenu**'}.",
        "",
        "| Site | Méthode | Lignes | Complétude | Exactitude | Rappel | Temps (commande) | Plancher | Temps / plancher "
        "| Pages | Verdict |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for m in mesures:
        verdict = "tenu" if m.reussi() else ("arrêt : " + m.arret if m.arret else "sous le seuil")
        lignes.append(
            f"| {m.site} | {m.methode} | {m.lignes} | {pct(m.completude)} | {pct(m.exactitude)} | {pct(m.rappel)} "
            f"({m.appariees}/{m.lignes_reference}) | {m.secondes:.2f} s | {m.plancher_s:.2f} s | "
            f"{'—' if m.rapport_plancher is None else format(m.rapport_plancher, '.1f')} | {m.pages} | {verdict} |"
        )
    lignes += [
        "",
        "Définitions (écrites avant la mesure) : complétude = valeurs remplies sur les champs de la demande ; exactitude = parmi",
        "les valeurs remplies des lignes retrouvées dans la référence, part égale à la référence ; rappel = lignes de la",
        "référence que la commande a aussi lues. « Pages » : pages lues par la récolte de la commande (hors essai).",
        "« Plancher » : une requête GET toute nue vers la même adresse, avec le même client HTTP que Wisp (`curl_cffi`, "
        "session neuve, médiane de 3) ; « Temps / plancher » : temps de la commande entière (garde, robots.txt, profil, "
        "essai, recette, récolte, exports ; sans le démarrage du programme) divisé par ce plancher.",
    ]
    lignes += _section_memoire(mesures)
    if debit is not None:
        lignes += _section_debit(debit)
    lignes += ["", "## Par site"]
    for m, s in zip(mesures, sites, strict=True):
        lignes += [
            "",
            f"### {m.site}",
            "",
            f"- Adresse : `{s.adresse}`",
            f"- Demande : « {s.demande} »",
            (
                f"- Référence : `docs/essais/references/{s.reference_jsonl}` (lue hors de Wisp par "
                f"`scripts/references_banc.py`, {m.lignes_reference} lignes)"
                if s.reference_jsonl
                else f"- Référence : `exemples/{s.recette}` (`--pages-max {s.pages_reference}`, "
                f"{m.lignes_reference} lignes, {m.secondes_reference:.1f} s)"
            ),
            f"- Commande : `--pages-max {s.pages_commande}`, code de sortie {m.code}, {m.lignes} lignes, {m.secondes:.1f} s",
            "- Champs remplis : " + (", ".join(f"{c} {v}" for c, v in m.par_champ.items()) or "—"),
            "- Champs sans équivalent dans la référence (hors exactitude) : "
            + (", ".join(c for c, e in s.equivalents.items() if e is None) or "aucun"),
        ]
        if m.requetes:
            lignes.append(f"- Requêtes : {m.requetes}")
        if s.remarque:
            lignes.append(f"- Remarque : {s.remarque}")
        if m.arret:
            lignes.append(f"- Arrêt de la commande : {m.arret}")
        for ecart in m.ecarts:
            lignes.append(f"- Écart : {ecart}")
    return "\n".join(lignes) + "\n"


def _section_memoire(mesures: list[Mesure]) -> list[str]:
    """Étape 8 : chaque cas passe deux fois ; la 2ᵉ passe part de la méthode gardée par la 1ʳᵉ (dossier des méthodes
    vide au départ). Les temps sont ceux de la commande entière."""

    def pct(x: float | None) -> str:
        return "—" if x is None else f"{x:.1%}".replace(".", ",")

    tenus = [m for m in mesures if m.memoire_tenue()]
    lignes = [
        "",
        "## La mémoire des méthodes : deux passes par cas",
        "",
        f"**{len(tenus)} cas sur {len(mesures)}** : la 2ᵉ passe part de la méthode gardée (vérification passée), elle est plus "
        f"rapide, avec les mêmes valeurs et une qualité au moins égale : "
        f"{'**critère tenu**' if len(tenus) == len(mesures) else '**critère non tenu**'}.",
        "",
        "| Site | 1ʳᵉ passe | 2ᵉ passe | Gain | Requêtes 1ʳᵉ / 2ᵉ | Mémoire (2ᵉ passe) | Complétude 1ʳᵉ / 2ᵉ | Exactitude 1ʳᵉ / 2ᵉ "
        "| Mêmes valeurs |",
        "|---|---:|---:|---:|---:|---|---:|---:|---|",
    ]
    for m in mesures:
        p = m.passe2
        if p is None:
            lignes.append(f"| {m.site} | {m.secondes:.1f} s | — | — | — | pas de 2ᵉ passe | — | — | — |")
            continue
        gain = m.secondes - p.secondes
        part = f"{gain / m.secondes:.0%}" if m.secondes else "—"
        lignes.append(
            f"| {m.site} | {m.secondes:.1f} s | {p.secondes:.1f} s | {gain:+.1f} s ({part}) | "
            f"{m.requetes_total if m.requetes_total is not None else '?'} / "
            f"{p.requetes_total if p.requetes_total is not None else '?'} | {p.etat} | "
            f"{pct(m.completude)} / {pct(p.completude)} | {pct(m.exactitude)} / {pct(p.exactitude)} | "
            f"{'oui' if p.memes_valeurs else '**non**'} |"
        )
    avec = [m for m in mesures if m.passe2 is not None]
    if avec:
        premiere, seconde = sum(m.secondes for m in avec), sum(m.passe2.secondes for m in avec if m.passe2)
        lignes += [
            "",
            f"Total des {len(avec)} cas : {premiere:.1f} s à la 1ʳᵉ passe, {seconde:.1f} s à la 2ᵉ "
            f"({premiere - seconde:+.1f} s, {(premiere - seconde) / premiere:.0%}).",
        ]
    lignes += [
        "",
        "La 1ʳᵉ passe est un plan complet (profil, plan de méthodes, essai, recette, récolte) ; la 2ᵉ relit quelques pages avec "
        "la recette gardée (et ses signatures de champs), saute le profil et l'essai, puis récolte. Le gain est celui du profil "
        "et de l'essai : il est faible quand la récolte domine la durée de la commande (la récolte de la 2ᵉ passe lit les "
        "mêmes pages). Les passes se suivent à 3 s d'écart ; une variation du réseau d'un site à l'autre se lit dans la "
        "colonne des requêtes.",
    ]
    return lignes


def _section_debit(d: MesureDebit) -> list[str]:
    m = d.mesure

    def pct(x: float | None) -> str:
        return "—" if x is None else f"{x:.1%}".replace(".", ",")

    rapport_ = "—" if d.rapport is None else f"{d.rapport:.0%}"
    return [
        "",
        "## Débit : `books.toscrape.com`, 50 listes et 1 000 fiches, une passe",
        "",
        f"Rythme `rapide`, {CONCURRENCE_DEBIT} pages à la fois pour Wisp (`--concurrence {CONCURRENCE_DEBIT}`) et pour le "
        "client nu (`httpx` asynchrone, mêmes adresses lues par Wisp, connexions gardées, aucune extraction pendant la "
        "mesure).",
        "",
        "| | Pages | Secondes | Pages par seconde |",
        "|---|---:|---:|---:|",
        f"| Wisp (récolte seule) | {d.pages_wisp} | {d.secondes_recolte:.1f} | {d.pages_par_s_wisp:.1f} |",
        f"| Wisp (commande entière) | {d.pages_wisp} | {d.secondes_commande:.1f} | {d.pages_par_s_commande:.1f} |",
        f"| Client nu | {d.pages_nu} | {d.secondes_nu:.1f} | {d.pages_par_s_nu:.1f} |",
        "",
        f"**Wisp / client nu : {rapport_}** (seuil {SEUIL_DEBIT:.0%}, sur la récolte seule : le client nu n'a ni garde, "
        f"ni profil, ni recette). Qualité : complétude {pct(m.completude)}, exactitude {pct(m.exactitude)}, rappel "
        f"{pct(m.rappel)} ({m.appariees}/{m.lignes_reference}). Erreurs du client nu : {d.erreurs_nu}. "
        + ("**Critère tenu.**" if d.reussi() else "**Critère non tenu.**"),
        "",
        f"Requêtes de la commande : {m.requetes or '—'}.",
        "La référence de qualité est lue sans Wisp (`parsel`) dans les pages que le client nu a téléchargées.",
    ]


def forcer_l_empreinte() -> None:
    """Mesure du cran à empreinte seul : la commande n'a plus le choix du client nu (patch en mémoire, rien d'écrit)."""
    from wisp.cli import demande
    from wisp.transport import EMPREINTE, Choix

    demande.choisir = lambda *_args, **_kw: Choix(EMPREINTE, ("forcé par le banc (--empreinte)",))


def main(argv: list[str]) -> int:
    date = datetime.date.today().isoformat()
    if "--empreinte" in argv:
        argv = [a for a in argv if a != "--empreinte"]
        forcer_l_empreinte()
        print("cran à empreinte forcé (le client nu n'est pas choisi)", flush=True)
    voulus = [s for s in SITES if not argv or any(a in s.nom for a in argv)]
    avec_debit = not argv or "debit" in argv
    # Un dossier neuf par lancement : sinon la récolte reprend la passe d'un lancement précédent (code 2) et le banc
    # relirait d'anciennes données.
    sortie = RACINE / "outputs" / "sites-reels" / f"{date}-{datetime.datetime.now():%H%M%S}"
    # Les méthodes gardées du banc sont à lui : vides au départ (la 1ʳᵉ passe de chaque site est un plan complet), jamais
    # celles de l'utilisateur (étape 8).
    os.environ["WISP_METHODES"] = str(sortie / "methodes")
    mesures: list[Mesure] = []
    for i, site in enumerate(voulus):
        if i:
            time.sleep(PAUSE_ENTRE_SITES_S)
        print(f"{site.nom} : {site.adresse}", flush=True)
        try:
            mesures.append(mesurer(site, sortie / site.nom))
        except Exception as erreur:  # noqa: BLE001 — un site qui plante est rapporté tel quel, le banc continue
            m = Mesure(site.nom, arret=f"{type(erreur).__name__}: {erreur}"[:300])
            mesures.append(m)
            print(f"  ERREUR {m.arret}", flush=True)
    debit: MesureDebit | None = None
    if avec_debit:
        time.sleep(PAUSE_ENTRE_SITES_S)
        print(f"{DEBIT.nom} : {DEBIT.adresse}", flush=True)
        try:
            debit = mesurer_debit(sortie / DEBIT.nom)
        except Exception as erreur:  # noqa: BLE001 — rapporté tel quel
            print(f"  ERREUR {type(erreur).__name__}: {erreur}", flush=True)
            debit = MesureDebit(Mesure(DEBIT.nom, arret=f"{type(erreur).__name__}: {erreur}"[:300]))
    if len(voulus) == len(SITES) and avec_debit:
        chemin = RACINE / "docs" / "essais" / f"sites-reels-{date}.md"
        chemin.write_text(rapport(mesures, voulus, date, debit), encoding="utf-8")
        print(f"rapport : {chemin}")
    (sortie / "mesures.json").parent.mkdir(parents=True, exist_ok=True)
    (sortie / "mesures.json").write_text(
        json.dumps([m.__dict__ for m in mesures], ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    tenu = all(m.reussi() and m.memoire_tenue() for m in mesures) and (debit is None or debit.reussi())
    return 0 if tenu else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
