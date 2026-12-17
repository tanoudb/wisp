"""Sentinelle : arrêt au premier signe d'alerte.

Signes retenus (§ 5 du document de conception) :
1. statut 401, 403, 407, 429 ou 503 ; un 403 sur une ressource de la page (photo, appel de données) du même hôte
   compte aussi (`examiner_ressources`), sauf si son corps est un défi (`detecter_defi_ressource`) : c'est alors le
   signe 2 ; un 403 de page qui porte `X-Wisp-Refus: bannissement` dit un bannissement (visiteur, empreinte ou compte) ;
2. page de défi : `body[data-arena]` (Arena) ; en-tête `cf-mitigated: challenge`, formulaire de défi ou cadre de
   Cloudflare ; cadre reCAPTCHA, hCaptcha ou Turnstile (`detecter_defi`) ; un **blocage** Cloudflare (`403`/`429`
   « Attention Required! | Cloudflare », « You have been blocked », erreur 1020/1015) n'est pas un défi : il ne
   cesse pas de l'être (`detecter_blocage`) ;
3. adresse finale hors des hôtes de la recette, ou hors du motif `url` du type de page attendu ;
4. sélecteur `requis` absent sur 3 pages de suite d'un même type ;
5. plus de 5 échecs (réseau, 500, 502, 504) sur les 20 dernières pages ;
6. (identité, `parcours.py`) le défi de la porte d'entrée revenu avant la durée déclarée : `porte_revenue`.
La porte d'entrée (attente sans action d'un défi qui se valide seul, sur la première page) est dans `parcours.py` :
elle utilise `detecter_defi`. Un défi plus tard dans la passe est une alerte, sauf si la recette permet de repasser la
porte (`porte_entree.repassages_max`, borné, même attente sans action, `parcours.py`). Aucun clic, aucune résolution.

La sentinelle ne fait aucune requête et ne décide que d'une chose : y a-t-il une alerte ? Le parcours s'arrête alors,
sans aucun nouvel essai (réessayer aggrave).
"""

from __future__ import annotations

import json
import re
from collections import defaultdict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import NamedTuple
from urllib.parse import urlsplit

from .hotes import correspond
from .infrastructure import dire_waf

STATUTS_ALERTE = frozenset({401, 403, 407, 429, 503})
FENETRE = 20
ECHECS_MAX = 5
NON_CONFORMES_MAX = 3


# Une page de l'Arena est un défi, sauf la page de refus (`blocage`) : elle ne se valide pas seule, il n'y a rien à
# attendre. Reconnue comme un défi, elle ferait attendre la porte d'entrée, et un refus franc deviendrait une alerte.
_ARENA = re.compile(r"<body\b[^>]{0,1000}\sdata-arena\s*=\s*(?![\"']?blocage[\"'\s>])", re.IGNORECASE)
_FORMULAIRE_DEFI = re.compile(r"<form\b[^>]{0,1000}\bid\s*=\s*[\"']challenge-form[\"']", re.IGNORECASE)
_CADRE_CLOUDFLARE = re.compile(
    r"<(?:iframe|script)\b[^>]{0,1000}\bsrc\s*=\s*[\"'][^\"']*challenges\.cloudflare\.com/(?!turnstile)", re.IGNORECASE
)
# (nature, motif) : un cadre ou un script qui charge le service, ou la classe que son widget pose. Un simple texte qui
# nomme le service, ou la balise de mesure `/cdn-cgi/challenge-platform/…` des pages ordinaires de Cloudflare, ne
# comptent pas.
_CAPTCHAS = (
    # Turnstile : le widget (classe posée, rendu explicite, cadre), jamais le seul script `turnstile/v0/api.js`, que
    # des pages ordinaires chargent sans afficher de widget (passif).
    ("turnstile", re.compile(r"class\s*=\s*[\"'][^\"']*\bcf-turnstile\b", re.IGNORECASE)),
    ("turnstile", re.compile(r"\bturnstile\s*\.\s*render\s*\(", re.IGNORECASE)),
    (
        "turnstile",
        re.compile(
            r"<iframe\b[^>]{0,1000}\bsrc\s*=\s*[\"'][^\"']*challenges\.cloudflare\.com/turnstile", re.IGNORECASE
        ),
    ),
    (
        "recaptcha",
        re.compile(
            r"<(?:iframe|script)\b[^>]{0,1000}\bsrc\s*=\s*[\"'][^\"']*(?:google\.com/recaptcha|recaptcha\.net|gstatic\.com/recaptcha)",
            re.IGNORECASE,
        ),
    ),
    ("recaptcha", re.compile(r"class\s*=\s*[\"'][^\"']*\bg-recaptcha\b", re.IGNORECASE)),
    ("hcaptcha", re.compile(r"<(?:iframe|script)\b[^>]{0,1000}\bsrc\s*=\s*[\"'][^\"']*hcaptcha\.com", re.IGNORECASE)),
    ("hcaptcha", re.compile(r"class\s*=\s*[\"'][^\"']*\bh-captcha\b", re.IGNORECASE)),
)


NATURES_WIDGET = frozenset({"turnstile", "recaptcha", "hcaptcha"})


def defi_retenu(nature: str | None, contenu_attendu: bool, page_pleine: bool = False) -> bool:
    """La règle unique (`blocage.juger` et `Sentinelle.examiner`) : un widget turnstile, recaptcha ou hcaptcha est celui
    d'un formulaire, pas un défi, quand la page de succès porte le contenu attendu de son type, ou quand c'est une
    page pleine (`page_pleine` : texte visible ≥ 600 caractères, `blocage.TEXTE_COURT` : le widget est sur une vraie
    page, pas sur une page de vérification). Toute autre nature de défi, ou un widget sans l'un ni l'autre, en est un."""
    return nature is not None and (nature not in NATURES_WIDGET or not (contenu_attendu or page_pleine))


def detecter_defi(html: str, entetes: Mapping[str, str] | None = None) -> str | None:
    """Nature de la page de défi (`arena`, `cloudflare`, `turnstile`, `recaptcha`, `hcaptcha`), ou None.

    Un **blocage** (`403`/`429` « Attention Required! | Cloudflare », « You have been blocked », erreur
    1020/1015) n'est pas un défi : `detecter_blocage` le dit (None ici). Ne fait que reconnaître : la sentinelle
    n'agit jamais sur un défi (ni clic, ni résolution)."""
    if (entetes or {}).get("cf-mitigated", "").strip().lower() == "challenge":
        return "cloudflare"
    if _ARENA.search(html):
        return "arena"
    if _FORMULAIRE_DEFI.search(html):
        return "cloudflare"
    for nature, motif in _CAPTCHAS:
        if motif.search(html):
            return nature
    if _CADRE_CLOUDFLARE.search(html):
        return "cloudflare"
    return None


# Un blocage n'est pas une vérification : le titre « Attention Required! | Cloudflare » (erreur 1020, 1010, 1012),
# « You have been blocked » (souvent un 429) ou l'erreur 1015 ne cessent pas de l'être (mesuré le 14/12/2026 :
# la page 403 « Attention Required! | Cloudflare » rend encore à 45 s et à 60 s, voir
# `docs/essais/defi-par-defaut-2026-12-14.md`). Un défi reconnu par `detecter_defi` (« Just a moment… »,
# formulaire, Turnstile, `cf-mitigated: challenge`) est une vérification, qui elle cesse en quelques secondes.
_BLOCAGES_TITRE = ("attention required", "you have been blocked")
_BLOCAGES_CODE = frozenset({"1020", "1015"})
_BLOCAGE_TEXTE = re.compile(r"you\s+have\s+been\s+blocked", re.IGNORECASE)
_CODE_CLOUDFLARE = re.compile(
    r"<span\b[^>]{0,200}\bclass\s*=\s*[\"'][^\"']*\bcf-error-code\b[^\"']*[\"'][^>]{0,100}>\s*(\d{4})\s*</span>",
    re.IGNORECASE,
)
_TITRE_HTML = re.compile(r"<title\b[^>]{0,200}>([^<]{0,500})", re.IGNORECASE)


def detecter_blocage(
    html: str,
    *,
    titre: str | None = None,
    statut: int | None = None,
    entetes: Mapping[str, str] | None = None,
) -> str | None:
    """Le motif d'un blocage Cloudflare (`statut 403, titre « … »`), ou None (vérification, page ordinaire).

    Un `403` ou un `429` dont le titre porte « Attention Required » ou « You have been blocked », dont le corps
    dit « you have been blocked » ou porte l'erreur Cloudflare 1020/1015 (`<span class="cf-error-code">`), est un
    **blocage** : la page ne cessera pas de l'être, l'attendre brûle le délai de défi (30 s, mesuré le 14/12/2026 :
    35,2 s → 0–1 s). Un `2xx`, ou une vérification que `detecter_defi` reconnaît (« Just a moment… », formulaire
    de défi, Turnstile, `challenges.cloudflare.com`, `cf-mitigated: challenge`), n'est pas un blocage : None.
    Un statut inconnu (`None`) juge sur le seul contenu. Ne fait que reconnaître : aucun clic, aucune résolution.
    """
    if statut is not None and statut not in (403, 429):
        return None
    if detecter_defi(html, entetes) is not None:
        return None
    if not titre:
        trouve = _TITRE_HTML.search(html)
        titre = trouve.group(1).strip() if trouve else ""
    titre = " ".join((titre or "").split())
    bas = titre.lower()
    code = _CODE_CLOUDFLARE.search(html)
    numero = code.group(1) if code is not None else None
    bloque = (
        any(marque in bas for marque in _BLOCAGES_TITRE)
        or _BLOCAGE_TEXTE.search(html) is not None
        or numero in _BLOCAGES_CODE
    )
    if not bloque:
        return None
    morceaux: list[str] = []
    if statut is not None:
        morceaux.append(f"statut {statut}")
    if titre:
        morceaux.append(f"titre « {titre} »")
    if numero in _BLOCAGES_CODE:
        morceaux.append(f"erreur Cloudflare {numero}")
    return ", ".join(morceaux) or "blocage Cloudflare"


# Le motif JSON que l'Arena rend à une ressource (photo, appel de données : `Accept` sans `text/html`) à la place de la
# page qu'elle sert à une navigation (`gardien._refus`). Seuls ceux d'une page de défi sont des défis ; les autres
# (`bannissement`, `fingerprinting`, `composite-differe`…) accompagnent la page de refus : un refus franc.
_MOTIFS_DEFI_ARENA = {"defi-js": "arena", "turnstile": "turnstile", "recaptcha": "recaptcha", "captcha": "captcha"}
# Le motif d'un refus qui dit que le visiteur est banni : un bannissement, à toute page de la passe.
MOTIF_BANNISSEMENT = "bannissement"
# Le motif d'un refus dont le corps n'est jamais arrivé (attendu un temps borné par le moteur) : rien n'est su.
MOTIF_NON_LU = "corps-non-lu"
# L'en-tête qui dit le motif d'une PAGE refusée (`gardien.ENTETE_REFUS`) : la page de refus, elle, est la même
# pour tous les refus. Lu en minuscules (le moteur rend les en-têtes ainsi).
ENTETE_REFUS = "x-wisp-refus"


def _motif_de_page(statut: int | None, entetes: Mapping[str, str] | None) -> str | None:
    """`MOTIF_BANNISSEMENT` pour un 403 qui porte `X-Wisp-Refus: bannissement`, sinon None."""
    if statut != 403:
        return None
    valeur = next((v for k, v in (entetes or {}).items() if k.lower() == ENTETE_REFUS), "")
    return MOTIF_BANNISSEMENT if valeur.strip().lower() == MOTIF_BANNISSEMENT else None


def motif_de_refus(corps: str) -> str | None:
    """Le motif JSON de l'Arena (`{"bloque_par": …}`, `gardien._refus`) lu dans le corps d'un refus, ou None."""
    try:
        donnees = json.loads(corps)
    except ValueError:
        return None
    motif = donnees.get("bloque_par") if isinstance(donnees, dict) else None
    return motif if isinstance(motif, str) else None


def detecter_defi_ressource(corps: str, entetes: Mapping[str, str] | None = None) -> str | None:
    """Nature du défi servi à la place d'une ressource de la page (photo, appel de données), ou None (refus franc).

    Une page de défi (`detecter_defi`), ou le motif JSON d'un défi de l'Arena : `defi-js` (la porte d'entrée) donne
    `arena` ; `turnstile`, `recaptcha`, `captcha` donnent leur nom. Tout autre corps (motif de refus, motif inconnu,
    texte quelconque) : None. Ne fait que reconnaître."""
    defi = detecter_defi(corps, entetes)
    if defi is not None:
        return defi
    motif = motif_de_refus(corps)
    return _MOTIFS_DEFI_ARENA.get(motif) if motif is not None else None


class RefusRessource(NamedTuple):
    """Un 403 reçu pour une ressource de la page (`refus_ressources` du moteur) ; `defi` : la nature du défi servi à sa
    place (`detecter_defi_ressource`), None pour un refus franc ou un corps illisible ; `motif` : le motif JSON de
    l'Arena lu dans le corps (`motif_de_refus`), `MOTIF_NON_LU` si le corps n'est jamais arrivé, sinon None."""

    adresse: str
    statut: int
    defi: str | None = None
    motif: str | None = None


@dataclass(frozen=True)
class Alerte:
    signe: str  # statut | defi | hors_site | hors_motif | page_non_conforme | echecs | porte_revenue
    detail: str
    adresse: str
    statut: int | None = None
    defi: str | None = None  # alerte `defi` d'une ressource (`examiner_ressources`) : la nature du défi
    motif: str | None = None  # refus d'une ressource : le motif lu dans son corps (`RefusRessource.motif`)

    def message(self) -> str:
        return f"signe d'alerte ({self.detail}) sur {self.adresse}"


def verdict_identite(alerte: Alerte, premiere_page: bool) -> str:
    """Ce que l'alerte veut dire pour l'identité (§ 5.5) : `banni` pour un refus franc (403) dès la première page de la
    passe, ou à toute page quand le site dit lui-même que le visiteur (ou son compte) est banni : motif `bannissement`
    lu dans le corps du refus d'une ressource ou dans l'en-tête `X-Wisp-Refus` d'une page refusée ;
    `alerte` pour tout le reste (429 et autres statuts, défi, retour à la connexion, hors site, porte revenue trop
    tôt…). Ne fait que classer : aucune requête, aucune action."""
    if alerte.signe == "statut" and alerte.statut == 403 and (premiere_page or alerte.motif == MOTIF_BANNISSEMENT):
        return "banni"
    if alerte.signe == "refus_explicite" and alerte.motif == MOTIF_BANNISSEMENT:  # `gardes.refus_explicite`
        return "banni"
    return "alerte"


class Sentinelle:
    def __init__(self, hotes: Iterable[str], *, abandons_mous: bool = True) -> None:
        """`abandons_mous` : faux en godmode : les signes 4 et 5 (pages sans leur sélecteur requis, trop
        d'échecs) ne coupent plus la passe. Les signes 1, 2, 3 et 6 (statut de refus, défi, sortie du site) restent."""
        self._hotes = tuple(hotes)
        self._abandons_mous = abandons_mous
        self._recentes: deque[str] = deque(maxlen=FENETRE)  # décisions des dernières pages lues
        self._non_conformes: dict[str, int] = defaultdict(int)  # par type : pages de suite sans `requis`

    def examiner(
        self,
        *,
        type_page: str,
        adresse: str,
        statut: int | None,
        adresse_finale: str,
        dans_le_motif: bool,
        html: str | None = None,
        entetes: Mapping[str, str] | None = None,
        contenu_attendu: bool = False,
    ) -> Alerte | None:
        """Signes 1, 3 et 2 (si le contenu est donné), avant de lire le contenu. Un 403 dont l'en-tête dit
        `bannissement` porte ce motif : un bannissement à toute page de la passe (`verdict_identite`).
        `contenu_attendu` : la page de succès porte le `requis` de son type (`blocage.contenu_attendu_present`) ; un
        widget de formulaire n'est alors pas un défi (`defi_retenu`)."""
        if statut in STATUTS_ALERTE:
            motif = _motif_de_page(statut, entetes)
            detail = f"statut {statut}" + (" (motif bannissement)" if motif else "")
            if statut == 403 and motif is None:
                # Le corps d'un 403 muet ne dit rien : les en-têtes disent au mieux qui est devant (« probable »,
                # jamais « certain »). C'est un diagnostic, pas un changement de conduite : l'alerte et l'identité
                # restent jugées comme avant.
                waf = dire_waf(entetes)
                detail += f" : WAF probable, {waf}" if waf else " : refus sans signe de WAF"
            return Alerte("statut", detail, adresse, statut, motif=motif)
        hote = (urlsplit(adresse_finale).hostname or "").lower()
        if adresse_finale.startswith("chrome-error:") or hote == "chromewebdata":
            # Chrome n'a pas chargé la page (TLS, DNS, connexion coupée) : il affiche sa propre page d'erreur, dont
            # l'adresse n'est pas un hôte du site. Ce n'est pas une sortie du site : le dire, et s'arrêter.
            return Alerte(
                "hors_site",
                f"navigation échouée : page d'erreur du navigateur ({adresse_finale}), pas une sortie du site",
                adresse,
                statut,
            )
        if not correspond(hote, self._hotes):
            return Alerte("hors_site", f"redirection vers un autre hôte : {hote or adresse_finale}", adresse, statut)
        defi = detecter_defi(html, entetes) if html is not None else None
        pleine = False
        if (
            defi in NATURES_WIDGET
            and html
            and statut is not None
            and 200 <= statut < 300
            and not contenu_attendu
        ):
            from .blocage import page_pleine  # `blocage` importe ce module : import tardif

            pleine = page_pleine(statut, html)
        if defi_retenu(
            defi, contenu_attendu, pleine
        ):  # le widget d'un formulaire, devant le contenu attendu ou sur une page pleine, n'en est pas un
            return Alerte("defi", f"page de défi ({defi})", adresse, statut)
        if not dans_le_motif:
            return Alerte(
                "hors_motif", f"adresse finale {adresse_finale} hors du motif du type « {type_page} »", adresse, statut
            )
        return None

    def examiner_ressources(self, refus: Iterable[tuple]) -> Alerte | None:
        """Un 403 reçu pour une ressource de la page (photo, appel de données) du MÊME hôte que la recette est un refus,
        comme celui de la page : les ressources d'un autre hôte (CDN, mesure) ne disent rien de ce site.

        `refus` : des `RefusRessource` (adresse, statut, nature du défi), ou des couples (adresse, statut) d'un pilote
        qui ne lit pas le corps. Un 403 dont le corps est un défi (`detecter_defi_ressource`, lu par le moteur) n'est
        pas un refus franc : alerte `defi` (jamais un bannissement, `verdict_identite`), comme le même défi servi à la
        place d'une page ; le parcours l'excuse quand c'est le défi de sa porte d'entrée et qu'elle peut être repassée.
        Du plus grave au moins grave : un refus au motif `bannissement`, un autre refus franc, un défi d'une autre
        nature, le défi de la porte de l'Arena (`arena`), puis un refus dont le corps n'est jamais arrivé
        (`MOTIF_NON_LU`) : rien n'en est su, il ne compte que seul, comme un refus franc."""
        retenu: tuple[int, RefusRessource] | None = None
        for brut in refus:
            r = RefusRessource(*brut)
            if r.statut != 403 or not correspond(urlsplit(r.adresse).hostname or "", self._hotes):
                continue
            if r.motif == MOTIF_NON_LU:
                gravite = 3
            elif r.defi is None:
                gravite = -1 if r.motif == MOTIF_BANNISSEMENT else 0
            else:
                gravite = 1 if r.defi != "arena" else 2
            if retenu is None or gravite < retenu[0]:
                retenu = (gravite, r)
        if retenu is None:
            return None
        r = retenu[1]
        if r.defi is None:
            precision = {MOTIF_BANNISSEMENT: " (motif bannissement)", MOTIF_NON_LU: " (corps non lu)"}.get(
                r.motif or "", ""
            )
            detail = f"statut 403 sur une ressource de la page{precision}"
            return Alerte("statut", detail, r.adresse, 403, motif=r.motif)
        return Alerte("defi", f"page de défi ({r.defi}) sur une ressource de la page", r.adresse, 403, r.defi)

    def noter(self, type_page: str, decision: str, adresse: str = "") -> Alerte | None:
        """Signes 4 et 5, une fois la page lue. `decision` : ok, introuvable, anormale ou echec."""
        self._recentes.append(decision)
        if decision == "anormale":
            self._non_conformes[type_page] += 1
            if self._abandons_mous and self._non_conformes[type_page] >= NON_CONFORMES_MAX:
                return Alerte(
                    "page_non_conforme",
                    f"{NON_CONFORMES_MAX} pages « {type_page} » de suite sans leur sélecteur requis",
                    adresse,
                )
        elif decision == "ok":
            self._non_conformes[type_page] = 0
        if self._abandons_mous and sum(1 for d in self._recentes if d == "echec") > ECHECS_MAX:
            return Alerte("echecs", f"plus de {ECHECS_MAX} échecs sur les {FENETRE} dernières pages", adresse)
        return None

    def rejouer(self, lignes: Iterable[Mapping[str, object]]) -> None:
        """Reprend l'historique (pages déjà lues, dans l'ordre) : la reprise ne repart pas de zéro."""
        for ligne in lignes:
            self.noter(str(ligne["type"]), str(ligne["decision"]))
