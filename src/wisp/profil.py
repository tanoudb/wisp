"""Le profil d'un site avant de le récolter : en lecture seule et en très peu de requêtes, à quoi a-t-on affaire ?

Au plus trois requêtes sans navigateur : `robots.txt`, la page, et un sitemap s'il est annoncé (on ne fait que compter
ses `<loc>`). Avec le navigateur, une lecture de plus (la même page, rendue). Jamais de contournement : aucun clic,
aucune résolution de défi, aucun nouvel essai après un refus ; si `robots.txt` interdit l'adresse, la page n'est pas
demandée.

Ce module est de la logique pure : le réseau est injecté (`lire`, et `lire_navigateur` pour la comparaison), de sorte
que les tests tournent contre le faux site local. La recommandation est l'une de :

- `http` : le contenu se lit dans la page servie en HTTP ;
- `json` : les données sont dans un bloc JSON de la page (le bloc est nommé, c'est la désignation des recettes) ;
- `navigateur` : page vide sans bloc JSON, ou page de défi ;
- `arret` : refus du site, limite de débit, redirection ou page absente, `robots.txt` qui interdit.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit

from .blocage import Verdict, _texte_visible, juger
from .json_embarque import BlocTrouve, inventaire
from .parcours import Reponse
from .robots import Robots
from .sentinelle import ENTETE_REFUS

AGENT = "wisp"
SITEMAPS_MAX = 10  # lignes `Sitemap:` gardées
TAILLE_JSON_UTILE = 100  # un bloc JSON plus petit n'est pas un jeu de données (fil d'Ariane, marque, drapeau)
TEXTE_PAUVRE = 200  # texte visible sous lequel la page est une coquille si elle porte des scripts
SCRIPTS_NOMBREUX = 15
ELEMENTS_LISTES_MAX = 20  # blocs listés dans la sortie

RECOMMANDATIONS = ("http", "json", "navigateur", "arret")

# (fournisseur, en-tête, motif cherché dans sa valeur ou None s'il suffit qu'il existe) : signes de réseau ou de
# protection que les en-têtes de réponse laissent voir. Un fournisseur reconnu n'est pas un blocage : c'est le verdict
# de `blocage.juger` qui dit si la page est refusée.
SIGNATURES_ENTETES: tuple[tuple[str, str, re.Pattern[str] | None], ...] = (
    ("cloudflare", "cf-ray", None),
    ("cloudflare", "cf-mitigated", None),
    ("cloudflare", "server", re.compile(r"cloudflare", re.IGNORECASE)),
    ("akamai", "server", re.compile(r"akamai", re.IGNORECASE)),
    ("akamai", "x-akamai-transformed", None),
    ("akamai", "akamai-grn", None),
    ("datadome", "x-datadome", None),
    ("datadome", "x-datadome-cid", None),
    ("datadome", "set-cookie", re.compile(r"\bdatadome=", re.IGNORECASE)),
    ("perimeterx", "x-px-blocked", None),
    ("perimeterx", "set-cookie", re.compile(r"\b_px\w*=", re.IGNORECASE)),
    ("imperva", "x-iinfo", None),
    ("imperva", "x-cdn", re.compile(r"imperva|incapsula", re.IGNORECASE)),
    ("imperva", "set-cookie", re.compile(r"\b(?:incap_ses|visid_incap)\w*=", re.IGNORECASE)),
    ("awswaf", "x-amzn-waf-action", None),
    ("cloudfront", "x-amz-cf-id", None),
    ("cloudfront", "via", re.compile(r"cloudfront", re.IGNORECASE)),
    ("kasada", "x-kpsdk-ct", None),
    ("sucuri", "x-sucuri-id", None),
    ("sucuri", "server", re.compile(r"sucuri", re.IGNORECASE)),
)

_RACINE_VIDE = re.compile(
    r"<div\b[^>]{0,500}\bid\s*=\s*[\"'](?P<id>root|app|__next|__nuxt)[\"'][^>]{0,500}>\s*</div>", re.IGNORECASE
)
_SCRIPT = re.compile(r"<script\b", re.IGNORECASE)
_LIEN = re.compile(r"<a\b[^>]{0,500}\bhref\s*=", re.IGNORECASE)
_LOC = re.compile(r"<loc\b", re.IGNORECASE)


# ═══ Les morceaux du profil ═══════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class ProfilRobots:
    etat: str  # « lu », « absent » (tout permis), « inaccessible » (rien de permis)
    statut: int | None
    permis: bool
    groupe: str | None = None
    regles: tuple[str, ...] = ()  # les règles du groupe qui touchent l'adresse
    crawl_delay: float | None = None
    sitemaps: tuple[str, ...] = ()
    erreur: str | None = None


@dataclass(frozen=True)
class ProfilPage:
    statut: int | None
    adresse_finale: str
    octets: int
    duree_ms: float
    fournisseurs: tuple[str, ...]  # « cloudflare (en-tête cf-ray) »
    verdict: str  # ok | bloque | defi | limite | vide
    motif: str
    fournisseur_verdict: str | None = None
    location: str | None = None  # redirection non suivie
    erreur: str | None = None


@dataclass(frozen=True)
class ProfilJson:
    blocs: tuple[BlocTrouve, ...] = ()
    ecartes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SignesJs:
    """Ce qui dit que la page est écrite par JavaScript. `probable` : assez pour qu'un navigateur change la lecture."""

    texte_visible: int
    scripts: int
    racine_vide: str | None  # `#root`, `#app`, `#__next` ou `#__nuxt` sans rien dedans
    signes: tuple[str, ...]
    probable: bool


@dataclass(frozen=True)
class ProfilSitemap:
    adresse: str
    statut: int | None
    locs: int | None  # nombre de `<loc>`, None si non lu
    erreur: str | None = None


@dataclass(frozen=True)
class Comparaison:
    """La même page, lue en HTTP puis rendue par le navigateur."""

    statut: int | None
    octets_http: int
    octets_navigateur: int
    texte_http: int
    texte_navigateur: int
    liens_http: int
    liens_navigateur: int
    contenu_apparait: bool
    verdict_navigateur: str
    motif_navigateur: str
    duree_ms: float
    blocs_json_navigateur: int
    erreur: str | None = None


@dataclass(frozen=True)
class Profil:
    adresse: str
    robots: ProfilRobots
    page: ProfilPage | None
    json: ProfilJson
    js: SignesJs | None
    sitemap: ProfilSitemap | None
    recommandation: str
    raison: str
    bloc: str | None = None  # `json` : la désignation du bloc à lire dans la recette
    comparaison: Comparaison | None = None
    requetes: int = 0  # requêtes envoyées au site (hors navigateur)

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


# ═══ Lectures pures ═══════════════════════════════════════════════════════════════════════════════


def origine(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return f"{morceaux.scheme.lower()}://{morceaux.netloc.lower()}"


def chemin_et_requete(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return (morceaux.path or "/") + (f"?{morceaux.query}" if morceaux.query else "")


def sitemaps_annonces(texte: str, base: str) -> tuple[str, ...]:
    """Les lignes `Sitemap:` d'un robots.txt (adresses http(s) du même hôte seulement, au plus `SITEMAPS_MAX`)."""
    hote = urlsplit(base).netloc.lower()
    trouves: list[str] = []
    for brute in texte.splitlines():
        ligne = brute.split("#", 1)[0].strip()
        nom, _, valeur = ligne.partition(":")
        if nom.strip().lower() != "sitemap" or not valeur.strip():
            continue
        adresse = urljoin(base, valeur.strip())
        morceaux = urlsplit(adresse)
        if morceaux.scheme in ("http", "https") and morceaux.netloc.lower() == hote and adresse not in trouves:
            trouves.append(adresse)
        if len(trouves) >= SITEMAPS_MAX:
            break
    return tuple(trouves)


def fournisseurs_des_entetes(entetes: Mapping[str, str]) -> tuple[str, ...]:
    """Les fournisseurs que les en-têtes laissent reconnaître, chacun avec l'en-tête qui le dit."""
    en = {str(k).lower(): str(v) for k, v in entetes.items()}
    trouves: dict[str, str] = {}
    for fournisseur, nom, motif in SIGNATURES_ENTETES:
        valeur = en.get(nom)
        if valeur is None or fournisseur in trouves:
            continue
        if motif is None or motif.search(valeur):
            trouves[fournisseur] = nom
    return tuple(f"{f} (en-tête {nom})" for f, nom in trouves.items())


def signes_js(html: str) -> SignesJs:
    visible = len(_texte_visible(html))
    scripts = len(_SCRIPT.findall(html))
    racine = _RACINE_VIDE.search(html)
    signes: list[str] = []
    if racine is not None:
        signes.append(f"conteneur #{racine.group('id')} vide")
    if visible < TEXTE_PAUVRE:
        signes.append(f"{visible} caractères de texte visible")
    if scripts >= SCRIPTS_NOMBREUX:
        signes.append(f"{scripts} scripts")
    probable = racine is not None or (visible < TEXTE_PAUVRE and scripts >= 1)
    return SignesJs(visible, scripts, racine.group("id") if racine else None, tuple(signes), probable)


def lire_json(html: str) -> ProfilJson:
    trouve = inventaire(html)
    return ProfilJson(trouve.blocs, trouve.ecartes)


def _bloc_utile(blocs: tuple[BlocTrouve, ...]) -> BlocTrouve | None:
    utiles = [b for b in blocs if b.taille >= TAILLE_JSON_UTILE]
    return max(utiles, key=lambda b: b.taille) if utiles else None


def _compter_liens(html: str) -> int:
    return len(_LIEN.findall(html))


def recommander(
    robots: ProfilRobots,
    page: ProfilPage | None,
    json_page: ProfilJson,
    js: SignesJs | None,
) -> tuple[str, str, str | None]:
    """(recommandation, raison en une phrase, bloc JSON à lire s'il y en a un)."""
    if robots.etat == "inaccessible":
        return "arret", f"robots.txt inaccessible (statut {robots.statut}) : rien n'est permis", None
    if not robots.permis:
        regle = f" ({robots.regles[-1]})" if robots.regles else ""
        return "arret", f"robots.txt interdit cette adresse pour l'agent {AGENT}{regle}", None
    if page is None or page.statut is None:
        erreur = page.erreur if page else "page non lue"
        return "arret", f"aucune réponse du site ({erreur})", None
    if 300 <= page.statut < 400:
        cible = f" vers {page.location}" if page.location else ""
        return "arret", f"redirection (statut {page.statut}){cible} : profiler l'adresse d'arrivée", None
    if page.verdict == "defi":
        return "navigateur", f"page de défi ({page.motif}) : seul un navigateur la franchit", None
    if page.verdict in ("bloque", "limite"):
        return "arret", f"{page.verdict} : {page.motif}", None
    if not 200 <= page.statut < 300:
        return "arret", f"statut {page.statut} : pas une page lisible", None
    assert js is not None
    bloc = _bloc_utile(json_page.blocs)
    if bloc is not None and (js.probable or bloc.taille > js.texte_visible):
        pourquoi = (
            "la page est écrite par JavaScript"
            if js.probable
            else f"le bloc pèse plus que le texte ({js.texte_visible})"
        )
        return (
            "json",
            f"données dans le bloc {bloc.bloc} ({bloc.forme}, {bloc.taille} caractères) : {pourquoi}",
            bloc.bloc,
        )
    if page.verdict == "vide":
        return "navigateur", f"page vide sans bloc JSON ({page.motif})", None
    if js.racine_vide is not None:
        return (
            "navigateur",
            f"conteneur #{js.racine_vide} vide et aucun bloc JSON : la page se remplit par JavaScript",
            None,
        )
    return (
        "http",
        f"contenu lisible en HTTP ({js.texte_visible} caractères de texte visible, verdict {page.verdict})",
        None,
    )


def comparer(http: Reponse, rendu: Reponse) -> Comparaison:
    """Compare la page HTTP et la page rendue : taille, texte visible, liens, contenu qui apparaît."""
    texte_http, texte_nav = len(_texte_visible(http.html)), len(_texte_visible(rendu.html))
    liens_http, liens_nav = _compter_liens(http.html), _compter_liens(rendu.html)
    apparait = (texte_nav - texte_http >= 100 and texte_nav >= 1.5 * texte_http) or liens_nav - liens_http >= 3
    verdict = juger(rendu.statut, rendu.entetes, rendu.html)
    return Comparaison(
        statut=rendu.statut,
        octets_http=len(http.html.encode("utf-8")),
        octets_navigateur=len(rendu.html.encode("utf-8")),
        texte_http=texte_http,
        texte_navigateur=texte_nav,
        liens_http=liens_http,
        liens_navigateur=liens_nav,
        contenu_apparait=apparait,
        verdict_navigateur=verdict.etat,
        motif_navigateur=verdict.motif,
        duree_ms=round(rendu.duree_ms, 1),
        blocs_json_navigateur=len(inventaire(rendu.html).blocs),
    )


# ═══ Le profil ════════════════════════════════════════════════════════════════════════════════════

Lecteur = Callable[[str], Reponse]


def _lire_robots(adresse: str, lire: Lecteur) -> tuple[ProfilRobots, str]:
    url = f"{origine(adresse)}/robots.txt"
    chemin = chemin_et_requete(adresse)
    try:
        reponse = lire(url)
    except Exception as erreur:  # noqa: BLE001 — pas de réponse : robots.txt inaccessible, rien de permis
        return ProfilRobots("inaccessible", None, False, erreur=f"{type(erreur).__name__}: {erreur}"), ""
    robots = Robots.depuis_reponse(reponse.statut or 0, reponse.html, AGENT)
    sitemaps = sitemaps_annonces(reponse.html, url) if robots.etat == "lu" else ()
    return (
        ProfilRobots(
            etat=robots.etat,
            statut=reponse.statut,
            permis=robots.permis(chemin),
            groupe=robots.groupe,
            regles=tuple(robots.regles_correspondantes(chemin)),
            crawl_delay=robots.crawl_delay,
            sitemaps=sitemaps,
        ),
        reponse.html,
    )


def _profil_page(reponse: Reponse) -> ProfilPage:
    verdict: Verdict = juger(reponse.statut, reponse.entetes, reponse.html)
    entetes = {str(k).lower(): str(v) for k, v in reponse.entetes.items()}
    fournisseurs = list(fournisseurs_des_entetes(entetes))
    if ENTETE_REFUS in entetes:
        fournisseurs.append(f"refus annoncé (en-tête {ENTETE_REFUS})")
    return ProfilPage(
        statut=reponse.statut,
        adresse_finale=reponse.adresse_finale,
        octets=len(reponse.html.encode("utf-8")),
        duree_ms=round(reponse.duree_ms, 1),
        fournisseurs=tuple(fournisseurs),
        verdict=verdict.etat,
        motif=verdict.motif,
        fournisseur_verdict=verdict.fournisseur,
        location=reponse.location,
    )


def _lire_sitemap(adresse: str, lire: Lecteur) -> ProfilSitemap:
    try:
        reponse = lire(adresse)
    except Exception as erreur:  # noqa: BLE001
        return ProfilSitemap(adresse, None, None, f"{type(erreur).__name__}: {erreur}")
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        return ProfilSitemap(adresse, reponse.statut, None, f"statut {reponse.statut}")
    return ProfilSitemap(adresse, reponse.statut, len(_LOC.findall(reponse.html)))


def profiler(
    adresse: str,
    lire: Lecteur,
    lire_navigateur: Lecteur | None = None,
) -> Profil:
    """Le profil de `adresse`. `lire(url)` rend une `Reponse` HTTP SANS suivre de redirection et SANS nouvel essai ;
    `lire_navigateur(url)` (facultatif) rend la page rendue par le navigateur. Les requêtes au site : robots.txt, la
    page, puis le premier sitemap annoncé : trois au plus. Le navigateur n'est lancé que si la page a été lue sans
    refus."""
    requetes = 0
    robots, _ = _lire_robots(adresse, lire)
    requetes += 1
    if robots.etat == "inaccessible" or not robots.permis:
        recommandation, raison, _ = recommander(robots, None, ProfilJson(), None)
        return Profil(adresse, robots, None, ProfilJson(), None, None, recommandation, raison, requetes=requetes)

    page: ProfilPage | None = None
    reponse: Reponse | None = None
    try:
        reponse = lire(adresse)
        page = _profil_page(reponse)
    except Exception as erreur:  # noqa: BLE001 — réseau coupé, périmètre refusé : pas de nouvel essai
        page = ProfilPage(
            None, adresse, 0, 0.0, (), "bloque", "aucune réponse", erreur=f"{type(erreur).__name__}: {erreur}"
        )
    requetes += 1

    json_page = ProfilJson()
    js: SignesJs | None = None
    if reponse is not None and reponse.statut is not None and 200 <= reponse.statut < 300:
        json_page = lire_json(reponse.html)
        js = signes_js(reponse.html)
    recommandation, raison, bloc = recommander(robots, page, json_page, js)

    refus = recommandation == "arret" or (page is not None and page.verdict in ("bloque", "limite"))
    sitemap: ProfilSitemap | None = None
    if robots.sitemaps and not refus:  # après un refus, plus aucune requête au site
        sitemap = _lire_sitemap(robots.sitemaps[0], lire)
        requetes += 1

    comparaison: Comparaison | None = None
    if lire_navigateur is not None and reponse is not None and not refus:
        debut = time.perf_counter()
        try:
            rendu = lire_navigateur(adresse)
            comparaison = comparer(reponse, rendu)
        except Exception as erreur:  # noqa: BLE001 — le navigateur est un bonus : son échec se dit, rien d'autre
            comparaison = Comparaison(
                None, 0, 0, 0, 0, 0, 0, False, "bloque", "navigateur indisponible",
                round((time.perf_counter() - debut) * 1000, 1), 0, f"{type(erreur).__name__}: {erreur}",
            )  # fmt: skip
    return Profil(adresse, robots, page, json_page, js, sitemap, recommandation, raison, bloc, comparaison, requetes)


# ═══ Écriture ═════════════════════════════════════════════════════════════════════════════════════


def _ko(octets: int) -> str:
    return f"{octets / 1024:.1f} Kio" if octets >= 1024 else f"{octets} o"


def texte(profil: Profil) -> str:
    """Le profil pour une personne."""
    lignes = [f"Profil de {profil.adresse}", ""]
    r = profil.robots
    if r.etat == "inaccessible":
        lignes.append(f"robots.txt : inaccessible (statut {r.statut or 'aucune réponse'}) : rien n'est permis")
    elif r.etat == "absent":
        lignes.append(f"robots.txt : absent (statut {r.statut}) : tout est permis")
    else:
        lignes.append(
            f"robots.txt : lu (statut {r.statut}), groupe « {r.groupe or 'aucun'} », "
            f"{'permis' if r.permis else 'INTERDIT'} pour cette adresse"
        )
    for regle in r.regles:
        lignes.append(f"  règle : {regle}")
    if r.crawl_delay is not None:
        lignes.append(f"  Crawl-delay : {r.crawl_delay:g} s")
    for adresse in r.sitemaps:
        lignes.append(f"  Sitemap : {adresse}")
    p = profil.page
    if p is not None:
        lignes += ["", "Page en HTTP :"]
        if p.erreur:
            lignes.append(f"  non lue : {p.erreur}")
        else:
            lignes.append(f"  statut {p.statut} · {_ko(p.octets)} · {p.duree_ms:g} ms")
            if p.location:
                lignes.append(f"  redirection non suivie vers {p.location}")
            lignes.append(f"  fournisseurs : {', '.join(p.fournisseurs) or 'aucun reconnu'}")
            fournisseur = f" [{p.fournisseur_verdict}]" if p.fournisseur_verdict else ""
            lignes.append(f"  verdict : {p.verdict}{fournisseur} : {p.motif}")
    if profil.js is not None:
        j = profil.js
        lignes.append(f"  JavaScript : {'écrite par JavaScript probable' if j.probable else 'rien de probant'}")
        lignes.append(f"    {j.texte_visible} caractères de texte visible, {j.scripts} script(s)")
        for signe in j.signes:
            lignes.append(f"    signe : {signe}")
    if profil.page is not None and profil.page.statut is not None and 200 <= profil.page.statut < 300:
        lignes += ["", "JSON embarqué :"]
        if not profil.json.blocs:
            lignes.append("  aucun bloc")
        for b in profil.json.blocs[:ELEMENTS_LISTES_MAX]:
            detail = f" · clés : {', '.join(b.cles)}" if b.cles else ""
            genres = f" · @type : {', '.join(b.types)}" if b.types else ""
            lignes.append(f"  {b.bloc} · {b.forme} · {b.taille} caractères{detail}{genres}")
        if len(profil.json.blocs) > ELEMENTS_LISTES_MAX:
            lignes.append(f"  … et {len(profil.json.blocs) - ELEMENTS_LISTES_MAX} autres")
        for motif in profil.json.ecartes:
            lignes.append(f"  écarté : {motif}")
    if profil.sitemap is not None:
        s = profil.sitemap
        lue = f"{s.locs} <loc>" if s.locs is not None else f"non lu ({s.erreur})"
        lignes += ["", f"Sitemap {s.adresse} : {lue}"]
    c = profil.comparaison
    if c is not None:
        lignes += ["", "Navigateur (page rendue) :"]
        if c.erreur:
            lignes.append(f"  indisponible : {c.erreur}")
        else:
            lignes += [
                f"  statut {c.statut} · {_ko(c.octets_navigateur)} (HTTP : {_ko(c.octets_http)}) · {c.duree_ms:g} ms",
                f"  texte visible : {c.texte_navigateur} caractères (HTTP : {c.texte_http})",
                f"  liens : {c.liens_navigateur} (HTTP : {c.liens_http})",
                f"  verdict : {c.verdict_navigateur} : {c.motif_navigateur}",
                f"  le contenu apparaît avec le navigateur : {'oui' if c.contenu_apparait else 'non'}",
            ]
    lignes += ["", f"Recommandation : {profil.recommandation.upper()} — {profil.raison}"]
    if profil.bloc:
        lignes.append(f'  recette : json: {{bloc: "{profil.bloc}"}}')
    lignes.append(f"({profil.requetes} requête(s) au site hors navigateur)")
    return "\n".join(lignes)


__all__ = ["Comparaison", "Profil", "chemin_et_requete", "origine", "profiler", "texte"]
