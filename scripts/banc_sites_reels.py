"""Banc sur les sites d'entraînement réels : `wisp "<demande>" <adresse>` contre la recette écrite à la main.

Pour chaque site : (1) la recette de référence de `exemples/` est lancée (récolte bornée), (2) la commande est lancée avec une
demande en langage simple, (3) les deux sorties sont comparées champ par champ, enregistrement par enregistrement (appariés
par une clé). Le rapport (`docs/essais/sites-reels-AAAA-MM-JJ.md`) donne, par site : complétude, exactitude, rappel,
méthode, temps, pages.

Ces sites sont publiés pour s'entraîner à la récolte : ce sont les **seules adresses extérieures permises**. Une passe
chacun, petit débit (le rythme de chaque recette, plus 3 s entre deux sites) ; robots.txt est lu par la commande elle-même.

    uv run python scripts/banc_sites_reels.py            # tous les sites
    uv run python scripts/banc_sites_reels.py books quotes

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
        1,
        1,
        "M7 : le HTML servi n'a aucun avis (un JavaScript les écrit, 20 par lot, bouton « Load More ») ; la commande clique "
        "le bouton jusqu'à la fin (96 avis). Référence : le POST GraphQL du site lu lot par lot hors de Wisp",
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
        1,
        1,
        "M7 : défilement infini (htmx, 10 témoignages par lot, 60 en tout) ; les lots sont des fragments HTML que le site ne "
        "sert qu'avec des en-têtes (aucune API lisible par une recette) : la commande défile. Référence : les 6 lots lus "
        "hors de Wisp avec les en-têtes du site",
        ("--navigateur",),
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


def _pages_lues(sortie: str) -> str:
    trouve = re.search(r"(\d+) pages? faites|Terminée : (\d+) page", sortie)
    return next((g for g in trouve.groups() if g), "?") if trouve else "?"


def mesurer(site: Site, dossier: Path) -> Mesure:
    from wisp import cli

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
    return m


def rapport(mesures: list[Mesure], sites: list[Site], date: str) -> str:
    def pct(x: float | None) -> str:
        return "—" if x is None else f"{x:.1%}".replace(".", ",")

    reussis = [m for m in mesures if m.reussi()]
    lignes = [
        f'# Sites d\'entraînement réels : `wisp "<demande>" <adresse>` contre les recettes écrites à la main ({date})',
        "",
        "Banc reproductible : `uv run python scripts/banc_sites_reels.py` (une passe par site, petit débit, robots.txt lu par la",
        "commande). Sites : ceux de `exemples/`, publiés pour s'entraîner à la récolte, seules adresses extérieures permises.",
        "",
        "## Résultat",
        "",
        f"**{len(reussis)} site(s) sur {len(mesures)}** atteignent complétude ≥ {SEUIL_COMPLETUDE:.0%}, exactitude ≥ "
        f"{SEUIL_EXACTITUDE:.0%} et rappel ≥ {SEUIL_RAPPEL:.0%} (critère : tous) : "
        f"{'**critère tenu**' if len(reussis) == len(mesures) else '**critère non tenu**'}.",
        "",
        "| Site | Méthode | Lignes | Complétude | Exactitude | Rappel | Temps (commande) | Pages | Verdict |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for m in mesures:
        verdict = "tenu" if m.reussi() else ("arrêt : " + m.arret if m.arret else "sous le seuil")
        lignes.append(
            f"| {m.site} | {m.methode} | {m.lignes} | {pct(m.completude)} | {pct(m.exactitude)} | {pct(m.rappel)} "
            f"({m.appariees}/{m.lignes_reference}) | {m.secondes:.1f} s | {m.pages} | {verdict} |"
        )
    lignes += [
        "",
        "Définitions (écrites avant la mesure) : complétude = valeurs remplies sur les champs de la demande ; exactitude = parmi",
        "les valeurs remplies des lignes retrouvées dans la référence, part égale à la référence ; rappel = lignes de la",
        "référence que la commande a aussi lues. « Pages » : pages lues par la récolte de la commande (hors essai).",
        "",
        "## Par site",
    ]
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
        if s.remarque:
            lignes.append(f"- Remarque : {s.remarque}")
        if m.arret:
            lignes.append(f"- Arrêt de la commande : {m.arret}")
        for ecart in m.ecarts:
            lignes.append(f"- Écart : {ecart}")
    return "\n".join(lignes) + "\n"


def main(argv: list[str]) -> int:
    date = datetime.date.today().isoformat()
    voulus = [s for s in SITES if not argv or any(a in s.nom for a in argv)]
    # Un dossier neuf par lancement : sinon la récolte reprend la passe d'un lancement précédent (code 2) et le banc
    # relirait d'anciennes données.
    sortie = RACINE / "outputs" / "sites-reels" / f"{date}-{datetime.datetime.now():%H%M%S}"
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
    if len(voulus) == len(SITES):
        chemin = RACINE / "docs" / "essais" / f"sites-reels-{date}.md"
        chemin.write_text(rapport(mesures, voulus, date), encoding="utf-8")
        print(f"rapport : {chemin}")
    (sortie / "mesures.json").parent.mkdir(parents=True, exist_ok=True)
    (sortie / "mesures.json").write_text(
        json.dumps([m.__dict__ for m in mesures], ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return 0 if all(m.reussi() for m in mesures) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
