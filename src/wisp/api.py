"""Façade de bibliothèque : les capacités de Wisp appelables depuis un projet, sans passer par la CLI.

Le moteur complet (profiler → plan → récolter) reste derrière la commande `wisp` ; cette façade expose les
briques réutilisables par les projets qui construisent leur propre collecte. Elle ne remplace pas le moteur :
elle mutualise le geste le plus répété par les projets (charger une page en Chrome headful derrière un défi,
avec un proxy), pour qu'aucun projet ne le réécrive.

Deux niveaux, le même geste : `lire_page` rend le contenu (un `str`, compatible avec ce que les projets
appellent déjà) ; `lire_page_detail` rend la `Reponse` du moteur (`statut`, `adresse_finale`, `entetes`,
`html`, `corps`, `location`, `tronque`), de quoi décider — un 404 ne passe plus pour une page lue.
"""

from __future__ import annotations

import os
import re
import time
import unicodedata
from collections.abc import Iterable, Mapping

from . import sessions
from .parcours import Reponse
from .sentinelle import detecter_defi

# Titres de la page de défi (Cloudflare/DataDome) : tant que le titre en porte un, la page n'est pas encore lue.
_TITRES_DEFI = ("un instant", "just a moment", "attention required", "vérification", "verification")
# Le titre ne dit pas tout : une vérification s'intitule parfois « Accueil » ou « Fiche ». Les libellés du texte
# visible (sans accents, en minuscules) le disent alors, mais seulement sur une page courte (`TEXTE_DEFI_COURT`) :
# une vraie page (article, mode d'emploi) parle de vérification sans en être une.
_LIBELLES_DEFI = (
    "verification de securite",
    "verification de votre navigateur",
    "verifiez que vous etes humain",
    "veuillez patienter pendant la verification",
    "checking your browser",
    "checking if the site connection is secure",
    "verify you are human",
    "verifying you are human",
    "complete the security check",
    "unusual traffic from your computer network",
    "enable javascript and cookies to continue",
)
TEXTE_DEFI_COURT = 4_000
# Le `<noscript>` d'une vérification dit pourquoi elle s'affiche (JavaScript désactivé, contrôle à passer) ; le
# `<noscript>` d'une page ordinaire parle de JavaScript sans nommer de vérification.
_NOSCRIPT_DEFI = re.compile(
    r"<noscript\b[^>]{0,300}>[\s\S]{0,800}?(?:vérification|verification|verifying|checking your browser"
    r"|challenge-platform|challenges\.cloudflare\.com|complete the security check)",
    re.IGNORECASE,
)
# La sous-ressource d'une vérification Cloudflare, demandée au chargement de la page (voir `_demandes_de`).
_SOUS_RESSOURCE_DEFI = re.compile(r"challenges\.cloudflare\.com/", re.IGNORECASE)

# Sensibilité du contrôle (`sensibilite_defi`) : `fort` (défaut) regarde le titre ET le contenu ; `titre` ne
# regarde que le titre (l'ancien geste, pour un site dont une vraie page porte un libellé de vérification). Elle
# n'est jamais éteinte : une page dont le titre est un défi n'est jamais rendue comme lue.
SENSIBILITES_DEFI = ("fort", "titre")
SENSIBILITE_DEFI_DEFAUT = "fort"
# Attente avant le rendu (`delai_attente_s`) : le délai maximal commun au sélecteur, au texte et au réseau au
# repos. Il ne remplace pas `delai_defi_s` (le défi) : les deux attentes sont indépendantes.
DELAI_ATTENTE_S_DEFAUT = 30.0


class DefiNonPasse(RuntimeError):
    """La page rendue est une page de vérification (défi non passé) : jamais le contenu demandé.

    `RuntimeError` : un projet qui attrapait déjà `RuntimeError` continue de le faire ; celui qui veut nommer le
    cas attrape `DefiNonPasse`. Son message dit ce qui l'a reconnue (titre, formulaire, libellé, sous-ressource).
    """


class AttenteDepassee(RuntimeError):
    """Ce qu'on attendait (sélecteur, texte, réseau au repos) n'est pas arrivé dans `delai_attente_s`.

    `RuntimeError`, comme `DefiNonPasse` : un projet qui attrapait déjà `RuntimeError` continue de le faire. Le
    message dit ce qui manquait, l'adresse et le délai : jamais une page rendue à moitié comme si elle était prête.
    """


def _sans_accent(texte: str) -> str:
    """Le texte en minuscules, sans accents, espaces réduits : un libellé de défi se cherche ainsi (ni la casse ni un
    accent ne font un autre libellé)."""
    decompose = unicodedata.normalize("NFKD", str(texte).lower())
    return " ".join("".join(c for c in decompose if not unicodedata.combining(c)).split())


def _controle_defi(sensibilite_defi: str) -> bool:
    """Vrai si le contenu de la page est contrôlé (`fort`), faux si le titre seul l'est (`titre`). Une autre valeur
    lève `ValueError` : une faute de frappe ne baisse jamais la sensibilité sans le dire."""
    if sensibilite_defi == "fort":
        return True
    if sensibilite_defi == "titre":
        return False
    raise ValueError(
        f"sensibilite_defi : « {sensibilite_defi} » (valeurs : {', '.join(SENSIBILITES_DEFI)} ;"
        " « fort » contrôle le titre et le contenu, « titre » le titre seul)"
    )


def _demandes_de(page, avant: Iterable[str] = ()) -> list[str]:
    """Les adresses que la page demande (`page.on("request")`), branché AVANT `goto` : la sous-ressource d'une
    vérification (`challenges.cloudflare.com`) s'y voit, même quand son balisage n'est écrit nulle part.

    Une page sans événements (page simulée, moteur qui ne les donne pas) n'en signale aucune : `avant` seul.
    """
    demandes = list(avant)
    brancher = getattr(page, "on", None)
    if not callable(brancher):
        return demandes
    try:
        brancher("request", lambda requete: demandes.append(str(getattr(requete, "url", ""))))
    except Exception:  # noqa: BLE001 — une page sans événements n'est pas une page illisible
        return demandes
    return demandes


def _html_et_texte_de(page) -> tuple[str, str | None]:
    """Le HTML que la page rend, et le texte visible de son corps (`None` si la page ne le donne pas)."""
    try:
        html = page.content()
    except Exception:  # noqa: BLE001 — une page qui ne rend rien : le titre seul juge
        html = ""
    try:
        texte = page.inner_text("body")
    except Exception:  # noqa: BLE001 — un corps absent (cadre, page sans <body>) : le HTML juge
        texte = None
    return html, texte


def _libelle_de_defi(texte: str | None) -> str | None:
    """Le libellé de défi du texte visible, ou None. Un libellé ne compte seul que sur une page courte."""
    if not texte:
        return None
    plain = _sans_accent(texte)
    if len(plain) > TEXTE_DEFI_COURT:
        return None
    return next((libelle for libelle in _LIBELLES_DEFI if libelle in plain), None)


def _nature_du_defi(html: str, texte: str | None, entetes: Mapping[str, str], demandes: Iterable[str]) -> str | None:
    """Ce qui reconnaît la page de vérification dans son contenu, ou None quand ce contenu n'en est pas une.

    La même reconnaissance que la sentinelle d'abord (`sentinelle.detecter_defi` : en-tête `cf-mitigated`,
    formulaire de vérification, cadre Turnstile/reCAPTCHA/hCaptcha, balise `challenges.cloudflare.com`), puis le
    `<noscript>` de défi, la sous-ressource demandée et les libellés du texte visible.
    """
    nature = detecter_defi(html, entetes)
    if nature is not None:
        return f"contenu ({nature})"
    if _NOSCRIPT_DEFI.search(html):
        return "contenu (<noscript> de défi)"
    demandee = next((adresse for adresse in demandes if _SOUS_RESSOURCE_DEFI.search(adresse)), None)
    if demandee is not None:
        return f"contenu (sous-ressource demandée : {demandee[:120]})"
    libelle = _libelle_de_defi(texte)
    if libelle is not None:
        return f"contenu (libellé « {libelle} »)"
    return None


def _attendre_fin_du_defi(
    page,
    delai_max_s: int,
    *,
    entetes: Mapping[str, str],
    demandes: Iterable[str],
    controle: bool,
) -> tuple[bool, str | None]:
    """(défi passé, nature du défi restant) : vrai quand la page n'est plus une page de vérification.

    Le titre est regardé à chaque seconde (`_TITRES_DEFI`) ; dès qu'il est anodin et que la sensibilité le demande,
    le contenu est regardé aussi (une vérification intitulée « Accueil »). La page n'est jamais lue comme du
    contenu tant que l'un des deux porte un défi : `nature` dit ce qui l'a reconnue.
    """
    nature: str | None = None
    for _ in range(delai_max_s):
        titre = (page.title() or "").strip()
        if any(libelle in titre.lower() for libelle in _TITRES_DEFI):
            nature = f"titre « {titre} »"
        elif not controle:
            return True, None  # sensibilité « titre » : l'ancien geste, le contenu ne juge pas
        else:
            html, texte = _html_et_texte_de(page)
            nature = _nature_du_defi(html, texte, entetes, demandes)
            if nature is None:
                return True, None
        page.wait_for_timeout(1000)
    return False, nature


def _etat_de(reponse, page, demandee: str) -> tuple[int | None, str, dict[str, str], str | None, bytes | None]:
    """(statut, adresse finale, en-têtes, location, octets) de la réponse de navigation.

    Le statut est celui que le serveur a rendu (`404` compris), l'adresse finale celle de la page une fois les
    redirections suivies, les en-têtes ceux de la réponse (clés en minuscules). `octets` : le corps tel que le
    serveur l'a envoyé (jamais le DOM que le parseur a normalisé). Sans réponse de navigation (un `goto` dans le
    même document, ou une page de test sans moteur), le statut et les octets restent inconnus (`None`) plutôt
    que de laisser croire à un 200.
    """
    adresse = getattr(page, "url", None) or demandee
    if reponse is None:
        return None, adresse, {}, None, None
    entetes = {str(cle).lower(): str(valeur) for cle, valeur in reponse.headers.items()}
    adresse = getattr(reponse, "url", None) or adresse
    try:
        corps = reponse.body()
    except Exception:  # corps non livrable (navigation remplacée, 204, redirection) : jamais une invention
        corps = None
    return reponse.status, adresse, entetes, entetes.get("location"), corps


def _delai_attente_s(delai_attente_s: float) -> float:
    """Le délai maximal d'attente en secondes ; une valeur qui n'est pas un nombre positif lève `ValueError`.

    Un zéro ou un négatif ne veut pas dire « n'attends pas » (ce serait `selecteur_attendu=None`) : une faute de
    frappe ne se règle jamais en silence sur une attente nulle.
    """
    try:
        delai_s = float(delai_attente_s)
    except (TypeError, ValueError) as erreur:
        raise ValueError(
            f"delai_attente_s : « {delai_attente_s} » n'est pas un nombre de secondes"
            f" (défaut : {DELAI_ATTENTE_S_DEFAUT:g})"
        ) from erreur
    if delai_s <= 0:
        raise ValueError(
            f"delai_attente_s : {delai_s:g} s (il faut un délai positif ; sans attente, ne passez pas de sélecteur)"
        )
    return delai_s


def _attendre_le_contenu(
    page,
    url: str,
    *,
    selecteur_attendu: str | None,
    texte_attendu: str | None,
    reseau_au_repos: bool,
    delai_attente_s: float,
) -> None:
    """Attend, dans `delai_attente_s`, ce qui rend la page prête : le sélecteur, le texte, le réseau au repos.

    Dans cet ordre : le sélecteur (`wait_for_selector`, l'élément monté), le texte visible (`wait_for_function` sur
    `innerText`, une page React qui remplit son conteneur), puis le réseau au repos (`networkidle`). Le réseau en
    dernier : une page en long-polling ne le vide jamais, et le texte déjà vu ne doit pas l'attendre. Le délai est
    commun (ce qui reste du budget) : un dépassement lève `AttenteDepassee`, jamais une page rendue à moitié.
    """
    if selecteur_attendu is None and texte_attendu is None and not reseau_au_repos:
        return
    delai_s = _delai_attente_s(delai_attente_s)
    budget_ms = int(delai_s * 1000)
    debut = time.perf_counter()

    def reste_ms() -> int:
        """Ce qui reste du budget commun, en millisecondes : le geste suivant ne repart pas du délai entier."""
        return max(1, budget_ms - int((time.perf_counter() - debut) * 1000))

    def depasse(quoi: str) -> AttenteDepassee:
        return AttenteDepassee(
            f"{quoi} absent de {url} après {delai_s:g} s (delai_attente_s) — la page n'était pas prête, elle n'est"
            " jamais rendue à moitié"
        )

    def budget_epuise() -> bool:
        """Vrai si le budget est pris : il ne reste plus de temps au geste suivant."""
        return reste_ms() <= 1

    if selecteur_attendu:
        try:
            page.wait_for_selector(selecteur_attendu, timeout=reste_ms())
        except Exception as erreur:  # noqa: BLE001 — l'échec d'attente est le résultat, il est nommé plus bas
            raise depasse(f"sélecteur {selecteur_attendu!r}") from erreur
        if budget_epuise() and (texte_attendu or reseau_au_repos):
            raise depasse(f"texte {texte_attendu!r}" if texte_attendu else "réseau au repos")
    if texte_attendu:
        try:
            page.wait_for_function(
                "texte => Boolean(document.body && document.body.innerText.includes(texte))",
                arg=texte_attendu,
                timeout=reste_ms(),
            )
        except Exception as erreur:  # noqa: BLE001 — l'échec d'attente est le résultat, il est nommé plus bas
            raise depasse(f"texte {texte_attendu!r}") from erreur
        if budget_epuise() and reseau_au_repos:
            raise depasse("réseau au repos")
    if reseau_au_repos:
        try:
            page.wait_for_load_state("networkidle", timeout=reste_ms())
        except Exception as erreur:  # noqa: BLE001 — l'échec d'attente est le résultat, il est nommé plus bas
            raise depasse("réseau au repos (networkidle)") from erreur


def _lire_detail(
    page,
    url: str,
    delai_defi_s: int,
    rendu: bool,
    *,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
) -> Reponse:
    """Charge `url` dans `page`, attend la fin du défi, rend la `Reponse` complète (jamais un `str`).

    `sensibilite_defi` : `fort` (défaut) — la page de vérification est reconnue par son titre ET son contenu
    (libellés de défi, formulaire de vérification, `<noscript>`, sous-ressource `challenges.cloudflare.com`) ;
    `titre` — par son titre seul. Lève `DefiNonPasse` (un `RuntimeError`) plutôt que de rendre une vérification
    comme le contenu demandé.

    `attente` avant le rendu, dans `delai_attente_s` (défaut 30 s) : `selecteur_attendu` (CSS à voir apparaître,
    `wait_for_selector`), `texte_attendu` (texte visible à voir apparaître, une page React qui remplit son
    conteneur), `reseau_au_repos` (`networkidle`). Un dépassement lève `AttenteDepassee` (un `RuntimeError`).
    """
    controle = _controle_defi(sensibilite_defi)
    debut = time.perf_counter()
    demandes = _demandes_de(page)  # branché AVANT la navigation : la sous-ressource s'y voit
    reponse = page.goto(url, timeout=45000)
    entetes_reponse = getattr(reponse, "headers", None) or {}
    passe, nature = _attendre_fin_du_defi(
        page,
        delai_defi_s,
        entetes={str(cle).lower(): str(valeur) for cle, valeur in entetes_reponse.items()},
        demandes=demandes,
        controle=controle,
    )
    if passe:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass  # un long-polling ne doit pas casser la lecture
        _attendre_le_contenu(
            page,
            url,
            selecteur_attendu=selecteur_attendu,
            texte_attendu=texte_attendu,
            reseau_au_repos=reseau_au_repos,
            delai_attente_s=delai_attente_s,
        )
        page.wait_for_timeout(1500)  # laisse la page (React) finir de se poser
    duree_ms = (time.perf_counter() - debut) * 1000
    statut, adresse, entetes, location, corps = _etat_de(reponse, page, url)
    contenu = (page.inner_text("body") if rendu else page.content()) if passe else ""
    if not passe:
        raise DefiNonPasse(
            f"Défi non passé pour {url} (après {delai_defi_s} s) : {nature}"
            " — la page de vérification n'est jamais rendue comme lue"
        )
    return Reponse(statut, adresse, contenu, duree_ms, location, entetes, corps)


def _lire(
    page,
    url: str,
    delai_defi_s: int,
    rendu: bool,
    *,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
) -> str:
    """`lire_page` : le seul contenu de `_lire_detail` (compatibilité avec les projets)."""
    return _lire_detail(
        page,
        url,
        delai_defi_s,
        rendu,
        sensibilite_defi=sensibilite_defi,
        selecteur_attendu=selecteur_attendu,
        texte_attendu=texte_attendu,
        reseau_au_repos=reseau_au_repos,
        delai_attente_s=delai_attente_s,
    ).html


def _lire_en_session(
    nom: str,
    url: str,
    proxy: str | None,
    channel: str,
    delai_defi_s: int,
    rendu: bool,
    *,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
) -> Reponse:
    """`lire_page_detail` sur le profil persistant `nom` (mêmes cookies). Le site et le proxy sont ceux de la
    session."""
    dossier = sessions.dossier_session(nom)
    if not dossier.is_dir():
        raise sessions.SessionRefusee(f"session {nom!r} inconnue : l'ouvrir d'abord avec ouvrir_session")
    notes = sessions.lire_notes(dossier)
    if proxy is not None and sessions.verifier_proxy(proxy) != notes.get("proxy"):
        raise sessions.SessionRefusee(f"session {nom!r} : son proxy est fixé à l'ouverture, un autre est refusé")
    sessions.verifier_ou_noter_site(dossier, sessions.hote_de(url))
    options = {
        "sensibilite_defi": sensibilite_defi,
        "selecteur_attendu": selecteur_attendu,
        "texte_attendu": texte_attendu,
        "reseau_au_repos": reseau_au_repos,
        "delai_attente_s": delai_attente_s,
    }
    ouverte = sessions.session_ouverte(nom)
    if ouverte is not None:  # navigateur déjà ouvert ici (login fait) : un nouvel onglet, le même profil
        page = ouverte.contexte.new_page()
        try:
            return _lire_detail(page, url, delai_defi_s, rendu, **options)
        finally:
            page.close()
    verrou = sessions.prendre_verrou(dossier)
    try:
        pilote, contexte = sessions._lancer_contexte(dossier / "chrome", notes.get("proxy"), channel)
        try:
            page = contexte.pages[0] if contexte.pages else contexte.new_page()
            return _lire_detail(page, url, delai_defi_s, rendu, **options)
        finally:
            contexte.close()
            pilote.stop()
    finally:
        sessions.liberer_verrou(verrou)


def lire_page_detail(
    url: str,
    *,
    proxy: str | None = None,
    channel: str = "chrome",
    delai_defi_s: int = 30,
    rendu: bool = False,
    session: str | None = None,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
) -> Reponse:
    """Charge `url` en Chrome headful et rend la `Reponse` complète une fois le défi passé.

    De quoi décider, pas seulement de quoi parser : `statut` (un `404` est visible, jamais un succès muet),
    `adresse_finale` (redirections suivies), `entetes` (clés en minuscules), `location`, `corps` (les octets
    envoyés par le serveur, fidèles) et `html` (la page telle que le navigateur la rend : le DOM, ou le texte
    visible avec `rendu=True`). `lire_page` rend le seul `html` de cette réponse : les deux gestes sont le même.

    Le headless est détecté (Cloudflare, DataDome) : on lance toujours en headful, comme le mode `--identite`
    de Wisp. `proxy` : `http://hote:port`, sinon `WISP_PROXY` s'il est défini, sinon connexion directe. Lève
    `DefiNonPasse` (un `RuntimeError`) si le défi ne passe pas : jamais une page rendue à moitié.

    `sensibilite_defi` : `fort` (défaut) reconnaît une page de vérification par son titre ET son contenu
    (libellés de défi, formulaire de vérification, `<noscript>` de défi, sous-ressource
    `challenges.cloudflare.com` demandée) ; `titre` ne regarde que le titre (`_TITRES_DEFI`) — l'ancien geste,
    pour un site dont une vraie page porte un libellé de vérification. La sensibilité se règle, elle ne
    s'éteint pas : une page dont le titre est un défi n'est jamais rendue comme lue.

    `attente` avant le rendu, commune aux trois gestes et bornée par `delai_attente_s` (défaut 30 s) :
    `selecteur_attendu` — un sélecteur CSS à voir apparaître (`wait_for_selector`), quand le conteneur est monté
    après coup ; `texte_attendu` — un texte à voir apparaître dans le texte visible, quand une page React remplit
    un conteneur déjà là (sinon `rendu=True` rend « chargement… ») ; `reseau_au_repos` — le réseau au repos
    (`networkidle`), quand la page charge ses données après coup. Le dépassement lève `AttenteDepassee` (un
    `RuntimeError`) : une page qui n'est pas prête n'est jamais rendue comme lue.
    """
    if session is not None:
        return _lire_en_session(
            session,
            url,
            proxy,
            channel,
            delai_defi_s,
            rendu,
            sensibilite_defi=sensibilite_defi,
            selecteur_attendu=selecteur_attendu,
            texte_attendu=texte_attendu,
            reseau_au_repos=reseau_au_repos,
            delai_attente_s=delai_attente_s,
        )
    from patchright.sync_api import sync_playwright

    serveur = proxy or os.environ.get("WISP_PROXY")
    options = {"server": serveur} if serveur else None
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=False, channel=channel, proxy=options)
        try:
            return _lire_detail(
                nav.new_page(),
                url,
                delai_defi_s,
                rendu,
                sensibilite_defi=sensibilite_defi,
                selecteur_attendu=selecteur_attendu,
                texte_attendu=texte_attendu,
                reseau_au_repos=reseau_au_repos,
                delai_attente_s=delai_attente_s,
            )
        finally:
            nav.close()


def lire_page(
    url: str,
    *,
    proxy: str | None = None,
    channel: str = "chrome",
    delai_defi_s: int = 30,
    rendu: bool = False,
    session: str | None = None,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
) -> str:
    """Charge `url` en Chrome headful (fenêtre visible) et rend la page une fois le défi passé.

    Le contenu seul (compatible avec les projets) ; pour décider — statut, en-têtes, octets, adresse finale —
    appeler `lire_page_detail`, qui fait exactement le même geste et rend la `Reponse` entière.
    `proxy` : `http://hote:port`, sinon `WISP_PROXY` s'il est défini, sinon connexion directe.
    `rendu` : rend le texte visible (`inner_text`) au lieu du HTML brut — utile quand le champ cherché est
    rendu côté client (React) et absent du HTML initial. Lève `DefiNonPasse` (un `RuntimeError`) si le défi ne
    passe pas : jamais la page de vérification rendue comme le contenu demandé.

    `sensibilite_defi` : `fort` (défaut) reconnaît une page de vérification par son titre ET son contenu ;
    `titre` ne regarde que le titre (voir `lire_page_detail`). Un site dont une vraie page porte un libellé de
    vérification se lit avec `sensibilite_defi="titre"`, jamais en éteignant le contrôle par défaut.

    `attente` avant le rendu (voir `lire_page_detail`), bornée par `delai_attente_s` (défaut 30 s) :
    `selecteur_attendu` (CSS à voir apparaître), `texte_attendu` (texte visible à voir apparaître — une page
    React qui remplit son conteneur après coup), `reseau_au_repos` (`networkidle`). Un dépassement lève
    `AttenteDepassee` (un `RuntimeError`) : « chargement… » n'est jamais rendu comme le contenu demandé.

    `session` : nom d'une session ouverte au moins une fois par `ouvrir_session` (voir `wisp.sessions`) : la page
    est lue avec son profil persistant (cookies du login fait à la main). Le proxy et le site sont ceux de la
    session ; un `proxy` différent, un autre site ou une session prise par un autre processus lèvent
    `SessionRefusee`. Le profil est gardé après la lecture.
    """
    return lire_page_detail(
        url,
        proxy=proxy,
        channel=channel,
        delai_defi_s=delai_defi_s,
        rendu=rendu,
        session=session,
        sensibilite_defi=sensibilite_defi,
        selecteur_attendu=selecteur_attendu,
        texte_attendu=texte_attendu,
        reseau_au_repos=reseau_au_repos,
        delai_attente_s=delai_attente_s,
    ).html


def ouvrir_session(nom: str, *, proxy: str | None = None, channel: str = "chrome", url: str | None = None):
    """Voir `wisp.sessions.ouvrir_session` : ouvre le profil persistant, Chrome reste ouvert pour un login à la main."""
    return sessions.ouvrir_session(nom, proxy=proxy, channel=channel, url=url)


def fermer_session(nom: str) -> bool:
    """Voir `wisp.sessions.fermer_session` : ferme Chrome, garde le profil."""
    return sessions.fermer_session(nom)


__all__ = [
    "AttenteDepassee",
    "DefiNonPasse",
    "DELAI_ATTENTE_S_DEFAUT",
    "SENSIBILITES_DEFI",
    "Reponse",
    "fermer_session",
    "lire_page",
    "lire_page_detail",
    "ouvrir_session",
]
