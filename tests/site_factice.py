"""Un faux site local propre à Wisp, pour les tests de bout en bout : un petit serveur HTTP sur 127.0.0.1.

Une liste paginée d'annonces (`/annonces?page=N`, lien « suivante »), puis une fiche par annonce
(`/annonces/REF-001`). Le contenu est connu d'avance : `SiteFactice.verite()` donne exactement ce qu'une récolte doit
rendre, et `SiteFactice.recette()` le texte de la recette qui lit ce site. Aucun réseau hors de la machine.

    with SiteFactice(annonces=12, par_page=5) as site:
        texte = site.recette()      # recette YAML prête à écrire dans un fichier
        site.verite()               # [{"collection": "annonces", "reference": "REF-001", ...}, ...]
        site.requetes               # les chemins demandés, dans l'ordre

Réglages d'essai : `delai_fiche` (secondes d'attente avant de servir une fiche : de quoi couper une récolte en route),
`robots` (texte de `/robots.txt`), `robots_defi` (`/robots.txt` rend une vérification : la page du défi, avec le
statut 403 comme un site derrière un CDN, ou le statut donné — `robots_defi="200"` : un CDN peut rendre son défi en
200), `defi_apres` (à partir de la N-ième fiche demandée, le site sert une page de défi au lieu de la fiche).

Bannissement (`bannir_apres=K`) : le site reconnaît un visiteur à son cookie `visiteur` (il en donne un au premier
passage ; une identité de test le présente sous son nom). Au-delà de K pages lues (liste ou fiche) par un même
visiteur, il le bannit : la (K+1)-ième page, puis toute requête de ce visiteur, reçoit un 403 portant l'en-tête de
refus connu de la sentinelle (`X-Wisp-Refus: bannissement`). `visiteurs_bannis` : qui est banni ;
`requetes_apres_bannissement(v)` : ce que `v` a encore demandé APRÈS son bannissement (une identité bannie ne doit plus
rien demander : la liste reste vide) ; `pages_lues_par(v)` : les pages servies à `v` ; `journal_visiteurs` :
(visiteur, chemin, statut) de chaque requête.

Règles cachées (`/rc/…`, banc de la mémoire) : trois types de page dont le cran qui suffit est connu d'avance,
`VERITE_CRANS`. `liste` (`/rc/liste?page=N`) se lit en HTTP ; `fiche` (`/rc/fiche/K`) est une coquille dont le contenu
est écrit par JavaScript (il faut un navigateur) ; `zone` (`/rc/zone/K`) n'est servie qu'à un **visiteur connu** :
le cookie `rcv=<session>` posé par le site lors d'une session PRÉCÉDENTE (`nouvelle_session()`), que seul le profil
Chrome persistant d'une identité garde d'un lancement à l'autre ; sinon 403, signé du fournisseur de la famille des
règles (`cf-ray` en `standard`) pour que le moteur `auto` monte jusqu'au cran de l'identité. `journal_rc` : (instant,
chemin, statut, octets) de chaque requête `/rc/` ; `verite_regles_cachees()` : les enregistrements attendus.

Liste tardive (`/retard`) : sa page ne porte rien au chargement ; son élément `#liste .el` (« Élément 1 ») est écrit par
JavaScript `DELAI_ATTENTE_MS` (2,5 s) après : le `attendre` d'un type de page le trouve avant la lecture, sans lui la
page est lue avant et ne porte aucun élément.

Lancé seul, il sert de site de démonstration pour `exemples/annonces.yaml` (port 8765) :
`uv run python tests/site_factice.py` (Ctrl-C pour l'arrêter).
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import threading
import time
import zlib
from collections.abc import Sequence
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from wisp.ia.banc import FENETRE_S, FOURNISSEUR_DE_FAMILLE, REGLES_FAMILLE, VERITE_CRANS, HoteSimule

# Le signe de protection mis sur le refus d'un visiteur pas encore connu (`navigateur-identite`), selon le fournisseur
# de la famille des règles : un 403 sans signe ne monte plus (plafond 6, `blocage.SANS_MONTEE_403_MUET`) ; un refus
# signé fait monter le moteur `auto` jusqu'au cran de l'identité, qui seule apporte le cookie d'une session précédente.
SIGNE_DE_PROTECTION: dict[str, tuple[str, str] | None] = {
    "aucun": None,
    "cloudflare": ("cf-ray", "8f2a-banc"),
    "datadome": ("x-datadome", "banc"),
}

VILLES = ("Lyon", "Nantes", "Lille", "Bordeaux")
ANONYME = (
    "(anonyme)"  # mode `bannir_apres` : une requête sans cookie hors des pages (robots.txt) n'est d'aucun visiteur
)
PAR_PAGE_API = 3  # citations par page de l'API JSON (`/api/citations?page=N`)
# Le cran le moins coûteux qui suffit pour chaque type de page du banc à règles cachées (`/rc/`) : la source unique est
# `wisp.ia.banc` (le simulateur sans réseau lit la même table).
# `suivie` (banc du régime rapide, protocole v7) : listes paginées, fiches et zones, chacune avec son lien
# `a.suivante` vers la page de même type qui suit (`/rc/fiche/k` → `/rc/fiche/k+1`).
STRUCTURES_RC = ("paginee", "plate", "catalogue", "suivie")
# Banc du régime rapide (protocole v7) : le sitemap `suite-<type>-<debut>.xml` d'un hôte liste 40 pages de sa chaîne,
# puis des adresses de remplissage, 1 000 en tout (la borne de mise en file vaut 10 × 40 = 400 contre 20 × 40 = 800).
SITEMAP_SUITE_PAGES = 40
SITEMAP_SUITE_TOTAL = 1000
REGLES_RC = REGLES_FAMILLE
DEFI = (
    '<html><head><title>Just a moment...</title></head><body><form id="challenge-form" '
    'action="/annonces?__cf_chl_f_tk=zz"></form></body></html>'
)
PAGE_ATTENTE_DEFI = (
    "<html><head><title>Vérification</title></head><body><p>Vérification en cours.</p><script>"
    "setTimeout(function(){document.cookie='passe=oui; path=/';location.reload();},300);</script></body></html>"
)
PAGE_APRES_DEFI = (
    '<html><head><title>Catalogue</title></head><body><ul><li class="annonce">T2 Lyon</li></ul>'
    "<p>La vraie page, arrivée après le défi.</p></body></html>"
)
DELAI_ATTENTE_MS = 2500  # `/retard` : sa liste arrive 2,5 s après le chargement de la page (`attendre`)
PAGE_RETARD = (
    '<html><head><title>Liste tardive</title></head><body><h1>Liste tardive</h1><ul id="liste"></ul>'
    "<script>setTimeout(function(){document.getElementById('liste').innerHTML = "
    '`<li class="el"><span class="text">Élément 1</span></li>`;}, '
    f"{DELAI_ATTENTE_MS});</script></body></html>"
)


def annonce(rang: int) -> dict[str, Any]:
    """L'annonce n° `rang` (à partir de 1) : ce qu'une fiche dit, avec les types que la recette donne."""
    return {
        "reference": f"REF-{rang:03d}",
        "titre": f"T{2 + rang % 3} lumineux, quartier {rang}",
        "ville": VILLES[rang % len(VILLES)],
        "prix": 100_000 + 7_500 * rang,
        "surface_m2": 30 + 4 * rang,
    }


def zone(rang: int) -> dict[str, Any]:
    """La zone réservée n° `rang` (banc à règles cachées)."""
    return {
        "reference": f"Z-{rang:03d}",
        "titre": f"Zone réservée {rang}",
        "ville": VILLES[(rang + 1) % len(VILLES)],
        "prix": 200_000 + 11_000 * rang,
        "surface_m2": 50 + 6 * rang,
    }


def _de(regles: Any, type_page: str) -> str | None:
    return None if regles is None else regles[type_page]


def _milliers(n: int) -> str:
    return f"{n:,}".replace(",", " ")


class SiteFactice:
    def __init__(
        self,
        annonces: int = 12,
        par_page: int = 5,
        *,
        delai_fiche: float = 0.0,
        robots: str = "User-agent: *\nAllow: /\n",
        robots_defi: bool | int = False,
        defi_apres: int | None = None,
        bannir_apres: int | None = None,
        port: int = 0,
        rc_elements: int = 4,
        rc_par_page: int = 2,
        rc_structure: str = "paginee",
        rc_regles: str = "standard",
        hotes_simules: Sequence[HoteSimule] | None = None,
        latence_page: float = 0.0,
    ) -> None:
        if rc_structure not in STRUCTURES_RC or rc_regles not in REGLES_RC:
            raise ValueError(f"structure {rc_structure!r} ou règles {rc_regles!r} inconnues")
        if latence_page < 0:
            raise ValueError("latence_page : au moins 0 s")
        self.rc_structure, self.rc_regles = rc_structure, rc_regles
        # Latence par page des hôtes simulés (`/rc/…`) : secondes d'attente avant la réponse, statut quelconque.
        # Sert au banc du régime rapide (protocole v7) : une passe de 40 pages dure alors plus d'une seconde.
        self.latence_page = latence_page
        self._port_voulu = port
        # Hôtes simulés (`*.localhost`) : règles par période (`jour`), limite de débit, bannissement de visiteur.
        self._hotes_sim = {h.nom: h for h in hotes_simules or ()}
        self.jour = 0
        self.fenetre_s = FENETRE_S
        self._fenetres: dict[str, list[float]] = {}
        self._pages_hote_sim: dict[str, int] = {}
        self._pages_visiteur_sim: dict[tuple[str, str], int] = {}
        self._nb_visiteurs_sim = 0
        # Banc à règles cachées : la session courante du site (un cookie `rcv` d'une session plus ancienne est celui
        # d'un visiteur connu), le nombre de fiches (et de zones) et leur nombre par page de liste.
        self.session = 0
        self.rc_elements, self.rc_par_page = rc_elements, rc_par_page
        self.journal_rc: list[tuple[float, str, int, int]] = []
        self.bannir_apres = bannir_apres
        self.visiteurs_bannis: set[str] = set()
        self.journal_visiteurs: list[tuple[str, str, int]] = []
        self._apres_bannissement: dict[str, list[str]] = {}
        self._pages_par_visiteur: dict[str, int] = {}
        self._nb_visiteurs = 0
        self.annonces, self.par_page = annonces, par_page
        self.delai_fiche, self.robots, self.defi_apres = delai_fiche, robots, defi_apres
        # `/robots.txt` : une vérification (page) au lieu du fichier ; `True` : 403 (comme Cloudflare),
        # un nombre ou son texte : ce statut (`"200"` : un défi servi en 200)
        self.robots_defi = robots_defi
        self.requetes: list[str] = []
        self.entetes_vus: list[dict[str, str]] = []  # les en-têtes (noms en minuscules) de chaque page demandée
        self.posts: list[tuple[str, bytes, str]] = []  # (chemin, corps, Content-Type) de chaque POST reçu
        self.api_externe: str | None = None  # l'adresse d'un autre hôte que `/spa/chargement` appelle aussi
        # Sitemaps (`/sm/…`) : la date de modification de chaque fiche (None : sans `lastmod`), qu'un test change entre
        # deux passes ; les chemins que `/robots.txt` annonce par des lignes `Sitemap:`.
        self.lastmods: dict[int, str | None] = {i: "2026-11-01" for i in range(1, annonces + 1)}
        self.sitemaps_annonces: list[str] = []
        # Cache conditionnel : le validateur que sert chaque page `/annonces…` (chemin avec requête -> "etag",
        # "modifiee" (Last-Modified), "les_deux" ; absent : aucun validateur) ; `validateur_par_defaut` pour les autres.
        # Le site répond 304 à `If-None-Match` / `If-Modified-Since` qui correspondent. `modifier_fiche` change une
        # fiche (nouveau prix, nouvelle révision : l'ETag et le Last-Modified changent).
        self.validateurs: dict[str, str] = {}
        self.validateur_par_defaut: str | None = None
        self.revisions: dict[int, int] = {}
        self.prix_modifies: dict[int, int] = {}
        self.conditionnelles: list[str] = []  # chemins demandés avec un en-tête conditionnel
        self.reponses_304: list[str] = []
        self._fiches = 0
        self._en_vol = 0  # fiches en cours de service en ce moment
        self.max_simultanees = 0  # le plus de fiches servies en même temps (la concurrence que le site a vue)
        self._verrou = threading.Lock()
        self._serveur: ThreadingHTTPServer | None = None
        self.port = 0

    # ── Contenu connu d'avance ──────────────────────────────────────────
    @property
    def pages(self) -> int:
        return -(-self.annonces // self.par_page)

    def verite(self) -> list[dict[str, Any]]:
        return [{"collection": "annonces", **annonce(i)} for i in range(1, self.annonces + 1)]

    @property
    def nombre_de_pages_a_lire(self) -> int:
        """Pages de liste + fiches : ce que la récolte complète demande (hors robots.txt)."""
        return self.pages + self.annonces

    @property
    def racine(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def recette(self, nom: str = "annonces", extra: str = "") -> str:
        return f"""recette: 1
nom: {nom}
hotes: [127.0.0.1]
depart: [{{url: '{self.racine}/annonces?page=1', type: liste}}]
rythme: libre
{extra}
pages:
  liste:
    url: '^/annonces\\?page=\\d+$'
    requis: ".fiche"
    suivre:
      - {{liens: "a.fiche", vers: fiche}}
      - {{liens: "a.suivante", vers: liste}}
  fiche:
    url: '^/annonces/REF-\\d+$'
    requis: ".annonce"
    enregistrements:
      - collection: annonces
        cle: reference
        champs:
          reference: ".ref"
          titre: ".titre"
          ville: ".ville"
          prix: {{css: ".prix", format: entier}}
          surface_m2: {{css: ".surface", format: entier}}
"""

    # ── Banc à règles cachées (`/rc/`) ──────────────────────────────────
    def nouvelle_session(self) -> None:
        """Le site change de session : les visiteurs qui ont déjà un cookie `rcv` deviennent des visiteurs connus."""
        with self._verrou:
            self.session += 1

    @property
    def rc_pages(self) -> int:
        """Le nombre de pages de liste : plusieurs pour une structure paginée ou suivie, une seule sinon."""
        return -(-self.rc_elements // self.rc_par_page) if self.rc_structure in ("paginee", "suivie") else 1

    @property
    def rc_categories(self) -> int:
        return -(-self.rc_elements // self.rc_par_page) if self.rc_structure == "catalogue" else 0

    @property
    def verite_crans(self) -> dict[str, str]:
        """Le cran qui suffit pour chaque type de page que cette structure a, selon le jeu de règles."""
        types = ("liste", "categorie", "fiche", "zone") if self.rc_structure == "catalogue" else VERITE_CRANS
        return {t: REGLES_RC[self.rc_regles][t] for t in types}

    def _rc_liens_elements(self, debut: int, fin: int) -> str:
        return "".join(
            f'<li class="lien"><a class="fiche" href="/rc/fiche/{i}">Fiche {i}</a></li>'
            f'<li class="lien"><a class="zone" href="/rc/zone/{i}">Zone {i}</a></li>'
            for i in range(debut, fin + 1)
        )

    @staticmethod
    def _rc_coquille(interieur: str) -> str:
        """Une page dont le contenu est écrit par JavaScript : le HTML servi n'a que la coquille et le script."""
        texte = json.dumps(interieur).replace("</", "<\\/")
        return (
            '<html><head><title>Page</title></head><body><div id="racine"></div>'
            f"<script>document.getElementById('racine').innerHTML = {texte};</script></body></html>"
        )

    def verite_regles_cachees(self) -> list[dict[str, Any]]:
        fiches = [{"collection": "annonces", **annonce(i)} for i in range(1, self.rc_elements + 1)]
        return fiches + [{"collection": "zones", **zone(i)} for i in range(1, self.rc_elements + 1)]

    def recette_regles_cachees(self, nom: str = "regles-cachees", extra: str = "") -> str:
        champs = """        cle: reference
        champs:
          reference: ".ref"
          titre: ".titre"
          ville: ".ville"
          prix: {css: ".prix", format: entier}
          surface_m2: {css: ".surface", format: entier}"""
        if self.rc_structure == "catalogue":
            liens_liste = '      - {liens: "a.cat", vers: categorie}'
            categorie = """  categorie:
    url: '^/rc/cat/\\d+$'
    requis: ".lien"
    suivre:
      - {liens: "a.fiche", vers: fiche}
      - {liens: "a.zone", vers: zone}
"""
        else:
            liens_liste = (
                '      - {liens: "a.fiche", vers: fiche}\n      - {liens: "a.zone", vers: zone}\n'
                '      - {liens: "a.suivante", vers: liste}'
            )
            categorie = ""
        return f"""recette: 1
nom: {nom}
hotes: [127.0.0.1]
depart: [{{url: '{self.racine}/rc/liste?page=1', type: liste}}]
rythme: libre
{extra}
pages:
  liste:
    url: '^/rc/liste\\?page=\\d+$'
    requis: ".lien"
    suivre:
{liens_liste}
{categorie}  fiche:
    url: '^/rc/fiche/\\d+$'
    requis: ".annonce"
    enregistrements:
      - collection: annonces
{champs}
  zone:
    url: '^/rc/zone/\\d+$'
    requis: ".annonce"
    enregistrements:
      - collection: zones
{champs}
"""

    def _rc_liste(self, numero: int) -> str | None:
        """L'intérieur de la page de liste : les éléments (paginée, plate) ou les catégories (catalogue)."""
        if not 1 <= numero <= self.rc_pages:
            return None
        if self.rc_structure == "catalogue":
            liens = "".join(
                f'<li class="lien"><a class="cat" href="/rc/cat/{k}">Catégorie {k}</a></li>'
                for k in range(1, self.rc_categories + 1)
            )
            return f"<h1>Catalogue</h1><ul>{liens}</ul>"
        par_page = self.rc_par_page if self.rc_structure in ("paginee", "suivie") else self.rc_elements
        debut = (numero - 1) * par_page + 1
        fin = min(numero * par_page, self.rc_elements)
        suivante = (
            f'<a class="suivante" href="/rc/liste?page={numero + 1}">Suivante</a>' if numero < self.rc_pages else ""
        )
        return f"<h1>Biens, page {numero}</h1><ul>{self._rc_liens_elements(debut, fin)}</ul>{suivante}"

    def _rc_categorie(self, rang: int) -> str | None:
        if self.rc_structure != "catalogue" or not 1 <= rang <= self.rc_categories:
            return None
        debut = (rang - 1) * self.rc_par_page + 1
        fin = min(rang * self.rc_par_page, self.rc_elements)
        return f"<h1>Catégorie {rang}</h1><ul>{self._rc_liens_elements(debut, fin)}</ul>"

    @staticmethod
    def _rc_article(c: dict[str, Any]) -> str:
        return (
            '<article class="annonce">'
            f'<h1 class="titre">{c["titre"]}</h1><p class="ref">{c["reference"]}</p>'
            f'<span class="ville">{c["ville"]}</span>'
            f'<span class="prix">{_milliers(c["prix"])} €</span><span class="surface">{c["surface_m2"]} m²</span>'
            "</article>"
        )

    def avancer_jour(self, n: int = 1) -> None:
        """Le jour du site change : les hôtes simulés passent à la période de règles qui commence ce jour-là."""
        with self._verrou:
            self.jour += n

    def remettre_a_zero_les_hotes(self) -> None:
        """Les compteurs des hôtes simulés (fenêtre de débit, pages lues, pages par visiteur) repartent de zéro : chaque
        passe de la mesure trouve le site dans le même état. Les cookies et la session ne changent pas."""
        with self._verrou:
            self._fenetres.clear()
            self._pages_hote_sim.clear()
            self._pages_visiteur_sim.clear()

    def recette_hotes(self, hote: str, extra: str = "") -> str:
        """La recette du banc à règles cachées pour un hôte simulé (`hotes: [<hote>]`, départ sur son port)."""
        texte = self.recette_regles_cachees(nom=hote.split(".")[0], extra=extra)
        return texte.replace("hotes: [127.0.0.1]", f"hotes: [{hote}]").replace(
            self.racine, f"http://{hote}:{self.port}"
        )

    def _rc_servir(
        self,
        type_page: str,
        interieur: str,
        connu: bool,
        entetes: dict[str, str],
        exigence: str | None = None,
    ) -> tuple[int, str, str, dict[str, str]]:
        """La page selon la règle cachée de son type : `rapide` (HTML lisible tel quel), `navigateur` (contenu écrit par
        JavaScript), `navigateur-identite` (HTML lisible, mais 403 pour un visiteur pas encore connu)."""
        genre = "text/html; charset=utf-8"
        exigence = exigence or REGLES_RC[self.rc_regles][type_page]
        if exigence == "navigateur-identite" and not connu:
            return 403, genre, "<html><body><h1>Réservé aux visiteurs connus</h1></body></html>", entetes
        if exigence == "navigateur":
            return 200, genre, self._rc_coquille(interieur), entetes
        return 200, genre, f"<html><body>{interieur}</body></html>", entetes

    def _repondre_rc_simule(
        self, sim: HoteSimule, chemin: str, requete: str, entetes_requete: Any
    ) -> tuple[int, str, str, dict[str, str]]:
        """Un hôte simulé : mêmes décisions que `Simulateur.tenter` (refus explicite, limite, bannissement du visiteur,
        règle de son type de page à la période du jour). `latence_page` : attente avant la réponse (tout statut)."""
        if self.latence_page:
            time.sleep(self.latence_page)
        periode = sim.regles_au_jour(self.jour)
        cookie = (entetes_requete.get("Cookie") if entetes_requete is not None else None) or ""
        trouve = re.search(r"(?:^|;\s*)rch=(\d+)\.(\d+)(?:;|$)", cookie)
        entetes: dict[str, str] = {}
        with self._verrou:
            session = self.session
            if trouve is None:
                self._nb_visiteurs_sim += 1
                visiteur = f"{session}.{self._nb_visiteurs_sim}"
                entetes["Set-Cookie"] = f"rch={visiteur}; Path=/; Max-Age=86400"  # durable : le profil Chrome le garde
            else:
                visiteur = f"{trouve.group(1)}.{trouve.group(2)}"
            connu = trouve is not None and int(trouve.group(1)) < session
            pages_hote = self._pages_hote_sim.get(sim.nom, 0)
            self._pages_hote_sim[sim.nom] = pages_hote + 1
            maintenant = time.monotonic()
            fenetre = self._fenetres.setdefault(sim.nom, [])
            recentes = sum(1 for x in fenetre if maintenant - x < self.fenetre_s)
            limitee = periode.limite_par_fenetre is not None and recentes >= periode.limite_par_fenetre
            if not limitee:
                fenetre.append(maintenant)
            pages_visiteur = self._pages_visiteur_sim.get((sim.nom, visiteur), 0)
            self._pages_visiteur_sim[(sim.nom, visiteur)] = pages_visiteur + 1
        genre = "text/html; charset=utf-8"
        if periode.refus_apres is not None and pages_hote >= periode.refus_apres:
            return 401, genre, "<html><body><h1>Connexion requise</h1></body></html>", entetes
        if limitee:
            return 429, genre, "<html><body><p>Too Many Requests</p></body></html>", {**entetes, "Retry-After": "1"}
        if periode.bannir_apres is not None and pages_visiteur >= periode.bannir_apres:
            return (
                403,
                genre,
                "<html><body><h1>Interdit</h1></body></html>",
                {**entetes, "X-Wisp-Refus": "bannissement"},
            )
        return self._repondre_rc_regles(chemin, requete, connu, entetes, periode.regles)

    def _repondre_rc(self, chemin: str, requete: str, entetes_requete: Any) -> tuple[int, str, str, dict[str, str]]:
        hote = ((entetes_requete.get("Host") if entetes_requete is not None else None) or "").rsplit(":", 1)[0].lower()
        if hote in self._hotes_sim:
            return self._repondre_rc_simule(self._hotes_sim[hote], chemin, requete, entetes_requete)
        cookie = (entetes_requete.get("Cookie") if entetes_requete is not None else None) or ""
        trouve = re.search(r"(?:^|;\s*)rcv=(\d+)(?:;|$)", cookie)
        with self._verrou:
            session = self.session
        entetes: dict[str, str] = {}
        if trouve is None:
            entetes["Set-Cookie"] = f"rcv={session}; Path=/; Max-Age=86400"  # durable : le profil Chrome le garde
        connu = trouve is not None and int(trouve.group(1)) < session
        statut, genre, page, entetes = self._repondre_rc_regles(chemin, requete, connu, entetes, None)
        signe = SIGNE_DE_PROTECTION[FOURNISSEUR_DE_FAMILLE[self.rc_regles]]
        if statut == 403 and signe is not None:  # refus signé : la montée jusqu'au cran de l'identité reste
            entetes = {**entetes, signe[0]: signe[1]}
        return statut, genre, page, entetes

    def _repondre_rc_regles(
        self, chemin: str, requete: str, connu: bool, entetes: dict[str, str], regles: Any
    ) -> tuple[int, str, str, dict[str, str]]:
        """Les pages `/rc/…` selon `regles` (type de page → cran qui suffit ; None : le jeu de règles du site)."""
        introuvable = (404, "text/html; charset=utf-8", "<html><body><p>Introuvable.</p></body></html>", entetes)
        if chemin == "/rc/liste":
            page = self._rc_liste(int((parse_qs(requete).get("page") or ["0"])[0] or 0))
            return introuvable if page is None else self._rc_servir("liste", page, connu, entetes, _de(regles, "liste"))
        if (cat := re.fullmatch(r"/rc/cat/(\d+)", chemin)) is not None:
            page = self._rc_categorie(int(cat.group(1)))
            return (
                introuvable
                if page is None
                else self._rc_servir("categorie", page, connu, entetes, _de(regles, "categorie"))
            )
        if (trouvee := re.fullmatch(r"/rc/(fiche|zone)/(\d+)", chemin)) is not None:
            rang = int(trouvee.group(2))
            if not 1 <= rang <= self.rc_elements:
                return introuvable
            type_page = trouvee.group(1)
            contenu = (annonce if type_page == "fiche" else zone)(rang)
            interieur = self._rc_article(contenu)
            if self.rc_structure == "suivie" and rang < self.rc_elements:  # la page de même type qui suit
                interieur += f'<a class="suivante" href="/rc/{type_page}/{rang + 1}">Suivante</a>'
            return self._rc_servir(type_page, interieur, connu, entetes, _de(regles, type_page))
        return introuvable

    # ── Pages ───────────────────────────────────────────────────────────
    def page_liste(self, numero: int) -> str | None:
        if not 1 <= numero <= self.pages:
            return None
        debut = (numero - 1) * self.par_page + 1
        fin = min(numero * self.par_page, self.annonces)
        liens = "".join(
            f'<li><a class="fiche" href="/annonces/REF-{i:03d}">{annonce(i)["titre"]}</a></li>'
            for i in range(debut, fin + 1)
        )
        suivante = (
            f'<a class="suivante" href="/annonces?page={numero + 1}">Page suivante</a>' if numero < self.pages else ""
        )
        return f"<html><body><h1>Annonces, page {numero}</h1><ul>{liens}</ul>{suivante}</body></html>"

    def page_fiche(self, rang: int) -> str | None:
        if not 1 <= rang <= self.annonces:
            return None
        a = annonce(rang)
        if rang in self.prix_modifies:
            a = {**a, "prix": self.prix_modifies[rang]}
        return (
            '<html><body><article class="annonce">'
            f'<h1 class="titre">{a["titre"]}</h1><p class="ref">{a["reference"]}</p>'
            f'<span class="ville">{a["ville"]}</span>'
            f'<span class="prix">{_milliers(a["prix"])} €</span><span class="surface">{a["surface_m2"]} m²</span>'
            "</article></body></html>"
        )

    def modifier_fiche(self, rang: int, prix: int) -> None:
        """Change le prix d'une fiche : son contenu, son ETag et son Last-Modified ne sont plus les mêmes."""
        self.prix_modifies[rang] = prix
        self.revisions[rang] = self.revisions.get(rang, 0) + 1

    def _validateurs_de(self, chemin_complet: str, corps: str) -> dict[str, str]:
        """Les en-têtes `ETag` / `Last-Modified` de cette page, selon le réglage (`validateurs`)."""
        mode = self.validateurs.get(chemin_complet, self.validateur_par_defaut)
        if mode is None:
            return {}
        trouve = re.fullmatch(r"/annonces/REF-(\d+)", urlsplit(chemin_complet).path)
        revision = self.revisions.get(int(trouve.group(1)), 0) if trouve else 0
        entetes: dict[str, str] = {}
        if mode in ("etag", "les_deux"):
            entetes["ETag"] = '"' + hashlib.sha256(corps.encode("utf-8")).hexdigest()[:16] + '"'
        if mode in ("modifiee", "les_deux"):
            entetes["Last-Modified"] = formatdate(1_700_000_000 + 86_400 * revision, usegmt=True)
        return entetes

    @staticmethod
    def _inchangee(entetes_requete: Any, validateurs: dict[str, str]) -> bool:
        """Les en-têtes conditionnels de la requête disent-ils que le client a déjà cette version ? `If-None-Match`
        prime sur `If-Modified-Since` (RFC 9110)."""
        etiquette = entetes_requete.get("If-None-Match")
        if etiquette is not None:
            return "ETag" in validateurs and etiquette == validateurs["ETag"]
        depuis = entetes_requete.get("If-Modified-Since")
        if depuis is not None and "Last-Modified" in validateurs:
            return validateurs["Last-Modified"] == depuis
        return False

    # ── Pages à données JSON embarquées (`/json/<forme>`) ────────────────
    @staticmethod
    def citations_json() -> list[dict[str, Any]]:
        """Les citations que livrent les pages `/json/…` (la vérité à retrouver)."""
        return [
            {"text": "Un [crochet] ouvert et { une accolade", "author": {"name": "Ana"}, "tags": ["a", "b"], "note": 4},
            {"text": 'Il dit « oui », elle dit "non"', "author": {"name": "Zoé"}, "tags": [], "note": 5},
            {"text": "Trois", "author": {"name": "Jo"}, "tags": ["c"], "note": 3},
        ]

    def page_json(self, forme: str) -> str | None:
        """Les mêmes citations livrées sous chacune des quatre formes, ou une coquille vide (`coque`) que seul un
        navigateur remplirait. Le corps visible est court et le texte de la page est dans le bloc."""
        donnees = json.dumps(self.citations_json(), ensure_ascii=False)
        next_data = json.dumps({"props": {"citations": self.citations_json()}})
        scripts = {
            "ld": f'<script type="application/ld+json">{donnees}</script>',
            "next": f'<script id="__NEXT_DATA__" type="application/json">{next_data}</script>',
            "etat": f'<script>window.__INITIAL_STATE__ = {{"citations": {donnees}}};</script>',
            "variable": f"<script>var data = {donnees};\nvar autre = [1];</script>",
            "coque": '<script src="/app.js"></script><div id="root"></div>',
        }
        if forme not in scripts:
            return None
        return f"<html><head><title>Citations</title></head><body><h1>Citations</h1>{scripts[forme]}</body></html>"

    # ── Pages qui chargent leurs données par `fetch` et l'API JSON paginée (`/spa/…`, `/api/…`) ──
    @staticmethod
    def citations_api() -> list[dict[str, Any]]:
        """Les citations que livre l'API (7, à raison de `PAR_PAGE_API` par page) : la vérité à retrouver."""
        return [
            {"id": i, "texte": f"Citation {i}", "auteur": {"nom": VILLES[i % len(VILLES)]}, "note": 1 + i % 5}
            for i in range(1, 8)
        ]

    def api_citations(self, numero: int, absolu: bool = False) -> dict[str, Any] | None:
        """Une page de l'API : `results` et `next` (relatif, ou absolu avec `absolu`), `null` à la dernière."""
        toutes = self.citations_api()
        debut = (numero - 1) * PAR_PAGE_API
        if numero < 1 or debut >= len(toutes):
            return None
        suivante = f"/api/citations?page={numero + 1}" + ("&absolu=1" if absolu else "")
        return {
            "count": len(toutes),
            "results": toutes[debut : debut + PAR_PAGE_API],
            "next": (self.racine + suivante if absolu else suivante) if debut + PAR_PAGE_API < len(toutes) else None,
        }

    TOTAL_PAR_LOTS = 45  # éléments des pages `/defil` et `/plus`, rendus 10 par 10

    def page_par_lots(self, chemin: str, options: dict[str, list[str]]) -> tuple[str, str]:
        """`/defil` : défilement infini ; `/plus` : bouton « Voir plus » ; `/defil/lot?debut=N` : le lot suivant, en
        HTML (aucune API lisible : la page appelle un fragment). Le HTML servi n'a que les 10 premiers éléments."""
        if chemin == "/defil/lot":
            debut = int((options.get("debut") or ["0"])[0] or 0)
            return "text/html; charset=utf-8", "".join(
                f'<div class="el"><span class="text">Élément {i}</span><small class="author">Auteur {i}</small></div>'
                for i in range(debut + 1, min(debut + 10, self.TOTAL_PAR_LOTS) + 1)
            )
        premiers = "".join(
            f'<div class="el"><span class="text">Élément {i}</span><small class="author">Auteur {i}</small></div>'
            for i in range(1, 11)
        )
        charger = (
            "async function suite(){ const n = document.querySelectorAll('.el').length;"
            f" if (n >= {self.TOTAL_PAR_LOTS} || window.__occupe) return; window.__occupe = true;"
            " const r = await fetch('/defil/lot?debut=' + n); const h = await r.text();"
            " document.getElementById('liste').insertAdjacentHTML('beforeend', h); window.__occupe = false; }"
        )
        if chemin == "/defil":
            geste = (
                "window.addEventListener('scroll', () => { if (window.innerHeight + window.scrollY >="
                " document.body.offsetHeight - 200) suite(); });"
            )
            bouton = ""
        else:
            geste = (
                "document.getElementById('plus').addEventListener('click', async () => { await suite();"
                f" if (document.querySelectorAll('.el').length >= {self.TOTAL_PAR_LOTS})"
                " document.getElementById('plus').remove(); });"
            )
            bouton = '<button id="plus" class="plus">Voir plus</button>'
        page = (
            "<html><head><title>Lots</title><style>.el{height:140px}</style></head>"
            f'<body><div id="liste">{premiers}</div>'
            f"{bouton}<script>{charger}{geste}</script></body></html>"
        )
        return "text/html; charset=utf-8", page

    @staticmethod
    def api_lots(options: dict[str, list[str]]) -> dict[str, Any]:
        """`/api/lots` : dix éléments rendus par lots de 4, chaque `mode` donnant la suite à sa façon (`page` et
        `has_next`, `decalage` avec `offset`, `limit` et `total`, `jeton` avec `curseur` et `suivant`, `dernier` avec
        `pages`) ; `vide_suivi` rend des lots vides avec `has_next` vrai, `toujours` la même page sans fin."""

        def valeur(nom: str, defaut: int) -> int:
            return int((options.get(nom) or [str(defaut)])[0] or defaut)

        mode = (options.get("mode") or ["page"])[0]
        tous = [{"id": i} for i in range(1, 11)]
        taille = 4
        if mode == "decalage":
            debut, taille = valeur("offset", 0), valeur("limit", 4)
            return {"items": tous[debut : debut + taille], "total": len(tous)}
        if mode == "jeton":
            debut = int(((options.get("curseur") or ["t0"])[0])[1:])
            fin = debut + taille
            return {"items": tous[debut:fin], "suivant": f"t{fin}" if fin < len(tous) else None}
        debut = (valeur("page", 1) - 1) * taille
        if mode == "toujours":
            return {"items": tous[:taille], "has_next": True}
        if mode == "dernier":
            return {"items": tous[debut : debut + taille], "pages": -(-len(tous) // taille)}
        return {
            "items": tous[debut : debut + taille],
            "has_next": True if mode == "vide_suivi" else debut + taille < len(tous),
        }

    def page_spa(self, nom: str) -> str | None:
        """`chargement` : la page appelle l'API dès son chargement (et un autre hôte, s'il y en a un : `api_externe`) ;
        `clic` : elle ne l'appelle qu'au clic sur `#charger` ; `rien` : aucun appel de données ; `refus` : deux appels
        dont un reçoit un 403."""
        rendu = (
            "fetch(%s).then(r => r.json()).then(d => { document.getElementById('liste').innerHTML ="
            " d.results.map(c => '<li class=\"citation\">' + c.texte + '</li>').join(''); });"
        )
        charge = rendu % "'/api/citations?page=1'"
        externe = f"fetch('{self.api_externe}/api/citations?page=1');" if self.api_externe else ""
        scripts = {
            # l'API vit sur un sous-domaine de l'hôte de la page (`api.<hôte>`), comme `api.<domaine>` d'un vrai site
            "sous_domaine": "fetch('//api.' + location.host + '/api/annonces').then(r => r.json());",
            # deux appels : des cartes légères (beaucoup d'éléments, trois champs) et les annonces riches (moins)
            "cartes_et_annonces": "fetch('/api/cartes').then(r => r.json()); fetch('/api/annonces');",
            "chargement": f"{charge}{externe} fetch('/api/texte');",
            "clic": f"document.getElementById('charger').addEventListener('click', () => {{ {charge} }});",
            "rien": "",
            # deux appels de données dont un est refusé (403 : `/rc/zone/1` n'est servie qu'à un visiteur connu)
            "refus": "fetch('/api/texte'); fetch('/rc/zone/1');",
        }
        if nom not in scripts:
            return None
        bouton = '<button id="charger" type="button">Charger les citations</button>' if nom == "clic" else ""
        return (
            f"<html><head><title>Citations ({nom})</title></head><body><h1>Citations</h1>{bouton}"
            f'<ul id="liste"></ul><script>{scripts[nom]}</script></body></html>'
        )

    def _api(self, chemin: str, requete: str) -> tuple[int, str, str]:
        """Les réponses de `/api/…` : `citations` (paginée), `liste` (un tableau à la racine), `casse` (JSON coupé),
        `vide` (aucun élément), `texte` (du texte, pas du JSON)."""
        options = parse_qs(requete)
        if chemin == "/api/citations":
            donnees = self.api_citations(int((options.get("page") or ["1"])[0] or 1), "absolu" in options)
            return (200, "application/json", json.dumps(donnees)) if donnees else (404, "application/json", "{}")
        if chemin == "/api/lots":
            return 200, "application/json", json.dumps(self.api_lots(options))
        if chemin == "/api/cartes":  # 100 éléments légers : de quoi placer des punaises sur une carte
            return (
                200,
                "application/json",
                json.dumps([{"id": i, "lat": 45.0 + i / 100, "lon": 4.8} for i in range(100)]),
            )
        if chemin == "/api/annonces":  # 26 annonces complètes
            return 200, "application/json", json.dumps(
                [
                    {
                        "id": i, "titre": f"T3 {i}", "prix": 200_000 + i, "surface": 60 + i, "ville": "Lyon",
                        "pieces": 3, "description": "x" * 40,
                    }
                    for i in range(26)
                ]
            )  # fmt: skip
        if chemin == "/api/liste":
            return 200, "application/json", json.dumps(self.citations_api())
        if chemin == "/api/casse":
            return 200, "application/json", '{"results": [{"id": 1, "texte": "coupé'
        if chemin == "/api/vide":
            return 200, "application/json", '{"count": 0, "results": [], "next": null}'
        if chemin == "/api/texte":
            return 200, "text/plain; charset=utf-8", "pas du JSON"
        return 404, "application/json", "{}"

    # ── Pages pour le profil d'un site (`/profil/<nom>`) ─────────────────
    @staticmethod
    def page_profil(nom: str) -> tuple[int, str, dict[str, str]] | None:
        """(statut, page, en-têtes en plus) : `texte` (lisible en HTTP), `cdn` (idem, derrière Cloudflare), `defi`
        (page de défi), `refus` (403), `limite` (429), `redirige` (302 vers `texte`)."""
        texte = (
            "<html><head><title>Catalogue</title></head><body><h1>Catalogue</h1><ul>"
            + "".join(
                f'<li><a href="/profil/texte?n={i}">Article {i}, un texte assez long pour compter</a></li>'
                for i in range(12)
            )
            + "</ul></body></html>"
        )
        if nom == "texte":
            return 200, texte, {}
        if nom == "cdn":
            return 200, texte, {"Server": "cloudflare", "CF-RAY": "8a1b2c3d4e5f-CDG"}
        if nom == "defi":
            return 200, DEFI, {}
        if nom == "hostile":  # un titre et des clés JSON porteurs de caractères de contrôle C1 et de direction
            donnees = json.dumps([{"titre\x9b‮": "x" * 120, "autre": 1}])
            hostile = f"<html><head><title>Titre\x9b‮</title></head><body><script>var data = {donnees};</script>"
            return 200, hostile + "<p>Texte</p></body></html>", {}
        if nom == "refus":
            return 403, "<html><body><h1>Interdit</h1></body></html>", {}
        if nom == "limite":
            return 429, "<html><body><p>Too Many Requests</p></body></html>", {"Retry-After": "30"}
        if nom == "redirige":
            return 302, "", {"Location": "/profil/texte"}
        return None

    # ── Sitemaps (`/sm/<nom>`) ───────────────────────────────────────────
    @staticmethod
    def _urlset(entrees: list[tuple[str, str | None]]) -> str:
        blocs = "".join(
            f"<url><loc>{adresse}</loc>" + (f"<lastmod>{date}</lastmod>" if date else "") + "</url>"
            for adresse, date in entrees
        )
        espace = "http://www.sitemaps.org/schemas/sitemap/0.9"
        return f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="{espace}">{blocs}</urlset>'

    def _index(self, *chemins: str) -> str:
        blocs = "".join(f"<sitemap><loc>{self.racine}{c}</loc></sitemap>" for c in chemins)
        espace = "http://www.sitemaps.org/schemas/sitemap/0.9"
        return f'<?xml version="1.0" encoding="UTF-8"?><sitemapindex xmlns="{espace}">{blocs}</sitemapindex>'

    def _fiches_sitemap(
        self, debut: int = 1, fin: int | None = None, base: str | None = None
    ) -> list[tuple[str, str | None]]:
        fin = self.annonces if fin is None else fin
        racine = base or self.racine
        return [(f"{racine}/annonces/REF-{i:03d}", self.lastmods.get(i)) for i in range(debut, fin + 1)]

    def sitemap_de(self, nom: str, base: str | None = None) -> tuple[int, str, str | bytes, dict[str, str]] | None:
        """(statut, genre, corps, en-têtes) du sitemap `/sm/<nom>`, ou None. `tout.xml` : les fiches, une page de liste,
        une adresse d'un autre hôte et une adresse ftp ; `index.xml` > `a.xml` et `niveau2.xml` (un index) >
        `b.xml.gz` (gzip) ; `ce.xml` : tout, gzip par `Content-Encoding` ; `bombe.xml.gz` : un gzip de 2 Go de zéros
        (2 Mo) ; `enorme.xml` : 50 001 adresses ; `casse.xml` : pas un sitemap ; `refus.xml` : 403 ; `interdit.xml` :
        défendu par `robots` quand un test le demande.

        `base` : l'origine des adresses (celle de l'en-tête `Host`, pour un hôte simulé ; défaut : `self.racine`).
        `suite-<type>-<debut>.xml` (banc du régime rapide, protocole v7) : les 40 pages de la chaîne
        (`/rc/liste?page=k`, `/rc/fiche/k`, `/rc/zone/k`) à partir de `debut`, puis 960 adresses de remplissage
        (`1000+i`), toutes de `base` : 1 000 adresses en tout."""
        racine = base or self.racine
        suite = re.fullmatch(r"suite-(liste|fiche|zone)-(\d+)\.xml", nom)
        if suite is not None:
            type_page, debut = suite.group(1), int(suite.group(2))
            if not 1 <= debut <= self.rc_elements - SITEMAP_SUITE_PAGES + 1:
                return None
            adresse = {
                "liste": lambda k: f"{racine}/rc/liste?page={k}",
                "fiche": lambda k: f"{racine}/rc/fiche/{k}",
                "zone": lambda k: f"{racine}/rc/zone/{k}",
            }[type_page]
            pages = [adresse(k) for k in range(debut, debut + SITEMAP_SUITE_PAGES)]
            remplissage = [adresse(1000 + i) for i in range(1, SITEMAP_SUITE_TOTAL - SITEMAP_SUITE_PAGES + 1)]
            return 200, "application/xml", self._urlset([(a, None) for a in [*pages, *remplissage]]), {}
        moitie = self.annonces // 2
        if nom == "tout.xml":
            entrees = [*self._fiches_sitemap(base=racine), (f"{racine}/annonces?page=1", None)]
            entrees += [
                ("https://autre.test/annonces/REF-001", "2026-11-01"),
                ("ftp://127.0.0.1/pas-une-page-web", None),
            ]
            return 200, "application/xml", self._urlset(entrees), {}
        if nom == "index.xml":
            return 200, "application/xml", self._index("/sm/a.xml", "/sm/niveau2.xml"), {}
        if nom == "niveau2.xml":
            return 200, "application/xml", self._index("/sm/b.xml.gz"), {}
        if nom == "a.xml":
            return 200, "application/xml", self._urlset(self._fiches_sitemap(1, moitie, racine)), {}
        if nom == "b.xml.gz":
            corps = gzip.compress(self._urlset(self._fiches_sitemap(moitie + 1, base=racine)).encode())
            return 200, "application/gzip", corps, {}
        if nom == "ce.xml":
            corps = gzip.compress(self._urlset(self._fiches_sitemap(base=racine)).encode())
            return 200, "application/xml", corps, {"Content-Encoding": "gzip"}
        if nom == "bombe.xml.gz":
            return 200, "application/gzip", self.bombe_gzip(), {}
        if nom == "bombe-ce.xml":  # la même bombe, annoncée par `Content-Encoding` : le client la décompresse au vol
            return 200, "application/xml", self.bombe_gzip(), {"Content-Encoding": "gzip"}
        if nom == "enorme.xml":
            entrees = [(f"{self.racine}/annonces/REF-{i:03d}", "2026-11-01") for i in range(1, 50_002)]
            return 200, "application/xml", self._urlset(entrees), {}
        if nom == "casse.xml":
            return 200, "text/html", "<html><body>pas un sitemap</body></html>", {}
        if nom == "refus.xml":
            return 403, "text/html", "<html><body>Interdit</body></html>", {}
        if nom == "interdit.xml":
            return 200, "application/xml", self._urlset(self._fiches_sitemap(1, 1)), {}
        return None

    _BOMBE: bytes | None = None

    @classmethod
    def bombe_gzip(cls) -> bytes:
        """Un gzip qui contient 2 Go de zéros (environ 2 Mo compressés)."""
        if cls._BOMBE is None:
            compresseur = zlib.compressobj(9, zlib.DEFLATED, 31)
            zeros = b"\0" * (1024 * 1024)
            cls._BOMBE = b"".join([compresseur.compress(zeros) for _ in range(2000)] + [compresseur.flush()])
        return cls._BOMBE

    def recette_sitemap(self, depart: str, nom: str = "annonces-sitemap", extra: str = "") -> str:
        """Une recette qui lit les fiches du faux site, dont la liste `depart` est donnée en texte YAML (par exemple
        `{sitemap: '…/sm/tout.xml', type: fiche}`)."""
        return f"""recette: 1
nom: {nom}
hotes: [127.0.0.1]
depart: [{depart}]
rythme: libre
{extra}
pages:
  fiche:
    url: '^/annonces/REF-\\d+$'
    requis: ".annonce"
    enregistrements:
      - collection: annonces
        cle: reference
        champs:
          reference: ".ref"
          titre: ".titre"
          ville: ".ville"
          prix: {{css: ".prix", format: entier}}
          surface_m2: {{css: ".surface", format: entier}}
"""

    def sitemap(self) -> str:
        urls = "".join(f"<url><loc>{self.racine}/profil/texte?n={i}</loc></url>" for i in range(4))
        return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'

    # ── Serveur ─────────────────────────────────────────────────────────
    def pages_lues_par(self, visiteur: str) -> int:
        with self._verrou:
            return self._pages_par_visiteur.get(visiteur, 0)

    def requetes_apres_bannissement(self, visiteur: str) -> list[str]:
        with self._verrou:
            return list(self._apres_bannissement.get(visiteur, []))

    def _repondre(
        self, chemin_complet: str, entetes_requete: Any = None
    ) -> tuple[int, str, str | bytes] | tuple[int, str, str | bytes, dict[str, str]]:
        if self.bannir_apres is None:
            return self._repondre_page(chemin_complet, entetes_requete)
        return self._repondre_surveillee(chemin_complet, entetes_requete)

    def _repondre_surveillee(
        self, chemin_complet: str, entetes_requete: Any
    ) -> tuple[int, str, str | bytes, dict[str, str]]:
        """Le mode `bannir_apres` : reconnaît le visiteur (cookie), compte ses pages, le bannit au-delà de K."""
        cookie = (entetes_requete.get("Cookie") if entetes_requete is not None else None) or ""
        trouve = re.search(r"(?:^|;\s*)visiteur=([\w-]+)", cookie)
        chemin = urlsplit(chemin_complet).path
        refus = (403, "text/html; charset=utf-8", "<html><body><h1>Interdit</h1></body></html>")
        with self._verrou:
            nouveau = trouve is None and chemin.startswith("/annonces")  # robots.txt : aucun visiteur n'est créé
            if trouve is not None:
                visiteur = trouve.group(1)
            elif nouveau:
                self._nb_visiteurs += 1
                visiteur = f"v{self._nb_visiteurs}"
            else:
                visiteur = ANONYME  # sans cookie, hors des pages : jamais compté ni banni
            interdit = visiteur in self.visiteurs_bannis
            if interdit:
                self._apres_bannissement.setdefault(visiteur, []).append(chemin_complet)
            elif chemin.startswith("/annonces"):
                lues = self._pages_par_visiteur.get(visiteur, 0)
                if lues >= self.bannir_apres:
                    self.visiteurs_bannis.add(visiteur)  # cette requête est celle du bannissement, pas une « après »
                    interdit = True
                else:
                    self._pages_par_visiteur[visiteur] = lues + 1
            if interdit:
                self.requetes.append(chemin_complet)
        if interdit:
            statut, genre, corps = refus
            entetes = {"X-Wisp-Refus": "bannissement"}
        else:
            statut, genre, corps, *plus = self._repondre_page(chemin_complet, entetes_requete)
            entetes = dict(plus[0]) if plus else {}
        if nouveau:
            entetes["Set-Cookie"] = f"visiteur={visiteur}; Path=/; Max-Age=86400"  # durable : le profil Chrome le garde
        with self._verrou:
            self.journal_visiteurs.append((visiteur, chemin_complet, statut))
        return statut, genre, corps, entetes

    def _repondre_page(
        self, chemin_complet: str, entetes_requete: Any = None
    ) -> tuple[int, str, str | bytes] | tuple[int, str, str | bytes, dict[str, str]]:
        morceaux = urlsplit(chemin_complet)
        with self._verrou:
            self.requetes.append(morceaux.path + (f"?{morceaux.query}" if morceaux.query else ""))
            if entetes_requete is not None:
                self.entetes_vus.append({k.lower(): v for k, v in entetes_requete.items()})
        if morceaux.path == "/robots.txt":
            if self.robots_defi:  # une vérification à la place du fichier : la page du défi (403 comme Cloudflare)
                statut = 403 if self.robots_defi is True else int(self.robots_defi)  # `"200"` : ce statut
                return statut, "text/html; charset=utf-8", DEFI, {"cf-mitigated": "challenge"}
            annonces = "".join(f"Sitemap: {self.racine}{chemin}\n" for chemin in self.sitemaps_annonces)
            return 200, "text/plain; charset=utf-8", self.robots + annonces
        if morceaux.path.startswith("/sm/"):
            hote_recu = (entetes_requete.get("Host") if entetes_requete is not None else None) or ""
            base = f"http://{hote_recu.strip().lower()}" if hote_recu else self.racine
            trouve_sitemap = self.sitemap_de(morceaux.path.removeprefix("/sm/"), base=base)
            if trouve_sitemap is None:
                return 404, "text/html; charset=utf-8", "<html><body><p>Introuvable.</p></body></html>"
            return trouve_sitemap
        if morceaux.path == "/sitemap.xml":
            return 200, "application/xml", self.sitemap()
        if morceaux.path.startswith("/rc/"):
            statut, genre, corps, entetes_rc = self._repondre_rc(morceaux.path, morceaux.query, entetes_requete)
            with self._verrou:
                self.journal_rc.append((time.monotonic(), chemin_complet, statut, len(corps.encode("utf-8"))))
            return statut, genre, corps, entetes_rc
        if morceaux.path.startswith("/api/"):
            return self._api(morceaux.path, morceaux.query)
        if morceaux.path.startswith("/spa/"):
            page = self.page_spa(morceaux.path.removeprefix("/spa/"))
            if page is None:
                return 404, "text/html; charset=utf-8", "<html><body><p>Introuvable.</p></body></html>"
            return 200, "text/html; charset=utf-8", page
        if morceaux.path == "/defi-passe":
            # Un défi qui se franchit seul : 403 et une page d'attente qui pose un cookie puis recharge ; avec le
            # cookie, la même adresse rend 200 (le mécanisme d'un défi de CDN franchi par le navigateur).
            cookie = (entetes_requete.get("Cookie") if entetes_requete is not None else None) or ""
            if "passe=oui" in cookie:
                return 200, "text/html; charset=utf-8", PAGE_APRES_DEFI
            return 403, "text/html; charset=utf-8", PAGE_ATTENTE_DEFI, {"cf-mitigated": "challenge"}
        if morceaux.path in ("/defi-redirige", "/defi-redirige-arrivee"):
            # Un défi franchi seul dont le rechargement passe par une redirection : 403, puis (avec le cookie) 302 vers
            # une page finale lente (le 302 est reçu longtemps avant le 200 et son DOM).
            if morceaux.path == "/defi-redirige-arrivee":
                time.sleep(0.6)
                return 200, "text/html; charset=utf-8", PAGE_APRES_DEFI
            cookie = (entetes_requete.get("Cookie") if entetes_requete is not None else None) or ""
            if "passe=oui" in cookie:
                return 302, "text/html; charset=utf-8", "", {"Location": "/defi-redirige-arrivee"}
            return 403, "text/html; charset=utf-8", PAGE_ATTENTE_DEFI, {"cf-mitigated": "challenge"}
        if morceaux.path in ("/defil", "/plus", "/defil/lot"):
            return 200, *self.page_par_lots(morceaux.path, parse_qs(morceaux.query))
        if morceaux.path == "/retard":  # liste rendue 2,5 s après le chargement (`attendre` d'un type de page)
            return 200, "text/html; charset=utf-8", PAGE_RETARD
        if morceaux.path.startswith("/profil/"):
            profil = self.page_profil(morceaux.path.removeprefix("/profil/"))
            if profil is None:
                return 404, "text/html; charset=utf-8", "<html><body><p>Introuvable.</p></body></html>"
            statut, page, entetes = profil
            return statut, "text/html; charset=utf-8", page, entetes
        if morceaux.path.startswith("/json/"):
            page = self.page_json(morceaux.path.removeprefix("/json/"))
            if page is None:
                return 404, "text/html; charset=utf-8", "<html><body><p>Introuvable.</p></body></html>"
            return 200, "text/html; charset=utf-8", page
        if morceaux.path == "/annonces":
            numero = int((parse_qs(morceaux.query).get("page") or ["0"])[0] or 0)
            page = self.page_liste(numero)
        elif (trouve := re.fullmatch(r"/annonces/REF-(\d+)", morceaux.path)) is not None:
            with self._verrou:
                self._fiches += 1
                rang_demande = self._fiches
                self._en_vol += 1
                self.max_simultanees = max(self.max_simultanees, self._en_vol)
            try:
                if self.delai_fiche:
                    time.sleep(self.delai_fiche)
            finally:
                with self._verrou:
                    self._en_vol -= 1
            if self.defi_apres is not None and rang_demande >= self.defi_apres:
                return 200, "text/html; charset=utf-8", DEFI
            page = self.page_fiche(int(trouve.group(1)))
        else:
            page = None
        if page is None:
            return 404, "text/html; charset=utf-8", "<html><body><p>Introuvable.</p></body></html>"
        validateurs = self._validateurs_de(chemin_complet, page)
        if entetes_requete is not None and (
            entetes_requete.get("If-None-Match") is not None or entetes_requete.get("If-Modified-Since") is not None
        ):
            with self._verrou:
                self.conditionnelles.append(chemin_complet)
            if self._inchangee(entetes_requete, validateurs):
                with self._verrou:
                    self.reponses_304.append(chemin_complet)
                return 304, "text/html; charset=utf-8", b"", validateurs
        return 200, "text/html; charset=utf-8", page, validateurs

    def _repondre_post(self, chemin_complet: str, corps: bytes, entetes: Any) -> tuple[int, str, str]:
        """`/api/recherche` : une recherche en POST JSON (le corps dit `query` et `taille`), comme une API de recherche
        qui n'existe qu'en POST ; en GET (ou sans `query`), un refus. Chaque POST reçu est gardé dans `posts`."""
        chemin = urlsplit(chemin_complet).path
        with self._verrou:
            self.requetes.append(chemin)
            self.posts.append((chemin, corps, (entetes.get("Content-Type") or "") if entetes is not None else ""))
        if chemin != "/api/recherche":
            return 404, "application/json", "{}"
        try:
            demande = json.loads(corps)
            requete = demande["query"]
        except (ValueError, KeyError, TypeError):
            return 400, "application/json", '{"erreur": "corps JSON avec query attendu"}'
        trouves = [c for c in self.citations_api() if requete in c["texte"] or requete == "*"]
        return 200, "application/json", json.dumps({"hits": trouves[: int(demande.get("taille", 10))]})

    def demarrer(self) -> SiteFactice:
        site = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 — nom imposé par http.server
                statut, genre, corps, *plus = site._repondre(self.path, self.headers)
                donnees = corps if isinstance(corps, bytes) else corps.encode("utf-8")
                self.send_response(statut)
                for nom, valeur in (plus[0] if plus else {}).items():
                    self.send_header(nom, valeur)
                self.send_header("Content-Type", genre)
                self.send_header("Access-Control-Allow-Origin", "*")  # un appel d'un autre hôte (`api_externe`)
                self.send_header("Content-Length", str(len(donnees)))
                self.end_headers()
                self.wfile.write(donnees)

            def do_POST(self) -> None:  # noqa: N802 — nom imposé par http.server
                longueur = int(self.headers.get("Content-Length") or 0)
                corps_recu = self.rfile.read(longueur)
                statut, genre, corps = site._repondre_post(self.path, corps_recu, self.headers)
                donnees = corps.encode("utf-8")
                self.send_response(statut)
                self.send_header("Content-Type", genre)
                self.send_header("Content-Length", str(len(donnees)))
                self.end_headers()
                self.wfile.write(donnees)

            def log_message(self, *_args: Any) -> None:  # aucun bruit dans la sortie des tests
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", self._port_voulu), Gestionnaire)
        self._serveur.daemon_threads = True
        self.port = self._serveur.server_address[1]
        threading.Thread(target=self._serveur.serve_forever, name="site-factice", daemon=True).start()
        return self

    def arreter(self) -> None:
        if self._serveur is not None:
            self._serveur.shutdown()
            self._serveur.server_close()
            self._serveur = None

    def fiches_demandees(self) -> list[str]:
        with self._verrou:
            return [r for r in self.requetes if r.startswith("/annonces/")]

    def __enter__(self) -> SiteFactice:
        return self.demarrer()

    def __exit__(self, *_exc: object) -> None:
        self.arreter()


if __name__ == "__main__":
    import sys

    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    with SiteFactice(port=port) as demo:
        print(f"Site de démonstration : {demo.racine}/annonces?page=1 (12 annonces, 3 pages). Ctrl-C pour arrêter.")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
