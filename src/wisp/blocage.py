"""Détecteur de blocage : une réponse HTTP (statut, en-têtes, HTML) est-elle une page de refus ?

Verdicts : `ok`, `bloque` (refus franc), `defi` (page de vérification : défi JavaScript, CAPTCHA), `limite` (trop de
requêtes), `vide` (200 sans contenu : blocage silencieux, coquille JavaScript, contenu attendu absent). Chaque verdict
porte un motif lisible et, quand il est reconnu, le fournisseur (`cloudflare`, `akamai`, `datadome`…).

Principe : un faux positif est bon marché (l'escalade `escalade.py` le rattrape en passant à un moteur plus lourd), un
faux négatif est grave (des données fausses en sortie). Dans le doute, on signale.

Trois couches, de la plus sûre à la plus fragile :
1. le statut : 403, 401, 407, 451 ; 503 (limite s'il porte `Retry-After`) ; 429 (limite) ;
2. les signatures structurelles de vrais fournisseurs (`SIGNATURES`) : elles valent seules, quelle que soit la taille de
   la page, car une page de refus peut être noyée dans une grande page ; quelques signatures, trop répandues sur des
   pages ordinaires, sont « faibles » (`FAIBLES`) et ne comptent que sur une page courte ou en erreur ; un widget
   reCAPTCHA, hCaptcha ou Turnstile compte seul, sauf si le contenu attendu de la recette est là (c'est alors le widget
   d'un formulaire), ou si la page est une page pleine (texte visible ≥ `TEXTE_COURT` : le widget est celui d'un
   formulaire sur une vraie page, pas une page de vérification). Le texte cité dans un bloc `<pre>` ou `<code>` n'est
   jamais une signature ;
3. les mots génériques (`MOTS`) seulement sur une page courte ou en erreur, puis un contrôle d'intégrité pour les
   blocages silencieux : contenu attendu de la recette absent, ou coquille vide (pas de corps, presque aucun texte,
   aucun élément de contenu).

Ce module ne fait aucune requête et n'agit sur rien : il juge. Provenance du mécanisme : `PROVENANCE.md`.
"""

from __future__ import annotations

import html as _html
import json
import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import NamedTuple

from parsel import Selector

from .infrastructure import waf_probable
from .sentinelle import _MOTIFS_DEFI_ARENA, ENTETE_REFUS, NATURES_WIDGET, defi_retenu, detecter_defi, motif_de_refus

ETATS = ("ok", "bloque", "defi", "limite", "vide")
# Les verdicts qui font monter d'un cran (`escalade.py`). `limite` ne monte pas : un moteur plus lourd ne change pas le
# débit que le site tolère, c'est le rythme (`rythme.py`) qui répond.
ESCALADE = frozenset({"bloque", "defi", "vide"})
# Plafond 6 (protocole v6) : un 403 sans signe de protection (corps et en-têtes) n'escalade plus : le verdict
# `bloque` porte `sans_montee` (ni `stealthplex` ni `navigateur` pour un refus qui ne changera pas) ; un `defi`
# ou un `bloque` signé monte comme avant. Mesuré le 15/12/2026 (`scripts/mesure_regime_rapide_plafonds.py`,
# rapport `docs/essais/regime-rapide-plafonds-2026-12-15.md`) sur 16 hôtes (4 par type) : +276,0 pages/s, IC 95 %
# [+83,3 ; +500,0], défis/403/exactitude inchangés → gardé.
SANS_MONTEE_403_MUET = True

TAILLE_MOTS_MAX = 10_000  # au-delà, en succès, les mots génériques ne comptent plus (un article les contient)
TEXTE_COURT = 600  # texte visible sous lequel une page de succès est assez pauvre pour que les mots comptent
FENETRE_MOTS = 30_000
# Un texte plus long que 2 × FENETRE_ANALYSE n'est lu en entier que par les signatures (expressions à quantificateurs
# bornés, de temps linéaire) ; tout le reste (retrait du code cité, défis génériques, texte visible, mots) ne lit que
# ses FENETRE_ANALYSE premiers et derniers caractères. Le milieu n'est donc jamais ignoré par les signatures de
# fournisseurs.
FENETRE_ANALYSE = 100_000
TAILLE_SELECTEURS_MAX = 3_000_000  # au-delà, le contenu attendu est cherché dans les 3 premiers Mo
TAILLE_INTEGRITE_MAX = 50_000  # au-delà, le contrôle de structure ne juge plus (le contenu attendu, lui, juge toujours)
TAILLE_PETITE = 5_000  # sous cette taille, un seul signe de structure suffit
STATUTS_REFUS = frozenset({401, 403, 407, 451})


@dataclass(frozen=True)
class Verdict:
    etat: str
    motif: str
    fournisseur: str | None = None
    sans_montee: bool = False  # `vide` d'un JSON attendu : un navigateur n'y changerait rien, le cran ne monte pas

    @property
    def escalade(self) -> bool:
        return self.etat in ESCALADE and not self.sans_montee

    def __str__(self) -> str:
        fournisseur = f" [{self.fournisseur}]" if self.fournisseur else ""
        return f"{self.etat}{fournisseur} : {self.motif}"


_I = re.IGNORECASE
_JOURNAL = logging.getLogger("wisp.blocage")


def _re(motif: str, drapeaux: int = _I) -> re.Pattern[str]:
    return re.compile(motif, drapeaux)


# (fournisseur, état, motif de verdict, expression, texte) ; `texte` : lue dans le texte dé-échappé (les entités HTML
# sont résolues : « Reference&#32;&#35;18… »), sinon dans le balisage tel qu'il est écrit (un balisage cité en exemple
# dans un article est échappé : `&lt;span…`, il ne doit pas devenir une signature en étant dé-échappé).
_Signature = tuple[str, str, str, re.Pattern[str], bool]
SIGNATURES: tuple[_Signature, ...] = (
    (
        "cloudflare",
        "defi",
        "script de défi Cloudflare (/cdn-cgi/challenge-platform/…/orchestrate)",
        _re(r"/cdn-cgi/challenge-platform/[^\s\"'<>]{0,100}orchestrate"),
        False,
    ),
    (
        "cloudflare",
        "bloque",
        "page d'erreur Cloudflare « Attention Required »",
        _re(r"<title>\s*Attention\s+Required!?\s*\|\s*Cloudflare"),
        False,
    ),
    (
        "akamai",
        "bloque",
        "référence d'erreur Akamai (Reference #…)",
        _re(r"Reference\s*#\s*\d+\.[0-9a-f]+\.\d+\.[0-9a-f]+"),
        True,
    ),
    ("akamai", "bloque", "page d'erreur Akamai (errors.edgesuite.net)", _re(r"errors\.edgesuite\.net"), False),
    (
        "datadome",
        "defi",
        "CAPTCHA DataDome (captcha-delivery.com)",
        _re(
            r"https?://[\w.-]{0,255}captcha-delivery\.com/|[\"']host[\"']\s*:\s*[\"'][\w.-]{0,255}captcha-delivery\.com"
        ),
        False,
    ),
    ("perimeterx", "defi", "CAPTCHA PerimeterX / HUMAN (captcha.px-cdn.net)", _re(r"captcha\.px-cdn\.net"), False),
    (
        "perimeterx",
        "bloque",
        "page « Access to This Page Has Been Blocked » (PerimeterX)",
        _re(r"Access\s+to\s+This\s+Page\s+Has\s+Been\s+Blocked"),
        True,
    ),
    ("imperva", "bloque", "page « Incapsula incident ID » (Imperva)", _re(r"Incapsula\s+incident\s+ID"), True),
    (
        "cloudfront",
        "bloque",
        "page d'erreur CloudFront (The request could not be satisfied)",
        _re(r"<title>\s*ERROR:\s*The\s+request\s+could\s+not\s+be\s+satisfied|Generated\s+by\s+cloudfront"),
        False,
    ),
    ("kasada", "defi", "défi Kasada (KPSDK)", _re(r"KPSDK\.scriptStart\s*=\s*KPSDK\.now\(\)", 0), False),
    ("shape", "defi", "script Shape Security / F5 (rst.js)", _re(r"\brst\.js\b"), False),
    ("shape", "defi", "cookie Shape Security (_imp_apg_r_)", _re(r"_imp_apg_r_"), False),
    ("reblaze", "bloque", "cookie Reblaze (rbzid)", _re(r"\brbzid\b"), False),
    (
        "",
        "bloque",
        "« blocked by network security »",
        _re(r"blocked\s+by\s+network\s+security"),
        True,
    ),
)


class TableMarqueurs(NamedTuple):
    """Les marqueurs de pages de défi ou de refus des grands fournisseurs, datés : `fortes` valent seuls (un balisage
    qu'une page ordinaire ne porte jamais) ; `faibles` (le script d'amorce que des pages ordinaires posent aussi) ne
    comptent que sur une page courte, en erreur ou sans son contenu attendu. Chaque ligne : (fournisseur, motif,
    expression lue dans le balisage). Un indice rend toujours « défi » ; sur un 404 ou un 410, le motif dit « refus
    possible » : un refus déguisé en page d'erreur, jamais affirmé."""

    date: str
    fortes: tuple[tuple[str, str, re.Pattern[str]], ...]
    faibles: tuple[tuple[str, str, re.Pattern[str]], ...]


MARQUEURS_DEFI = TableMarqueurs(
    date="2026-12-05",
    fortes=(
        ("cloudflare", "défi Cloudflare (__blnChallengeStore)", _re(r"__blnChallengeStore", 0)),
        ("cloudflare", "défi Cloudflare (checkChallengeParams)", _re(r"checkChallengeParams", 0)),
        ("cloudflare", "défi Cloudflare (_cf_chl_opt)", _re(r"_cf_chl_opt\b", 0)),
        (
            "cloudflare",
            "page « Just a moment » de Cloudflare",
            _re(r"<title>\s*Just\s+a\s+moment\.{0,3}\s*</title>"),
        ),
        ("amazon", "page « Robot Check » d'Amazon", _re(r"<title>\s*Robot\s+Check\s*</title>")),
        ("amazon", "formulaire de CAPTCHA d'Amazon (/errors/validateCaptcha)", _re(r"/errors/validateCaptcha")),
    ),
    faibles=(
        # Un jeton ou un script `cf-chl` passif se pose aussi sur des pages pleines (une page de contenu :
        # 200, 827,9 Ko) : il ne compte que sur une page courte, en erreur ou sans son contenu attendu (05/12/2026).
        ("cloudflare", "défi Cloudflare (jeton cf-chl)", _re(r"\bcf[-_]chl[-_][a-z]")),
        (
            "cloudflare",
            "script de défi Cloudflare (/cdn-cgi/challenge-platform/)",
            _re(r"/cdn-cgi/challenge-platform/"),
        ),
        ("datadome", "script DataDome (dd.js)", _re(r"datadome\.co/[^\s\"'<>]{0,100}dd\.js|/dd\.js\b")),
        ("datadome", "cookie DataDome (datadome=)", _re(r"\bdatadome\s*=")),
        ("perimeterx", "amorce PerimeterX (_pxAppId)", _re(r"_pxAppId", 0)),
        ("imperva", "cookie de session Imperva (incap_ses)", _re(r"incap_ses")),
        ("imperva", "ressource Incapsula (_Incapsula_Resource)", _re(r"_Incapsula_Resource")),
        ("shape", "amorce Shape Security (rst.js)", _re(r"rst\.js")),
        ("reblaze", "cookie Reblaze (rbzid)", _re(r"rbzid")),
    ),
)
STATUTS_PAGE_ABSENTE = frozenset({404, 410})


def _marqueur(table: Iterable[tuple[str, str, re.Pattern[str]]], balisage: str, statut: int | None) -> Verdict | None:
    for fournisseur, motif, expression in table:
        if expression.search(balisage):
            if statut in STATUTS_PAGE_ABSENTE:
                return Verdict("defi", f"refus possible, déguisé en page d'erreur : {motif}", fournisseur)
            return Verdict("defi", motif, fournisseur)
    return None


# Signatures trop répandues sur des pages ordinaires de sites protégés (le script d'amorce est posé partout) :
# elles ne comptent que sur une page courte ou en erreur, ou quand le contenu attendu est absent. Le script d'AWS WAF
# est de celles-là : posé en veille sur des pages pleines, son vrai défi est une petite page (ou porte l'en-tête
# `x-amzn-waf-action`, jugé avant).
FAIBLES: tuple[_Signature, ...] = (
    (
        "awswaf",
        "defi",
        "défi AWS WAF (AwsWafIntegration, gokuProps ou script awswaf.com) sur une page sans contenu",
        _re(r"AwsWafIntegration|window\.gokuProps|awswaf\.com/[^\s\"'<>]{0,100}(?:challenge|captcha)\.js"),
        False,
    ),
    (
        "perimeterx",
        "bloque",
        "amorce PerimeterX (_pxAppId) sur une page sans contenu",
        _re(r"window\._pxAppId\s*=", 0),
        False,
    ),
    (
        "imperva",
        "bloque",
        "ressource Incapsula (_Incapsula_Resource) sur une page sans contenu",
        _re(r"_Incapsula_Resource"),
        False,
    ),
)

# Mots génériques (couche 3) : (état, fournisseur, motif, expression). Ils figurent aussi dans des pages ordinaires :
# seulement sur une page courte ou en erreur.
_Mot = tuple[str, str, str, re.Pattern[str]]
MOTS: tuple[_Mot, ...] = (
    ("bloque", "", "« Access Denied »", _re(r"Access\s+Denied")),
    ("bloque", "", "« blocked by security »", _re(r"blocked\s+by\s+security")),
    ("bloque", "imperva", "« Request unsuccessful »", _re(r"Request\s+unsuccessful")),
    ("bloque", "", "« You have been blocked »", _re(r"You\s+have\s+been\s+blocked")),
    ("defi", "cloudflare", "« Checking your browser »", _re(r"Checking\s+your\s+browser")),
    ("defi", "cloudflare", "titre « Just a moment »", _re(r"<title>\s*Just\s+a\s+moment")),
    ("defi", "", "« verify you are human »", _re(r"verify\s+you\s+are\s+(?:a\s+)?human")),
    ("defi", "", "« Are you a robot »", _re(r"Are\s+you\s+a\s+(?:robot|human)")),
    ("defi", "", "« unusual traffic »", _re(r"unusual\s+traffic")),
    ("limite", "", "« Too Many Requests »", _re(r"Too\s+Many\s+Requests")),
    ("limite", "", "« rate limited »", _re(r"you\s+are\s+being\s+rate\s+limited|rate\s+limit\s+exceeded")),
)

_OUVRANTE_CODE = _re(r"<(pre|code)\b")
_FERMANTES_CODE = {nom: _re(rf"</{nom}\s*>") for nom in ("pre", "code")}
_OUVRANTE_SCRIPT = _re(r"<(script|style)\b")
_FERMANTES_SCRIPT = {nom: _re(rf"</{nom}\s*>") for nom in ("script", "style")}
_TITRES = _re(r"<(?:title|h1)\b[^>]{0,200}>([^<]{0,500})")
_CODE_CLOUDFLARE = _re(r"<span\s+class=[\"']cf-error-code[\"']\s*>\s*(\d{4})\s*</span>")
_CONTENU = _re(r"<(?:p|h[1-6]|article|section|li|td|a|pre)\b")
_CORPS = _re(r"<body\b")
_SCRIPT = _re(r"<script\b")


def _retirer_blocs(texte: str, ouvrante: re.Pattern[str], fermantes: Mapping[str, re.Pattern[str]]) -> str:
    """Retire du texte les blocs ouverts par `ouvrante` et fermés par la fermante du même nom, en une seule passe :
    chaque balise ouvrante est cherchée une fois, sa fermante une fois, et la lecture reprend après elle (temps
    linéaire, même sur des milliers de balises jamais fermées). Une fermante absente de tout le reste du texte est notée
    une fois pour toutes ; la balise ouvrante est alors laissée en place et le texte qui la suit reste lu (couper le
    reste du document ferait manquer une signature, un faux négatif)."""
    morceaux: list[str] = []
    position = 0
    sans_fermante: set[str] = set()
    while (ouvrir := ouvrante.search(texte, position)) is not None:
        nom = ouvrir.group(1).lower()
        if nom in sans_fermante:
            morceaux.append(texte[position : ouvrir.end()])
            position = ouvrir.end()
            continue
        fermer = fermantes[nom].search(texte, ouvrir.end())
        if fermer is None:
            sans_fermante.add(nom)
            morceaux.append(texte[position : ouvrir.end()])
            position = ouvrir.end()
            continue
        morceaux.append(texte[position : ouvrir.start()])
        morceaux.append(" ")
        position = fermer.end()
    morceaux.append(texte[position:])
    return "".join(morceaux)


def _retirer_commentaires(texte: str) -> str:
    morceaux: list[str] = []
    position = 0
    while (debut := texte.find("<!--", position)) != -1:
        fin = texte.find("-->", debut + 4)
        if fin == -1:  # commentaire jamais fermé : le navigateur le prend jusqu'à la fin du texte
            morceaux.append(texte[position:debut])
            return " ".join(morceaux)
        morceaux.append(texte[position:debut])
        position = fin + 3
    morceaux.append(texte[position:])
    return " ".join(morceaux)


def _retirer_balises(texte: str) -> str:
    """Remplace chaque `<…>` par une espace ; un `<` sans `>` après lui reste du texte. Linéaire : la recherche du `>`
    reprend après la balise trouvée."""
    morceaux: list[str] = []
    position = 0
    while (debut := texte.find("<", position)) != -1:
        fin = texte.find(">", debut)
        if fin == -1:
            break
        morceaux.append(texte[position:debut])
        morceaux.append(" ")
        position = fin + 1
    morceaux.append(texte[position:])
    return "".join(morceaux)


def _entetes(brut: Mapping[str, object] | None) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in (brut or {}).items()}


def _texte_visible(html: str) -> str:
    sans = _retirer_balises(_retirer_commentaires(_retirer_blocs(html, _OUVRANTE_SCRIPT, _FERMANTES_SCRIPT)))
    return " ".join(_html.unescape(sans).split())


def _ressemble_a_du_html(corps: str, entetes: Mapping[str, str]) -> bool:
    genre = entetes.get("content-type", "").lower()
    if "html" in genre:
        return True
    if genre:  # un autre type déclaré (JSON, XML, texte) : des données, pas une page
        return False
    debut = corps.lstrip()
    return not debut or debut.startswith("<")  # sans type déclaré : du balisage, ou rien du tout


def _est_json(corps: str) -> bool:
    debut = corps.lstrip()
    if not debut or debut[0] not in "{[":
        return False
    try:
        json.loads(debut)
    except (ValueError, RecursionError):  # un corps de milliers de `[` imbriqués n'est pas du JSON qu'on lit
        return False
    return True


def page_pleine(statut: int | None, html: str | None) -> bool:
    """Vrai si une page de succès (2xx) est une page pleine : son texte visible atteint `TEXTE_COURT` (lu sur la page
    entière, bornée comme les sélecteurs). Un widget reCAPTCHA, hCaptcha ou Turnstile sur une page pleine est celui
    d'un formulaire, pas un défi (relevé sur billetweb, Nuxt : widget invisible de reCAPTCHA v3 sous 7 641 caractères
    visibles)."""
    if statut is None or not 200 <= statut < 300 or not html:
        return False
    return len(_texte_visible(html[:TAILLE_SELECTEURS_MAX])) >= TEXTE_COURT


def _selecteurs_valides(attendu: Iterable[str] | str | None) -> list[str]:
    if attendu is None:
        return []
    return [attendu] if isinstance(attendu, str) else [s for s in attendu if s]


def _contenu_attendu(html: str, attendu: list[str]) -> bool | None:
    """Vrai si l'un des sélecteurs trouve un élément, faux si aucun, None si aucun sélecteur n'est utilisable."""
    try:
        racine = Selector(text=html or "<html></html>")
    except Exception:  # noqa: BLE001 — un HTML illisible n'est pas un blocage de plus : le contrôle de structure suivra
        return None
    utilisables = 0
    for selecteur in attendu:
        try:
            trouves = racine.css(selecteur)
        except Exception:  # noqa: BLE001 — sélecteur de recette invalide : ignoré ici (la recette le refuse ailleurs)
            continue
        utilisables += 1
        if trouves:
            return True
    return False if utilisables else None


def contenu_attendu_present(
    statut: int | None,
    html: str | None,
    requis: str | None,
    contenu_json: Callable[[str], bool] | None = None,
) -> bool:
    """La page de succès (2xx) porte-t-elle le contenu attendu de son type ? (même lecture que `juger`) : le `requis`,
    ou, pour un type dont les enregistrements se lisent en JSON, le bloc JSON (`contenu_json`)."""
    if (not requis and contenu_json is None) or statut is None or not 200 <= statut < 300:
        return False
    corps = html or ""
    # le bloc JSON se lit sur le corps entier : `json_embarque` se borne lui-même (5 Mo), et le bloc est souvent en fin
    return _contenu_attendu(corps[:TAILLE_SELECTEURS_MAX], _selecteurs_valides(requis)) is True or (
        contenu_json is not None and contenu_json(corps)
    )


_SCRIPT_DEFI_AWSWAF = 'html > head > script[src*=".awswaf.com/"]'
_CONTENEUR_DEFI_AWSWAF = "html > body > #challenge-container"


def _defi_awswaf_de_structure(corps: str) -> bool:
    """Une page de défi AWS WAF, quelle que soit sa taille : son en-tête charge le script `challenge.js` ou
    `captcha.js` d'AWS WAF et son conteneur `#challenge-container` est un enfant direct du corps. Une page ordinaire qui
    charge seulement le script d'intégration n'en est pas une. L'analyse ne se lance que si les deux marques sont dans
    le texte (une recherche de sous-chaîne, linéaire) ; la page est lue sur ses premiers `TAILLE_SELECTEURS_MAX`."""
    if "awswaf.com/" not in corps or "challenge-container" not in corps:
        return False
    try:
        racine = Selector(text=corps[:TAILLE_SELECTEURS_MAX])
        scripts = racine.css(_SCRIPT_DEFI_AWSWAF).xpath("@src").getall()
        return any(s.endswith(("/challenge.js", "/captcha.js")) for s in scripts) and bool(
            racine.css(_CONTENEUR_DEFI_AWSWAF)
        )
    except Exception:  # noqa: BLE001 — un HTML illisible n'est pas un défi de plus : les autres contrôles jugent
        return False


def blocs_absents(statut: int | None, html: str | None, selecteur: str | None) -> bool:
    """Vrai si la page de succès (2xx) n'a aucun bloc répété de ce sélecteur (`similaires` ou `lignes` d'une règle
    d'enregistrements). Faux dès qu'un bloc est là, ou que le sélecteur est inutilisable : dans le doute, on ne dit
    rien."""
    if not selecteur or statut is None or not 200 <= statut < 300 or not html:
        return False
    return _contenu_attendu(html[:TAILLE_SELECTEURS_MAX], [selecteur]) is False


# Signatures portées par une balise (formulaire, titre, conteneur) : cherchées à partir d'un littéral rare, puis la
# balise qui le précède est vérifiée sur un texte court. Une expression « `<form` puis n'importe quoi jusqu'à `>` »
# lancée sur une page de millions de `<form ` sans `>` serait lente ; ici chaque littéral est cherché une fois, et au
# plus OCCURRENCES_MAX fois vérifié.
OCCURRENCES_MAX = 200
_FORM_DEFI = _re(r"<form\b[^>]{0,2000}")
_TITRE = _re(r"<(?:title|h[1-3])\b[^>]{0,2000}>[^<]*")
_DIV_PX = _re(r"<div\b[^>]{0,2000}\bid\s*=\s*[\"']px-captcha[\"'][^>]{0,2000}")
_LITTERAL_JETON_CLOUDFLARE = re.compile(r"__cf_chl_f_tk=")
_LITTERAL_PX = _re(r"\bid\s*=\s*[\"']px-captcha[\"']")
_LITTERAL_PARDON = _re(r"Pardon\s+Our\s+Interruption")
_LITTERAL_SUCURI = _re(r"Sucuri\s+WebSite\s+Firewall")


def _balise_avant(texte: str, position: int, motif: re.Pattern[str]) -> re.Match[str] | None:
    """La balise ouverte juste avant `position` (la dernière `<` avant elle), si elle correspond en entier à `motif`
    et que `position` tombe dans son texte : lecture sur au plus quelques milliers de caractères."""
    debut = texte.rfind("<", max(0, position - 3000), position)
    if debut == -1:
        return None
    return motif.fullmatch(texte, debut, position)


def _signatures_de_balises(texte: str) -> Verdict | None:
    for occurrence, _ in zip(_LITTERAL_JETON_CLOUDFLARE.finditer(texte), range(OCCURRENCES_MAX), strict=False):
        debut = texte.rfind("<", max(0, occurrence.start() - 2000), occurrence.start())
        balise = _FORM_DEFI.match(texte, debut) if debut != -1 else None
        if balise is not None and "challenge-form" in balise.group(0) and balise.end() > occurrence.start():
            return Verdict("defi", "formulaire de défi Cloudflare (__cf_chl_f_tk)", "cloudflare")
    for occurrence, _ in zip(_LITTERAL_PARDON.finditer(texte), range(OCCURRENCES_MAX), strict=False):
        if _balise_avant(texte, occurrence.start(), _re(r"<(?:title|h[1-3])\b[^>]{0,2000}>\s*")) is not None:
            return Verdict("defi", "interstitiel « Pardon Our Interruption »", "akamai")
    for occurrence, _ in zip(_LITTERAL_PX.finditer(texte), range(OCCURRENCES_MAX), strict=False):
        debut = texte.rfind("<", max(0, occurrence.start() - 2000), occurrence.start())
        if debut != -1 and _DIV_PX.match(texte, debut) is not None:
            return Verdict("defi", "conteneur de CAPTCHA PerimeterX (px-captcha)", "perimeterx")
    for occurrence, _ in zip(_LITTERAL_SUCURI.finditer(texte), range(OCCURRENCES_MAX), strict=False):
        if _balise_avant(texte, occurrence.start(), _TITRE_SUCURI) is not None:
            return Verdict("bloque", "pare-feu Sucuri", "sucuri")
    return None


_TITRE_SUCURI = _re(r"<(?:title|h[1-3])\b[^>]{0,2000}>[^<]{0,500}")


def _signature(table: Iterable[_Signature], balisage: str, texte: str) -> Verdict | None:
    for fournisseur, etat, motif, expression, dans_le_texte in table:
        if expression.search(texte if dans_le_texte else balisage):
            return Verdict(etat, motif, fournisseur or None)
    return None


def _mot_generique(texte: str, balisage: str, longueur_visible: int, taille: int, en_erreur: bool) -> Verdict | None:
    if not en_erreur and taille >= TAILLE_MOTS_MAX:
        return None
    fenetre = texte[:FENETRE_MOTS]
    titres = " ".join(_TITRES.findall(balisage))
    for etat, fournisseur, motif, expression in MOTS:
        if expression.search(fenetre) and (en_erreur or longueur_visible < TEXTE_COURT or expression.search(titres)):
            return Verdict(etat, f"mot générique {motif}", fournisseur or None)
    return None


def _structure(corps: str, taille: int) -> str | None:
    """Les signes d'une coquille vide (couche 3) : le motif, ou None si la page tient debout."""
    visible = _texte_visible(corps)
    signes = []
    if not _CORPS.search(corps):
        signes.append("pas de corps")
    if len(visible) < 50:
        signes.append(f"{len(visible)} caractères de texte")
    if not _CONTENU.search(corps):
        signes.append("aucun élément de contenu")
        if _SCRIPT.search(corps) and len(visible) < 100:
            signes.append("coquille de scripts")
    if len(signes) >= 2 or (len(signes) == 1 and taille < TAILLE_PETITE):
        return "page vide : " + ", ".join(signes)
    return None


def juger(
    statut: int | None,
    entetes: Mapping[str, object] | None,
    html: str | None,
    *,
    attendu: Iterable[str] | str | None = None,
    integrite: bool = True,
    contenu_json: Callable[[str], bool] | None = None,
) -> Verdict:
    """Le verdict sur une réponse. `attendu` : les sélecteurs CSS dont l'un au moins doit se trouver dans une vraie page
    (le `requis` de la recette) ; `contenu_json` : pour un type de page lu en JSON, dit si le bloc JSON attendu est
    dans le texte de la page (il vaut contenu attendu, et son absence est un contenu attendu absent) ;
    `integrite=False` : ne pas juger le vide (robots.txt). Ne lève jamais : une erreur
    interne du détecteur est journalisée et rendue comme un refus (un faux positif est bon marché, une exception
    ferait redemander la page)."""
    try:
        return _juger(statut, entetes, html, attendu=attendu, integrite=integrite, contenu_json=contenu_json)
    except Exception:  # noqa: BLE001 — filet de sécurité : ce module tourne sur chaque réponse de chaque moteur
        _JOURNAL.exception("juger : erreur interne, la réponse est traitée comme un refus")
        return Verdict("bloque", "page illisible par le détecteur (erreur interne)")


def _juger(
    statut: int | None,
    entetes: Mapping[str, object] | None,
    html: str | None,
    *,
    attendu: Iterable[str] | str | None = None,
    integrite: bool = True,
    contenu_json: Callable[[str], bool] | None = None,
) -> Verdict:
    """Voir `juger`."""
    en = _entetes(entetes)
    corps = html or ""
    taille = len(corps)

    def muet(verdict: Verdict) -> Verdict:
        """403 muet : un 403 `bloque` sans fournisseur ni protection en en-tête ne monte plus
        (`SANS_MONTEE_403_MUET`)."""
        if SANS_MONTEE_403_MUET and statut == 403 and verdict.etat == "bloque" and not verdict.fournisseur:
            if waf_probable(en) is None:
                return Verdict(verdict.etat, verdict.motif, verdict.fournisseur, sans_montee=True)
        return verdict

    # Couche 0 : ce que dit la réponse hors du corps.
    if en.get("cf-mitigated", "").strip().lower() == "challenge":
        return Verdict("defi", "en-tête cf-mitigated: challenge", "cloudflare")
    if (
        statut == 429 and "x-kpsdk-ct" in en
    ):  # Kasada refuse ainsi un client sans preuve JavaScript : un défi, pas un débit
        return Verdict("defi", "429 avec l'en-tête x-kpsdk-ct (défi Kasada)", "kasada")
    refus = en.get(ENTETE_REFUS, "").strip()
    if refus:
        return Verdict("bloque", f"refus annoncé par le site ({refus})")
    action = en.get("x-amzn-waf-action", "").strip().lower()
    if action in ("captcha", "challenge"):
        return Verdict("defi", f"en-tête x-amzn-waf-action: {action}", "awswaf")
    if action == "block":
        return Verdict("bloque", "en-tête x-amzn-waf-action: block", "awswaf")

    # Un corps JSON de refus (motif rendu par un site de test) : défi pour un motif de défi, refus franc sinon.
    try:
        motif_json = motif_de_refus(corps) if corps else None
    except RecursionError:
        motif_json = None
    if motif_json is not None:
        nature = _MOTIFS_DEFI_ARENA.get(motif_json)
        if nature is not None:
            return Verdict("defi", f"défi motivé « {motif_json} »")
        return muet(Verdict("bloque", f"refus motivé « {motif_json} »"))

    # Couche 2 : signatures de fournisseurs, hors blocs de code cité.
    retire = lambda t: _retirer_blocs(t, _OUVRANTE_CODE, _FERMANTES_CODE)  # noqa: E731
    if taille <= 2 * FENETRE_ANALYSE:
        balisage = borne = retire(corps)
    else:
        tete, queue = retire(corps[:FENETRE_ANALYSE]), retire(corps[-FENETRE_ANALYSE:])
        borne = tete + " " + queue
        balisage = tete + " " + corps[FENETRE_ANALYSE:-FENETRE_ANALYSE] + " " + queue
    texte = _html.unescape(balisage) if "&" in balisage else balisage
    verdict = (
        _signature(SIGNATURES, balisage, texte)
        or _marqueur(MARQUEURS_DEFI.fortes, balisage, statut)
        or _signatures_de_balises(balisage)
    )
    if verdict is not None:
        return muet(verdict)
    if _defi_awswaf_de_structure(corps):
        return Verdict("defi", "défi AWS WAF (structure de la page : script de défi et conteneur du corps)", "awswaf")
    code = _CODE_CLOUDFLARE.search(balisage)
    if code is not None:
        numero = code.group(1)
        if numero == "1015":
            return Verdict("limite", "erreur Cloudflare 1015 (limitation de débit)", "cloudflare")
        return Verdict("bloque", f"erreur Cloudflare {numero}", "cloudflare")

    succes = statut is not None and 200 <= statut < 300
    en_erreur = statut is not None and statut >= 400
    contenu = _contenu_attendu(corps[:TAILLE_SELECTEURS_MAX], _selecteurs_valides(attendu)) if succes else None
    if succes and contenu_json is not None:  # type lu en JSON : le bloc est un contenu attendu, son absence aussi
        contenu = contenu is True or contenu_json(corps)  # corps entier : le bloc est souvent en fin de page
    sans_contenu_attendu = contenu is False

    nature = detecter_defi(borne, en) if corps else None
    # Le texte visible d'une page qui porte un widget : lu sur la page entière (le découpage `borne` peut couper un
    # `<style>` en deux et prendre sa CSS pour du texte), borné comme les sélecteurs.
    visible_page = (
        _texte_visible(corps[:TAILLE_SELECTEURS_MAX]) if nature in NATURES_WIDGET and succes and not contenu else ""
    )
    pleine = len(visible_page) >= TEXTE_COURT
    if defi_retenu(
        nature, bool(succes and contenu), pleine
    ):  # le widget d'un formulaire, devant le contenu attendu ou sur une page pleine, n'en est pas un
        if nature in NATURES_WIDGET:
            return Verdict("defi", f"widget {nature} dans la page", nature)
        return Verdict("defi", f"page de défi ({nature})", None if nature == "arena" else nature)
    # Le widget d'un formulaire sur une page pleine est écarté, et le verdict le dit : c'est un widget de formulaire
    # (reCAPTCHA v3 invisible sur billetweb, 7 641 caractères visibles), pas une page de vérification.
    ecarte = (
        f" (widget {nature} écarté : la page est pleine, {len(visible_page)} caractères visibles)" if pleine else ""
    )

    # Un 429 (ou un 503 qui porte Retry-After) est une limite de débit, quelle que soit la signature que son corps
    # porte : le respect du rythme prime sur la détection d'un défi. Le script de mesure Cloudflare d'une page
    # ordinaire (__CF$cv$params) est servi aussi sur les pages d'erreur ; un 429 Kasada (en-tête x-kpsdk-ct) est déjà
    # parti en défi plus haut.
    if statut == 429 or (statut == 503 and "retry-after" in en):
        return Verdict("limite", f"statut {statut}" + (" avec Retry-After" if statut == 503 else ""))

    # Texte visible, utile aux signatures faibles et aux mots génériques.
    visible = _texte_visible(borne)
    courte = taille < TAILLE_MOTS_MAX and len(visible) < TEXTE_COURT
    page_attendue = bool(succes and contenu)  # un 2xx qui porte son contenu attendu n'est pas une page de défi
    for fournisseur, etat, motif, expression, _ in FAIBLES:
        if ((courte and not page_attendue) or en_erreur or sans_contenu_attendu) and expression.search(balisage):
            return Verdict(etat, motif, fournisseur)
    if (courte and not page_attendue) or en_erreur or sans_contenu_attendu:
        verdict = _marqueur(MARQUEURS_DEFI.faibles, balisage, statut)
        if verdict is not None:
            return verdict

    # Couche 3, mots génériques : sur une page en erreur, courte, ou dont le titre les porte.
    mot = _mot_generique(texte, borne, len(visible), taille, en_erreur)
    if mot is not None and mot.etat == "defi":
        return mot
    if mot is not None and (en_erreur or not (succes and contenu)):
        return muet(mot)
    if statut in STATUTS_REFUS or statut == 503:
        genre = "avec du HTML" if _ressemble_a_du_html(corps, en) and corps.strip() else "sans page"
        if statut == 403:
            # Le corps n'a rien dit : les en-têtes disent au mieux qui est devant. Un CDN devant l'origine n'est pas
            # forcément la cause du refus, d'où « probable » (docs/analyse-403.md) ; `etat` et `escalade` ne changent
            # pas, seul le diagnostic s'en trouve précisé (journal de l'escalade, mémoire, `resume.json`).
            waf = waf_probable(en)
            if waf is not None:
                return Verdict("bloque", f"statut 403 : WAF probable, {waf[0]} (en-tête {waf[1]}) {genre}", waf[0])
            return muet(Verdict("bloque", f"statut 403 : refus sans signe de WAF, {genre}"))
        return Verdict("bloque", f"statut {statut} {genre}")

    # Type de page `reponse: json` : une réponse de succès est du JSON avec au moins un élément, ou elle est vide
    # (jamais escaladée : un navigateur ne rend pas plus de JSON ; un refus ou un défi l'ont été plus haut).
    if succes and getattr(contenu_json, "reponse", False):
        if contenu:
            return Verdict("ok", "JSON attendu présent")
        return Verdict("vide", "JSON attendu absent, illisible ou sans élément", sans_montee=True)

    # Pas une réponse de succès : rien d'autre à juger (redirection, 404, 410, erreur serveur : le parcours les traite).
    if not succes or statut in (204, 205):
        return Verdict("ok", f"statut {statut} : pas un blocage" if statut else "sans statut : rien à juger")

    # Contrôle d'intégrité (blocages silencieux), sur une page de succès.
    if not integrite and not corps.strip():
        return Verdict("ok", "corps vide admis (ressource sans page)")
    if corps.strip() and (_est_json(corps) or not _ressemble_a_du_html(corps, en)):
        return Verdict("ok", "données (JSON, XML ou texte), pas une page")
    if not corps.strip():
        if "html" not in en.get("content-type", "html").lower():
            return Verdict("ok", "corps vide d'un contenu qui n'est pas une page")
        return Verdict("vide", "corps vide")
    if contenu is True:
        return Verdict("ok", "contenu attendu présent")
    if contenu is False:
        absent = _selecteurs_valides(attendu) + (["bloc JSON"] if contenu_json is not None else [])
        return Verdict("vide", "contenu attendu absent : " + ", ".join(absent))
    if integrite and taille < TAILLE_INTEGRITE_MAX:
        motif = _structure(corps, taille)
        if motif is not None:
            return Verdict("vide", motif)
    return Verdict("ok", "aucun signe de blocage" + ecarte)
