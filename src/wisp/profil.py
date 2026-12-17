"""Le profil d'un site avant de le récolter : en lecture seule et en très peu de requêtes, à quoi a-t-on affaire ?

Peu de requêtes sans navigateur : `robots.txt`, la page (plus, au plus trois fois, un 301 ou 308 qui reste sur le même
hôte, sous `robots.txt`), et un sitemap s'il est annoncé et que la page n'a pas été refusée ni mise en défi (on ne fait
que compter ses `<loc>`). Avec le navigateur, une lecture de plus (la même page, rendue), et le relevé des réponses
JSON que la page reçoit pendant son rendu (appels `fetch` et XHR du même hôte ; les autres sont comptés, pas listés).
Jamais de contournement : aucune résolution de défi, aucun nouvel essai après un refus ; si `robots.txt` interdit
l'adresse, la page n'est pas demandée. Le seul clic possible est celui que la personne demande (`cliquer`, avec le
navigateur) : un seul, sur un élément de la page elle-même, jamais sur un défi.

Ce module est de la logique pure : le réseau est injecté (`lire`, et `lire_navigateur` pour la comparaison,
`observateur` pour le relevé et le clic), de sorte que les tests tournent contre le faux site local. La recommandation
est l'une de :

- `api` : la page lit ses données par un appel JSON (l'adresse est donnée) : le plus rapide et le plus exact ;
- `http` : le contenu se lit dans la page servie en HTTP ;
- `json` : les données sont dans un bloc JSON de la page (le bloc est nommé, c'est la désignation des recettes) ;
- `navigateur` : page vide sans bloc JSON, ou page de défi ;
- `arret` : refus du site, limite de débit, redirection ou page absente, `robots.txt` qui interdit.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Protocol
from urllib.parse import urldefrag, urljoin, urlsplit

from .api_json import Releve, ReponseJson, decrire
from .blocage import Verdict, _texte_visible, juger
from .bouton import bouton_de_chargement
from .hotes import meme_site
from .infrastructure import fournisseurs_des_entetes
from .json_embarque import BlocTrouve, inventaire
from .marchands import Plateforme, compter_produits_microdonnees
from .marchands import reconnaitre as reconnaitre_plateforme
from .parcours import Reponse
from .reglages import charger
from .robots import Robots, phrase_non_lu
from .robots_lecteur import LecteurRobots
from .sentinelle import ENTETE_REFUS
from .sitemap import OCTETS_MAX, Lecture, lire_sitemap, sitemaps_annonces

AGENT = "wisp"
TAILLE_JSON_UTILE = 100  # un bloc JSON plus petit n'est pas un jeu de données (fil d'Ariane, marque, drapeau)
TEXTE_PAUVRE = 200  # texte visible sous lequel la page est une coquille si elle porte des scripts
SCRIPTS_NOMBREUX = 15
TEXTE_COQUILLE = 1_000  # une coquille de SPA avec bandeau et pied de page : moins de texte que cela...
SCRIPTS_COQUILLE = 5  # ... au moins autant de scripts...
PART_TEXTE_COQUILLE = 20  # ... et un texte qui pèse moins d'un vingtième de la page
REDIRECTIONS_INTERNES_MAX = 3  # sauts suivis vers le même site (jamais un domaine tiers)
STATUTS_DE_SAUT = (301, 302, 307, 308)  # redirections que le profil suit (l'accueil vers /fr/, /achat vers /acheter…)
# Sous ce texte visible, une page servie n'est pas recommandée en HTTP : elle se remplit sans doute par JavaScript
# (une application d'annonces, archive.org : quelques centaines de caractères, aucun signe plus net).
TEXTE_LISIBLE_MIN = 500


def peu_de_texte(js: SignesJs) -> bool:
    """Très peu de texte visible, et au moins un script de code qui peut le remplir : HTTP n'est pas recommandé. Une
    page sans script (ou dont les scripts sont des blocs de données JSON) est lue telle qu'elle est, même courte."""
    scripts = js.scripts if js.scripts_de_code is None else js.scripts_de_code
    return js.texte_visible < TEXTE_LISIBLE_MIN and scripts >= 1


ELEMENTS_LISTES_MAX = 20  # blocs listés dans la sortie

RECOMMANDATIONS = ("api", "http", "json", "navigateur", "arret")


_RACINE_VIDE = re.compile(
    r"<div\b[^>]{0,500}\bid\s*=\s*[\"'](?P<id>root|app|__next|__nuxt)[\"'][^>]{0,500}>\s*</div>", re.IGNORECASE
)
_SCRIPT = re.compile(r"<script\b", re.IGNORECASE)
_SCRIPT_DE_DONNEES = re.compile(r"<script\b[^>]{0,300}\btype\s*=\s*[\"']application/(?:ld\+)?json", re.IGNORECASE)
_LIEN = re.compile(r"<a\b[^>]{0,500}\bhref\s*=", re.IGNORECASE)


# ═══ Les morceaux du profil ═══════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class ProfilRobots:
    etat: str  # « lu », « absent » (tout permis), « non lu » (page de vérification : rien), « inaccessible »
    # (rien de permis), « ignoré » (défaut : non appliqué)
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
    # Durée de chaque étape de la lecture, en millisecondes (`goto`, `interaction`, `defis`… du moteur) : dit où
    # passe une lecture lente, sans relancer la page. Vide pour un lecteur qui ne mesure pas (HTTP, rejeu).
    etapes_ms: dict[str, float] = field(default_factory=dict)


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
    scripts_de_code: int | None = None  # les scripts qui ne sont pas un bloc de données JSON (`peu_de_texte`)


@dataclass(frozen=True)
class ProfilSitemap:
    adresse: str
    statut: int | None
    locs: int | None  # nombre de `<loc>` du premier fichier, None si non lu
    erreur: str | None = None
    forme: str | None = None  # `urlset` ou `sitemapindex`
    fichiers: int | None = None  # un index : le nombre de fichiers de sitemap qu'il annonce
    adresses: int | None = (
        None  # les adresses du fichier d'adresses lu (le premier ; pour un index, son premier enfant)
    )
    avec_lastmod: int | None = None  # dont autant portent un `lastmod`
    fichier_lu: str | None = None  # le fichier d'adresses lu (le sitemap lui-même, ou le premier enfant d'un index)
    requetes: int = 1  # requêtes faites au site pour ce sitemap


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
class ProfilApi:
    """Les réponses JSON que la page a reçues pendant son rendu (navigateur), puis après le clic demandé."""

    au_chargement: tuple[ReponseJson, ...] = ()
    autres_hotes: int = 0  # réponses JSON d'un autre hôte que la page : comptées, jamais listées
    selecteur: str | None = None  # le clic demandé (ou le bouton que le profil a trouvé seul)
    clic: str | None = None  # « fait », ou pourquoi il n'a pas eu lieu
    clic_auto: bool = False  # le bouton « voir plus » a été trouvé par le profil, pas demandé par `--cliquer`
    apres_clic: tuple[ReponseJson, ...] = ()
    autres_hotes_apres_clic: int = 0
    erreur: str | None = None
    # Charges Nuxt `_payload.json` d'une autre page (préchargées pour la navigation par Nuxt) : comptées, jamais
    # listées ni prises pour une API de la page
    charges_autres: int = 0


class Observateur(Protocol):
    """Ce que le profil demande au navigateur après le rendu : relever les réponses JSON reçues (et vider le relevé),
    et cliquer UNE fois sur un élément de la page (`ValueError` avec le motif si c'est refusé)."""

    def releve_json(self, hote: str) -> Releve: ...

    def cliquer_une_fois(self, selecteur: str) -> None: ...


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
    api: ProfilApi | None = None  # relevé des réponses JSON (avec le navigateur seulement)
    api_adresse: str | None = None  # `api` : l'adresse de l'appel qui porte les données
    api_liste: str | None = None  # `api` : le chemin de ses éléments (`results[*]`), pour `json: {bloc: reponse}`
    # Une plateforme marchande reconnue (Shopify, WooCommerce) et prouvée par sa propre API : voie directe du plan.
    plateforme: Plateforme | None = None
    microdonnees: int = 0  # des `Product` schema.org en microdonnées (`itemscope`) dans la page : leur nombre

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


# ═══ Lectures pures ═══════════════════════════════════════════════════════════════════════════════


def origine(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return f"{morceaux.scheme.lower()}://{morceaux.netloc.lower()}"


def chemin_et_requete(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return (morceaux.path or "/") + (f"?{morceaux.query}" if morceaux.query else "")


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
    # Une coquille de SPA porte souvent un bandeau et un pied de page (quelques centaines de caractères) : peu de texte,
    # des scripts, et un texte qui ne pèse presque rien dans la page.
    coquille = visible < TEXTE_COQUILLE and scripts >= SCRIPTS_COQUILLE and visible * PART_TEXTE_COQUILLE < len(html)
    if coquille and not racine and visible >= TEXTE_PAUVRE:
        signes.append(f"{visible} caractères de texte visible pour {len(html)} de page")
    probable = racine is not None or (visible < TEXTE_PAUVRE and scripts >= 1) or coquille
    de_donnees = len(_SCRIPT_DE_DONNEES.findall(html))
    return SignesJs(
        visible, scripts, racine.group("id") if racine else None, tuple(signes), probable, scripts - de_donnees
    )


def lire_json(html: str) -> ProfilJson:
    trouve = inventaire(html)
    return ProfilJson(trouve.blocs, trouve.ecartes)


def _bloc_utile(blocs: tuple[BlocTrouve, ...]) -> BlocTrouve | None:
    utiles = [b for b in blocs if b.taille >= TAILLE_JSON_UTILE]
    return max(utiles, key=lambda b: b.taille) if utiles else None


def _compter_liens(html: str) -> int:
    return len(_LIEN.findall(html))


_SIGNES_CERTIFICAT = (
    "CertificateVerifyError",
    "SSLCertVerificationError",
    "CERTIFICATE_VERIFY_FAILED",
    "SSL certificate problem",
    # Mesuré le 13/12/2026 (`curl_cffi` 0.17) : le message réel ne disait « SSL certificate problem » qu'avant ;
    # il dit maintenant « SSL certificate OpenSSL verify result » et « curl: (60) » — sans ces deux, l'explication
    # d'un certificat non vérifiable manquait, et la raison se taisait.
    "SSL certificate",
    "curl: (60)",
    "unable to get local issuer certificate",
    "self-signed certificate",
)


def explication_certificat(erreur: str | None) -> str:
    """Une phrase quand l'erreur est celle d'un certificat TLS non vérifiable, sinon rien. Deux causes distinctes, et
    le message ne tranche pas à tort : la racine du site manque **au magasin** de CA du moteur (celui du venv, ou le
    `cafile` nommé : le magasin de `curl_cffi` n'est pas celui du venv, mesuré le 13/12/2026), ou le site n'envoie
    pas son certificat intermédiaire. Wisp ne coupe jamais la vérification des certificats et ne va pas chercher
    l'intermédiaire de lui-même (ce serait une requête vers un hôte hors périmètre) : le site doit être corrigé, ou
    le magasin nommé (`--cafile`), ou une autre voie choisie."""
    if not erreur or not any(signe in erreur for signe in _SIGNES_CERTIFICAT):
        return ""
    return (
        " : le certificat TLS du site ne se vérifie pas avec le magasin de CA du moteur (chaîne incomplète : racine "
        "inconnue du magasin — celui du venv, ou le `cafile` nommé —, ou certificat intermédiaire non envoyé par le "
        "site). Wisp ne désactive jamais cette vérification : voir « Sites à certificat TLS incomplet » dans "
        "docs/recettes.md"
    )


def recommander(
    robots: ProfilRobots,
    page: ProfilPage | None,
    json_page: ProfilJson,
    js: SignesJs | None,
    resoudre_defis: bool = True,
) -> tuple[str, str, str | None]:
    """(recommandation, raison en une phrase, bloc JSON à lire s'il y en a un). Un défi recommande `navigateur`
    (le passage par Chrome est le défaut) ; avec `resoudre_defis` faux (`--defis non`), c'est un arrêt."""
    if robots.etat == "inaccessible":
        if robots.statut is None and robots.erreur:
            return (
                "arret",
                f"robots.txt non lu ({robots.erreur}){explication_certificat(robots.erreur)} : rien n'est permis",
                None,
            )
        return "arret", f"robots.txt inaccessible (statut {robots.statut}) : rien n'est permis", None
    if robots.etat == "non lu":  # une page à la place du fichier : rien n'est lu, donc rien n'est permis
        return "arret", phrase_non_lu(robots.statut), None
    if not robots.permis:
        regle = f" ({robots.regles[-1]})" if robots.regles else ""
        return "arret", f"robots.txt interdit cette adresse pour l'agent {AGENT}{regle}", None
    if page is None or page.statut is None:
        erreur = page.erreur if page else "page non lue"
        return "arret", f"aucune réponse du site ({erreur}){explication_certificat(erreur)}", None
    if 300 <= page.statut < 400:
        cible = f" vers {page.location}" if page.location else ""
        return "arret", f"redirection (statut {page.statut}){cible} : profiler l'adresse d'arrivée", None
    if page.verdict == "defi":
        if resoudre_defis:
            return "navigateur", f"page de défi ({page.motif}) : Chrome la passe (le couper : --defis non)", None
        return (
            "arret",
            f"page de défi ({page.motif}) : le passage par Chrome est coupé (--defis non) ; "
            "--defis oui le rend (c'est le réglage par défaut)",
            None,
        )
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
    if js.probable:
        return (
            "navigateur",
            f"page probablement écrite par JavaScript ({', '.join(js.signes)}) et aucun bloc JSON",
            None,
        )
    if peu_de_texte(js):
        return (
            "navigateur",
            f"très peu de texte visible en HTTP ({js.texte_visible} caractères, moins de {TEXTE_LISIBLE_MIN}) et "
            f"{js.scripts} script(s) : la page se remplit sans doute par JavaScript",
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


def _lire_robots(adresse: str, lecteur: LecteurRobots) -> tuple[ProfilRobots, Robots | None, int]:
    """Le robots.txt vu par le profil (lu par le lecteur à part, jamais par le moteur du profil), les règles qui en
    sont lues (None si le fichier n'a pas pu être demandé) et le nombre de requêtes faites au site (0 : cache)."""
    url = f"{origine(adresse)}/robots.txt"
    chemin = chemin_et_requete(adresse)
    try:
        lecture = lecteur.lire(adresse)
    except Exception as erreur:  # noqa: BLE001 — hors périmètre : robots.txt inaccessible, rien de permis
        return ProfilRobots("inaccessible", None, False, erreur=f"{type(erreur).__name__}: {erreur}"), None, 0
    requetes = 1 if lecture.source == "réseau" else 0
    if lecture.statut is None:
        return ProfilRobots("inaccessible", None, False, erreur=lecture.erreur), None, requetes
    robots = lecture.robots(lecteur.agent)
    sitemaps = sitemaps_annonces(lecture.texte, url) if robots.etat == "lu" else ()
    return (
        ProfilRobots(
            etat=robots.etat,
            statut=lecture.statut,
            permis=robots.permis(chemin),
            groupe=robots.groupe,
            regles=tuple(robots.regles_correspondantes(chemin)),
            crawl_delay=robots.crawl_delay,
            sitemaps=sitemaps,
        ),
        robots,
        requetes,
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
        etapes_ms=dict(getattr(reponse, "etapes_ms", {}) or {}),
    )


def _suivre_les_sauts_internes(
    adresse: str,
    reponse: Reponse,
    lire: Lecteur,
    regles: Robots | None,
    lecteur: LecteurRobots | None = None,
    appliquer: bool = True,
) -> tuple[Reponse, int, str | None]:
    """Suit les 301, 302, 307 et 308 qui restent sur le même site (`/achat` devient `/acheter`, l'accueil va à `/fr/`,
    le domaine nu va à son `www`), au plus `REDIRECTIONS_INTERNES_MAX` fois. Jamais vers un domaine tiers ni un suffixe
    partagé (`hotes.meme_site` ; le profil le signale : « profiler l'adresse d'arrivée »). Le saut est demandé comme
    toute page, sous les règles de `robots.txt` (déjà lu) : s'il est interdit il n'est pas demandé et la règle est
    rendue. Rend (dernière réponse, requêtes faites, règle de robots.txt qui interdit le saut ou None)."""
    hote = (urlsplit(adresse).hostname or "").lower()
    courante, faites, demandees = adresse, 0, 0
    origine_des_regles = origine(adresse)
    while faites < REDIRECTIONS_INTERNES_MAX and reponse.statut in STATUTS_DE_SAUT and reponse.location:
        cible = urldefrag(urljoin(courante, reponse.location))[0]
        morceaux = urlsplit(cible)
        if morceaux.scheme not in ("http", "https") or not meme_site(hote, morceaux.hostname or ""):
            break
        if not appliquer:  # robots.txt ignoré (le défaut) : le saut est suivi sans lire aucun fichier
            origine_des_regles = origine(cible)
        elif origine(cible) != origine_des_regles:
            # Même hôte mais autre schéma ou autre port (http vers https) : c'est le robots.txt de l'ORIGINE D'ARRIVÉE
            # qui s'applique, jamais celui du départ.
            if lecteur is None:
                break
            _, regles, lus = _lire_robots(cible, lecteur)
            demandees += lus
            origine_des_regles = origine(cible)
            if regles is not None and regles.etat == "non lu":
                return (
                    reponse,
                    faites + demandees,
                    (f"robots.txt de l'origine d'arrivée non lu (page de vérification, statut {regles.statut})"),
                )
            if regles is None or regles.etat == "inaccessible":
                return reponse, faites + demandees, "robots.txt de l'origine d'arrivée inaccessible"
        if regles is not None and not regles.permis(chemin_et_requete(cible)):
            correspondantes = regles.regles_correspondantes(chemin_et_requete(cible))
            return reponse, faites + demandees, correspondantes[-1] if correspondantes else "Disallow"
        faites += 1
        try:
            reponse = lire(cible)
        except Exception:  # noqa: BLE001 — réseau coupé, périmètre refusé : la redirection reste signalée, sans suite
            break
        courante = cible
    return reponse, faites + demandees, None


def _lire_sitemap(
    adresse: str,
    lire: Lecteur,
    lire_borne: Callable[[str, int], Reponse] | None = None,
    regles: Robots | None = None,
) -> ProfilSitemap:
    """Le sitemap annoncé : le premier fichier seulement (un index : lui, puis son premier enfant, pour mesurer la part
    des adresses qui portent un `lastmod`). Compressé ou non ; borné comme à la récolte (`sitemap.py`). Un fichier
    que robots.txt interdit n'est pas demandé (comme à la récolte) : « interdit par robots.txt »."""
    requetes = 0
    statut: int | None = None

    def lecteur(cible: str) -> Lecture:
        nonlocal requetes, statut
        if regles is not None and not regles.permis(chemin_et_requete(cible)):
            return Lecture(None, motif="interdit par robots.txt")
        requetes += 1
        try:
            reponse = lire_borne(cible, OCTETS_MAX + 1) if lire_borne is not None else lire(cible)
        except Exception as erreur:  # noqa: BLE001 — réseau coupé, périmètre refusé : un motif, pas un plantage
            return Lecture(None, motif=f"{type(erreur).__name__}: {erreur}")
        statut = statut if statut is not None else reponse.statut
        corps = reponse.corps if reponse.corps is not None else reponse.html.encode("utf-8")
        return Lecture(reponse.statut, corps, tronque=reponse.tronque)

    hote = (urlsplit(adresse).hostname or "").lower()
    lu = lire_sitemap(adresse, lecteur, {hote}, fichiers_max=2)
    premier = lu.fichiers[0]
    if premier.forme is None:
        raison = premier.motif or "illisible"
        return ProfilSitemap(adresse, statut, None, raison, requetes=requetes)
    enfants = lu.fichiers[1] if premier.forme == "sitemapindex" and len(lu.fichiers) > 1 else None
    lu_aussi = enfants if enfants is not None else premier
    erreur = None
    if enfants is not None and enfants.forme is None:
        erreur = f"premier fichier de l'index non lu ({enfants.motif})"
    elif premier.forme == "urlset" and premier.motif:
        erreur = premier.motif
    ecartees = lu.hors_hotes + lu.invalides if premier.forme == "urlset" else 0  # `<loc>` d'un autre hôte, illisibles
    return ProfilSitemap(
        adresse,
        statut,
        premier.adresses + ecartees,
        erreur,
        premier.forme,
        premier.adresses if premier.forme == "sitemapindex" else None,
        lu_aussi.adresses if lu_aussi.forme == "urlset" else None,
        lu_aussi.avec_lastmod if lu_aussi.forme == "urlset" else None,
        lu_aussi.adresse if lu_aussi.forme == "urlset" else None,
        requetes,
    )


def _part_lastmod(s: ProfilSitemap) -> str:
    """La part des adresses du fichier lu qui portent un `lastmod` (« 90 % avec lastmod »)."""
    if not s.adresses:
        return "aucune adresse"
    return f"{round(100 * (s.avec_lastmod or 0) / s.adresses)} % avec lastmod ({s.avec_lastmod} sur {s.adresses})"


def _page_de_la_charge_nuxt(adresse: str) -> str | None:
    """Le chemin de la page dont `adresse` est la charge Nuxt (`<page>/_payload.json?<build>`), ou None si ce n'est
    pas une charge `_payload.json`."""
    chemin = urlsplit(adresse).path
    if not chemin.endswith("/_payload.json"):
        return None
    return chemin[: -len("_payload.json")]  # garde le « / » de la page


def _sans_les_charges_d_une_autre_page(
    adresse: str, reponses: tuple[ReponseJson, ...]
) -> tuple[tuple[ReponseJson, ...], int]:
    """Les réponses gardées, et le nombre des charges Nuxt `_payload.json` d'une AUTRE page : Nuxt précharge la charge
    de toutes les pages du menu pour la navigation, pas les données de la page (`raison` le dit). La charge de la page
    elle-même reste : c'est ses données."""
    page = urlsplit(adresse).path.rstrip("/")
    gardees: list[ReponseJson] = []
    autres = 0
    for r in reponses:
        origine = _page_de_la_charge_nuxt(r.adresse)
        if origine is not None and origine.rstrip("/") != page:
            autres += 1
            continue
        gardees.append(r)
    return tuple(gardees), autres


def _observer(observateur: Observateur, adresse: str, comparaison: Comparaison, cliquer: str | None) -> ProfilApi:
    """Le relevé des réponses JSON de la page rendue, puis (si demandé) d'UN clic et de ce qu'il déclenche. Le clic
    n'a pas lieu si la page rendue est un défi, un refus ou une limite ; un clic refusé ou raté se dit, rien d'autre.
    Une charge Nuxt `_payload.json` d'une autre page n'est pas une API de la page : écartée et comptée."""
    hote = urlsplit(adresse).hostname or ""
    try:
        releve = observateur.releve_json(hote)
    except Exception as erreur:  # noqa: BLE001 — le relevé est un bonus : son échec se dit, le profil reste
        return ProfilApi(selecteur=cliquer, erreur=f"{type(erreur).__name__}: {erreur}")
    gardees, charges = _sans_les_charges_d_une_autre_page(adresse, releve.reponses)
    api = ProfilApi(
        au_chargement=gardees, autres_hotes=releve.autres_hotes, selecteur=cliquer, charges_autres=charges
    )
    if cliquer is None:
        return api
    return _cliquer(observateur, adresse, comparaison, api, cliquer)


def _racine_html(html: str) -> Any:
    from parsel import Selector

    return Selector(text=html).root


def _cliquer(
    observateur: Observateur, adresse: str, comparaison: Comparaison, api: ProfilApi, selecteur: str, auto: bool = False
) -> ProfilApi:
    """UN clic sur `selecteur` et le relevé de ce qu'il déclenche, ajoutés à `api`."""
    hote = urlsplit(adresse).hostname or ""
    api = replace(api, selecteur=selecteur, clic_auto=auto)
    verdict = comparaison.verdict_navigateur
    if verdict in ("defi", "bloque", "limite"):
        return replace(api, clic=f"non fait : la page rendue est {verdict} (jamais de clic sur un défi ou un refus)")
    try:
        observateur.cliquer_une_fois(selecteur)
    except Exception as erreur:  # noqa: BLE001 — sélecteur introuvable, invisible, cadre, défi : le motif est dit
        return replace(api, clic=f"non fait : {erreur}")
    try:
        apres = observateur.releve_json(hote)
    except Exception as erreur:  # noqa: BLE001
        return replace(api, clic="fait", erreur=f"{type(erreur).__name__}: {erreur}")
    gardees, charges = _sans_les_charges_d_une_autre_page(adresse, apres.reponses)
    return replace(
        api,
        clic="fait",
        apres_clic=gardees,
        autres_hotes_apres_clic=apres.autres_hotes,
        charges_autres=api.charges_autres + charges,
    )


def _pertinence(r: ReponseJson, champs: tuple[str, ...]) -> tuple[int, int, int]:
    """(champs attendus présents, nombre de champs, éléments) : l'appel le plus pertinent n'est pas le plus volumineux
    (des punaises de carte, cent éléments de trois champs, pèsent moins que vingt annonces complètes). Un champ attendu
    est présent quand une clé le contient (sans casse) : `prix` est dans `prixAnnonce`."""
    cles = [c.lower() for c in r.champs]
    presents = sum(1 for champ in champs if any(champ.lower() in c for c in cles))
    return presents, len(r.champs), r.elements or 0


def _reponse_a_donnees(api: ProfilApi | None, champs: tuple[str, ...] = ()) -> ReponseJson | None:
    """L'appel le plus pertinent parmi ceux qui portent des données : les champs attendus d'abord, puis la richesse des
    éléments, puis leur nombre ; à égalité, celui du chargement avant celui du clic."""
    if api is None:
        return None
    portent = [r for r in (*api.au_chargement, *api.apres_clic) if r.donnees]
    return max(portent, key=lambda r: _pertinence(r, champs)) if portent else None


def _json_direct(reponse: Reponse | None) -> ReponseJson | None:
    """La réponse de l'adresse donnée, si c'est du JSON qui porte des données (une liste non vide, réponse réussie)."""
    if reponse is None or reponse.statut is None or not 200 <= reponse.statut < 300:
        return None
    type_contenu = str(reponse.entetes.get("content-type", ""))
    if "json" not in type_contenu.lower() and reponse.html.lstrip()[:1] not in ("{", "["):
        return None
    decrit = decrire(reponse.adresse_finale, "GET", reponse.statut, type_contenu, reponse.html)
    return decrit if decrit.donnees and decrit.liste else None


def profiler(
    adresse: str,
    lire: Lecteur,
    lire_navigateur: Lecteur | None = None,
    observateur: Observateur | None = None,
    cliquer: str | None = None,
    lire_borne: Callable[[str, int], Reponse] | None = None,
    lecteur_robots: LecteurRobots | None = None,
    cafile: str | None = None,
    champs: tuple[str, ...] = (),
    respecter_robots: bool = False,
    resoudre_defis: bool = True,
) -> Profil:
    """Le profil de `adresse`. `lire(url)` rend une `Reponse` HTTP SANS suivre de redirection et SANS nouvel essai ;
    `lire_navigateur(url)` (facultatif) rend la page rendue par le navigateur. Les requêtes au site : robots.txt, la
    page, puis le premier sitemap annoncé : trois au plus. Le navigateur n'est lancé que si la page a été lue sans
    refus. `observateur` (avec `lire_navigateur`) relève les réponses JSON que la page a reçues pendant son rendu ;
    `cliquer` (un sélecteur) ajoute UN clic sur un élément de la page, puis le relevé de ce qu'il a déclenché. Quand
    une réponse JSON porte des données, la recommandation devient `api` (sauf `arret`) ; `champs` : les champs que la
    récolte attend (`prix`, `surface`…), pour choisir l'appel le plus pertinent."""
    # robots.txt : par le lecteur à part (client simple, cache disque), jamais par `lire` ni par le navigateur.
    lecteur = lecteur_robots or LecteurRobots(
        [urlsplit(adresse).hostname or ""], charger().hotes_autorises, agent=AGENT, cafile=cafile
    )
    robots, regles_robots, requetes = _lire_robots(adresse, lecteur)
    if not respecter_robots:  # le défaut : du fichier, seules les lignes `Sitemap:` restent ; aucune règle appliquée
        robots = replace(robots, etat="ignoré", permis=True, groupe=None, regles=(), crawl_delay=None, erreur=None)
        regles_robots = Robots(lecteur.agent, "absent", None, [], None, None)
    if robots.etat == "inaccessible" or not robots.permis:
        recommandation, raison, _ = recommander(robots, None, ProfilJson(), None)
        return Profil(adresse, robots, None, ProfilJson(), None, None, recommandation, raison, requetes=requetes)
    assert regles_robots is not None  # un robots.txt lu (`inaccessible` a rendu plus haut)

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
    if reponse is not None:
        reponse, requetes_sauts, arret_robots = _suivre_les_sauts_internes(
            adresse, reponse, lire, regles_robots, lecteur, appliquer=respecter_robots
        )
        requetes += requetes_sauts
        if requetes_sauts:
            page = _profil_page(reponse)
            if arret_robots is None and reponse.adresse_finale:
                adresse = reponse.adresse_finale
        if arret_robots is not None:
            robots = replace(robots, permis=False, regles=(arret_robots,))
            recommandation, raison, _ = recommander(robots, None, ProfilJson(), None)
            return Profil(adresse, robots, page, ProfilJson(), None, None, recommandation, raison, requetes=requetes)

    json_page = ProfilJson()
    js: SignesJs | None = None
    # Les blocs JSON d'une page de défi ou de refus ne sont pas des données.
    refusee = page is not None and page.verdict in ("defi", "bloque", "limite")
    if reponse is not None and reponse.statut is not None and 200 <= reponse.statut < 300 and not refusee:
        json_page = lire_json(reponse.html)
        js = signes_js(reponse.html)
    recommandation, raison, bloc = recommander(robots, page, json_page, js, resoudre_defis)
    plateforme: Plateforme | None = None
    if js is not None and reponse is not None and recommandation != "arret":
        # Une requête de preuve, sur signature seulement, et seulement vers une adresse que robots.txt permet.
        plateforme = reconnaitre_plateforme(
            adresse, reponse.html, lire, lambda url: regles_robots.permis(chemin_et_requete(url))
        )
        requetes += 1 if plateforme is not None else 0
    produits_micro = compter_produits_microdonnees(reponse.html) if js is not None and reponse is not None else 0

    direct = _json_direct(reponse) if recommandation != "arret" else None
    if direct is not None and page is not None and page.verdict not in ("bloque", "limite", "defi"):
        # L'adresse donnée est elle-même l'appel de données : pas de page à lire, ni de sitemap, ni de navigateur.
        forme = f"{direct.forme}, {direct.elements} éléments à {direct.liste}"
        raison = f"l'adresse répond directement du JSON ({forme}, {direct.octets} octets)"
        return Profil(
            adresse, robots, page, json_page, js, None, "api", raison, None, None, requetes,
            ProfilApi(au_chargement=(direct,)), adresse, direct.liste,
        )  # fmt: skip

    refus = recommandation == "arret" or (page is not None and page.verdict in ("bloque", "limite"))
    sitemap: ProfilSitemap | None = None
    # Après un refus ou un défi (403, 429, page de défi), plus aucune requête au site, sitemap compris.
    refuse = refus or (page is not None and (page.verdict == "defi" or (page.statut or 0) >= 400))
    if robots.sitemaps and not refuse:
        sitemap = _lire_sitemap(robots.sitemaps[0], lire, lire_borne, regles_robots)
        requetes += sitemap.requetes

    comparaison: Comparaison | None = None
    html_rendu = ""
    if lire_navigateur is not None and reponse is not None and not refus:
        debut = time.perf_counter()
        # Une page lue par HTTP sans aucun signe de protection : Chrome ne joue aucun geste de visiteur pour la seule
        # lecture du profil (près de 7 s). Au moindre signe, ou sans jugement possible, la lecture reste complète.
        regler = getattr(observateur, "regler_sans_geste", None)
        sans_geste = (
            regler is not None
            and page is not None
            and page.erreur is None
            and page.verdict == "ok"
            and not page.fournisseurs
        )
        try:
            if sans_geste and regler is not None:
                regler(True)
            try:
                rendu = lire_navigateur(adresse)
            finally:
                if sans_geste and regler is not None:
                    regler(False)
            html_rendu = rendu.html
            comparaison = comparer(reponse, rendu)
        except Exception as erreur:  # noqa: BLE001 — le navigateur est un bonus : son échec se dit, rien d'autre
            comparaison = Comparaison(
                None, 0, 0, 0, 0, 0, 0, False, "bloque", "navigateur indisponible",
                round((time.perf_counter() - debut) * 1000, 1), 0, f"{type(erreur).__name__}: {erreur}",
            )  # fmt: skip
    api: ProfilApi | None = None
    if observateur is not None and comparaison is not None and comparaison.erreur is None:
        api = _observer(observateur, adresse, comparaison, cliquer)
        if cliquer is None and _reponse_a_donnees(api, champs) is None:
            # Aucun appel de données au chargement : la suite vient peut-être d'un bouton « voir plus ». Trouvé seul
            # (texte, rôle), cliqué une fois, et on regarde ce qui arrive ; `--cliquer` garde la priorité.
            bouton = bouton_de_chargement(_racine_html(html_rendu)) if html_rendu else None
            if bouton is not None:
                api = _cliquer(observateur, adresse, comparaison, api, bouton[0], auto=True)
    porteuse = _reponse_a_donnees(api, champs)
    if porteuse is not None and recommandation != "arret":
        forme = (
            f"{porteuse.forme}, {porteuse.elements} éléments à {porteuse.liste}" if porteuse.liste else porteuse.forme
        )
        raison = f"la page lit ses données par un appel JSON : {porteuse.adresse} ({forme}, {porteuse.octets} octets)"
        return Profil(
            adresse, robots, page, json_page, js, sitemap, "api", raison, None, comparaison, requetes, api,
            porteuse.adresse, porteuse.liste, plateforme, produits_micro,
        )  # fmt: skip
    return Profil(
        adresse, robots, page, json_page, js, sitemap, recommandation, raison, bloc, comparaison, requetes, api,
        plateforme=plateforme, microdonnees=produits_micro,
    )  # fmt: skip


# ═══ Écriture ═════════════════════════════════════════════════════════════════════════════════════


def _ko(octets: int) -> str:
    return f"{octets / 1024:.1f} Kio" if octets >= 1024 else f"{octets} o"


def _ligne_reponse(r: ReponseJson) -> list[str]:
    detail = f" · clés : {', '.join(r.cles)}" if r.cles else ""
    liste = f" · {r.elements} éléments à {r.liste}" if r.elements is not None and r.liste else ""
    entete = f"  {r.methode} {r.statut} {r.type_contenu} · {_ko(r.octets)} · {r.forme}{liste}{detail}"
    lignes = [entete, f"    {r.adresse}"]
    if r.sous_domaine:
        hote = urlsplit(r.adresse).hostname or ""
        lignes.append(f"    sous-domaine du site : à déclarer dans les hôtes de la recette ({_joker_du_site(hote)})")
    return lignes


def _joker_du_site(hote: str) -> str:
    """Le joker à écrire dans `hotes:` pour atteindre `hote` : `*.` suivi de l'hôte sans son premier label."""
    return "*." + hote.partition(".")[2] if "." in hote else hote


def _lignes_reponses(titre: str, reponses: tuple[ReponseJson, ...], autres: int, vide: str) -> list[str]:
    lignes = [titre]
    if not reponses:
        lignes.append(f"  {vide}")
    for r in reponses[:ELEMENTS_LISTES_MAX]:
        lignes += _ligne_reponse(r)
    if len(reponses) > ELEMENTS_LISTES_MAX:
        lignes.append(f"  … et {len(reponses) - ELEMENTS_LISTES_MAX} autres")
    if autres:
        lignes.append(f"  {autres} réponse(s) JSON d'un autre hôte : comptée(s), non listée(s)")
    return lignes


def _lignes_api(api: ProfilApi) -> list[str]:
    lignes = [""]
    if api.erreur:
        lignes.append(f"Réponses JSON de la page : relevé en erreur ({api.erreur})")
    lignes += _lignes_reponses(
        "Réponses JSON de la page (appels fetch et XHR du même hôte, au chargement) :",
        api.au_chargement,
        api.autres_hotes,
        "aucune : la page ne fait aucun appel JSON au chargement",
    )
    if api.charges_autres:
        lignes.append(
            f"  {api.charges_autres} charge(s) Nuxt `_payload.json` d'une autre page (préchargées pour la "
            "navigation) : écartée(s), pas une API de la page"
        )
    if api.selecteur is not None:
        qui = "Bouton « voir plus » trouvé seul" if api.clic_auto else "Clic demandé"
        lignes.append(f"{qui} sur « {api.selecteur} » : {api.clic or 'non fait'}")
        if api.clic == "fait":
            lignes += _lignes_reponses(
                "Réponses JSON après le clic :", api.apres_clic, api.autres_hotes_apres_clic, "aucune après le clic"
            )
    return lignes


def texte(profil: Profil) -> str:
    """Le profil pour une personne."""
    lignes = [f"Profil de {profil.adresse}", ""]
    r = profil.robots
    if r.etat == "inaccessible":
        cause = f" ({r.erreur}){explication_certificat(r.erreur)}" if r.statut is None and r.erreur else ""
        lignes.append(f"robots.txt : inaccessible (statut {r.statut or 'aucune réponse'}){cause} : rien n'est permis")
    elif r.etat == "ignoré":
        lignes.append("robots.txt : ignoré (sans `--robots`) : aucune règle ni Crawl-delay appliqué")
    elif r.etat == "absent":
        lignes.append(f"robots.txt : absent (statut {r.statut}) : tout est permis")
    elif r.etat == "non lu":
        lignes.append(f"robots.txt : non lu (statut {r.statut}), une page à la place du fichier : rien n'est permis")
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
            lignes.append(f"  non lue : {p.erreur}{explication_certificat(p.erreur)}")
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
        if profil.microdonnees:
            lignes.append(f"  microdata · {profil.microdonnees} Product schema.org (itemscope)")
        if profil.plateforme is not None:
            lignes += ["", f"Plateforme marchande : {profil.plateforme.titre()}", f"  {profil.plateforme.preuve}"]
            lignes.append(f"  API des produits : {profil.plateforme.adresse}")
        for motif in profil.json.ecartes:
            lignes.append(f"  écarté : {motif}")
    if profil.sitemap is not None:
        s = profil.sitemap
        if s.locs is None:
            lue = f"non lu ({s.erreur})"
        elif s.forme == "sitemapindex":
            lue = f"index de {s.fichiers} fichier(s)"
            if s.adresses is not None:
                lue += f" ; premier fichier {s.fichier_lu} : {s.adresses} adresse(s), {_part_lastmod(s)}"
            elif s.erreur:
                lue += f" ; {s.erreur}"
        else:
            lue = f"{s.locs} <loc>, {_part_lastmod(s)}" + (f" ; {s.erreur}" if s.erreur else "")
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
    if profil.api is not None:
        lignes += _lignes_api(profil.api)
    lignes += ["", f"Recommandation : {profil.recommandation.upper()} — {profil.raison}"]
    if profil.bloc:
        lignes.append(f'  recette : json: {{bloc: "{profil.bloc}"}}')
    if profil.api_adresse:
        elements = f', elements: "{profil.api_liste}"' if profil.api_liste else ""
        lignes.append(f"  recette : un type de page `reponse: json`, adresse {profil.api_adresse}")
        hote_api = urlsplit(profil.api_adresse).hostname or ""
        if profil.api is not None and any(
            r.sous_domaine and r.adresse == profil.api_adresse
            for r in (*profil.api.au_chargement, *profil.api.apres_clic)
        ):
            lignes.append(
                f"            hôtes : ajouter {_joker_du_site(hote_api)} (sous-domaine du site, jamais suivi sans cela)"
            )
        lignes.append(f'            enregistrements : json: {{bloc: "reponse"{elements}}}')
    lignes.append(f"({profil.requetes} requête(s) au site hors navigateur)")
    return "\n".join(lignes)


__all__ = ["Comparaison", "Profil", "chemin_et_requete", "origine", "profiler", "texte"]
