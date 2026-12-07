"""Le JSON que la page livre déjà dans son HTML, lu sans navigateur et sans jamais exécuter de JavaScript.

Cinq formes de bloc, désignées par un texte (`valider_bloc`) :

- `ld+json` : les `<script type="application/ld+json">` ; la valeur est la liste de leurs contenus (un tableau
  racine est aplati) ;
- `next_data` : `<script id="__NEXT_DATA__" type="application/json">` ;
- `etat:NOM` : une affectation `window.NOM = {…}` ou `window.NOM = […]` dans un script ;
- `variable:NOM` : `var NOM = […]` (ou `let`, `const`) dans un script ;
- `reponse` : le corps tout entier de la réponse, quand c'est du JSON et non une page (type de page `reponse: json`,
  `lire_reponse`).

Rien n'est exécuté : le bloc est découpé à crochets et accolades équilibrés en respectant les chaînes, puis décodé
par `json.loads`. Un littéral JavaScript qui n'est pas du JSON (apostrophes, clés sans guillemets, virgule finale,
échappements `\\xHH`) est normalisé jeton par jeton ; tout ce qui n'est pas un littéral sans ambiguïté
(`undefined`, `NaN`, appel de fonction, opérateur, commentaire, gabarit entre accents graves…) est écarté, avec un
motif lisible (`Lecture.ecartes`). Le HTML est hostile par hypothèse : la page n'est lue que sur ses
`TAILLE_MAX` premiers caractères, l'imbrication est plafonnée à `PROFONDEUR_MAX`, et chaque balayage est linéaire.

Un chemin (`evaluer`) est une suite de clés séparées par des points, d'indices `[n]` et de `[*]` (tous les
éléments) : `author.name`, `tags[*]`, `[*].@graph[*]`. Une clé ne contient ni `.`, ni crochet, ni espace.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

TAILLE_MAX = 5_000_000  # caractères lus d'une page ; au-delà, le reste est ignoré (et le motif le dit)
MEMOIRE_REPONSE_MAX = 1_000_000  # un corps JSON plus long n'est pas gardé en mémoire d'une lecture à l'autre
NORMALISER_MAX = 1_000_000  # caractères d'un bloc qui n'est pas du JSON et qu'on accepte de normaliser (littéral JS)
PROFONDEUR_MAX = 100  # imbrication de crochets et d'accolades acceptée
TENTATIVES_MAX = 20  # affectations d'un même nom essayées dans une page
LONGUEUR_BALISE_MAX = 2_000  # une balise `<script …>` plus longue n'est pas lue

_ETOILE = "*"

BLOC_REPONSE = "reponse"  # le corps de la réponse est lui-même le JSON (type de page `reponse: json`)
REPONSE_MAX = 20_000_000  # caractères d'un corps JSON lu en entier (une réponse de données, pas une page)
BLOC_MICRODONNEES = "microdata"  # les `itemscope` de la page, lus comme des objets (`microdonnees.py`)
_RE_BLOC = re.compile(rf"ld\+json|next_data|{BLOC_REPONSE}|{BLOC_MICRODONNEES}|(?:etat|variable):[A-Za-z_$][\w$]*")
_RE_SCRIPT = re.compile(r"<script\b", re.IGNORECASE)
_RE_FIN_SCRIPT = re.compile(r"</script", re.IGNORECASE)
_RE_TYPE = re.compile(r"""(?<![\w-])type\s*=\s*["']?([^"'\s>]+)""", re.IGNORECASE)
_RE_ID = re.compile(r"""(?<![\w-])id\s*=\s*["']?([^"'\s>]+)""", re.IGNORECASE)

# Balayage : une chaîne entière, un crochet ou une accolade, une suite de tout le reste, ou un guillemet seul (chaîne
# non terminée) ou un accent grave (gabarit JavaScript).
_RE_BALAYAGE = re.compile(
    r"\"[^\"\\]*(?:\\.[^\"\\]*)*\"|'[^'\\]*(?:\\.[^'\\]*)*'|[\[\]{}]|[^\[\]{}\"'`]+|[\"'`]", re.DOTALL
)
# Normalisation : chaîne, ponctuation, espaces, nombre JSON, identifiant, ou autre chose (écarté).
_RE_JETON = re.compile(
    r"(?P<chaine>\"[^\"\\]*(?:\\.[^\"\\]*)*\"|'[^'\\]*(?:\\.[^'\\]*)*')"
    r"|(?P<ponct>[\[\]{},:])"
    r"|(?P<espace>\s+)"
    r"|(?P<nombre>-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)"
    r"|(?P<ident>[A-Za-z_$][\w$]*)"
    r"|(?P<autre>.)",
    re.DOTALL,
)
_RE_ECHAPPEMENT = re.compile(r"\\(.)", re.DOTALL)
_ECHAPPEMENTS_JSON = frozenset('"\\/bfnrtu')


class ErreurChemin(ValueError):
    """Chemin illisible : le message dit pourquoi."""


class _Ecarte(Exception):
    """Un bloc qui ne se lit pas ; le message est le motif."""


@dataclass(frozen=True)
class Lecture:
    """Ce que dit une page pour un bloc : sa valeur décodée, et les motifs des blocs trouvés mais écartés."""

    valeur: Any = None
    trouve: bool = False
    ecartes: tuple[str, ...] = ()


# ═══ Désignation et chemins ═══════════════════════════════════════════════════════════════════════


def valider_bloc(bloc: str) -> str:
    """Contrôle la désignation d'un bloc : `ld+json`, `microdata`, `next_data`, `etat:NOM`, `variable:NOM` ou
    `reponse`."""
    if not isinstance(bloc, str) or not _RE_BLOC.fullmatch(bloc):
        raise ValueError(
            f"bloc « {bloc} » : ld+json, microdata, next_data, etat:NOM (window.NOM = …), variable:NOM (var NOM = …) "
            f"ou {BLOC_REPONSE} (le corps de la réponse) attendu"
        )
    return bloc


@dataclass(frozen=True)
class DeType:
    """Étape `[@type=Apartment]` : parmi les éléments (ou les objets d'un `@graph`), ceux dont le `@type` est ce nom
    (la casse et le début d'adresse `https://schema.org/` ne comptent pas). `[@type=Apartment|House]` : l'un ou l'autre
    (les fiches d'un même site ne portent pas toutes le même type de bien)."""

    nom: str

    def convient(self, objet: Any) -> bool:
        genre = objet.get("@type") if isinstance(objet, dict) else None
        genres = genre if isinstance(genre, list) else [genre]
        voulus = {v.lower() for v in self.nom.split("|")}
        return any(isinstance(g, str) and g.rsplit("/", 1)[-1].lower() in voulus for g in genres)

    def parmi(self, noeud: Any, profondeur: int = 0) -> list[Any]:
        if isinstance(noeud, list):
            return [x for e in noeud for x in self.parmi(e, profondeur + 1)] if profondeur < 2 else []
        if self.convient(noeud):
            return [noeud]
        graphe = noeud.get("@graph") if isinstance(noeud, dict) else None
        return [e for e in graphe if self.convient(e)] if isinstance(graphe, list) else []


def analyser_chemin(chemin: str) -> tuple[str | int | DeType, ...]:
    """Les étapes d'un chemin : clés (texte), indices (entier), `*` (tous les éléments) et `@type=Nom` (les objets de ce
    type schema.org). `ErreurChemin` sinon."""
    if not isinstance(chemin, str) or not chemin:
        raise ErreurChemin("chemin vide")
    etapes: list[str | int | DeType] = []
    i, n = 0, len(chemin)
    while i < n:
        c = chemin[i]
        if c == "[":
            fin = chemin.find("]", i)
            if fin < 0:
                raise ErreurChemin(f"chemin « {chemin} » : crochet non fermé")
            contenu = chemin[i + 1 : fin]
            if contenu == _ETOILE:
                etapes.append(_ETOILE)
            elif contenu.isascii() and contenu.isdigit():
                etapes.append(int(contenu))
            elif contenu.startswith("@type=") and re.fullmatch(r"[\w.:/|-]+", contenu[6:]):
                etapes.append(DeType(contenu[6:]))
            else:
                raise ErreurChemin(f"chemin « {chemin} » : « [{contenu}] » n'est ni un indice, ni [*], ni [@type=Nom]")
            i = fin + 1
        else:
            if c == ".":
                if not etapes:
                    raise ErreurChemin(f"chemin « {chemin} » : point en tête")
                i += 1
            debut = i
            while i < n and chemin[i] not in ".[":
                i += 1
            nom = chemin[debut:i]
            if not nom or "]" in nom or any(ch.isspace() for ch in nom):
                raise ErreurChemin(f"chemin « {chemin} » : clé « {nom} » vide ou illisible")
            etapes.append(nom)
        if i < n and chemin[i] not in ".[":
            raise ErreurChemin(f"chemin « {chemin} » : « {chemin[i]} » inattendu après un crochet")
    return tuple(etapes)


def evaluer(valeur: Any, chemin: str | tuple[str | int | DeType, ...], *, garder_les_null: bool = False) -> list[Any]:
    """Les valeurs que le chemin désigne dans `valeur` (liste vide si rien ; `null` n'est jamais rendu, sauf si
    `garder_les_null` : il sert à distinguer une clé présente et vide d'une clé absente)."""
    etapes = analyser_chemin(chemin) if isinstance(chemin, str) else chemin
    courants = [valeur]
    for etape in etapes:
        suivants: list[Any] = []
        for noeud in courants:
            if isinstance(etape, DeType):
                suivants.extend(etape.parmi(noeud))
            elif etape == _ETOILE:
                if isinstance(noeud, list):
                    suivants.extend(noeud)
            elif isinstance(etape, int):
                if isinstance(noeud, list) and etape < len(noeud):
                    suivants.append(noeud[etape])
            elif isinstance(noeud, dict) and etape in noeud:
                suivants.append(noeud[etape])
        courants = suivants
    return courants if garder_les_null else [v for v in courants if v is not None]


def _est_vide(valeur: Any) -> bool:
    return (
        valeur is None or (isinstance(valeur, str) and not valeur.strip()) or (isinstance(valeur, list) and not valeur)
    )


def vide_dans_la_source(valeur: Any, chemin: str | tuple[str | int | DeType, ...]) -> bool:
    """Vrai quand la **clé existe** à ce chemin et que sa valeur est vide (`""`, `null`, liste vide) : c'est la source
    qui ne donne rien. Une clé absente (ou dont le parent manque) n'est pas un vide de la source : le chemin peut être
    faux, le champ reste « non lu ». Un zéro, un faux, un objet ne sont pas des vides."""
    try:
        trouvees = evaluer(valeur, chemin, garder_les_null=True)
    except ValueError:
        return False
    return bool(trouvees) and all(_est_vide(v) for v in trouvees)


def sous_elements(elements: list[Any], chemin: str) -> list[dict[str, Any]]:
    """Les sous-éléments que `chemin` désigne dans chaque élément (`variants[*]`), chacun gardant son élément sous
    la clé
    `parent` : un enregistrement par variante, qui lit le titre de son produit (`parent.title`) et son propre prix."""
    return [{**sous, "parent": e} for e in elements for sous in evaluer(e, chemin) if isinstance(sous, dict)]


# ═══ Décodage d'un bloc ═══════════════════════════════════════════════════════════════════════════


def _refuser_constante(nom: str) -> Any:
    raise ValueError(f"constante « {nom} » hors JSON")


def _charger(texte: str) -> Any:
    try:
        return json.loads(texte, strict=False, parse_constant=_refuser_constante)
    except RecursionError as erreur:
        raise ValueError("imbrication trop profonde") from erreur


def _echappement(trouve: re.Match[str]) -> str:
    c = trouve.group(1)
    if c in _ECHAPPEMENTS_JSON:
        return trouve.group(0)
    if c == "'":
        return "'"
    raise _Ecarte(f"échappement « \\{c} » ambigu")


def _chaine_json(litteral: str) -> str:
    """Une chaîne JavaScript (entre `"` ou `'`) en chaîne JSON."""
    corps = litteral[1:-1]
    if litteral[0] == "'":
        corps = corps.replace('"', '\\"') if "\\" not in corps else _guillemets_doubles(corps)
    corps = re.sub(r"\\x([0-9A-Fa-f]{2})", r"\\u00\1", corps) if "\\x" in corps else corps
    corps = _RE_ECHAPPEMENT.sub(_echappement, corps) if "\\" in corps else corps
    return f'"{corps}"'


def _guillemets_doubles(corps: str) -> str:
    """Dans une chaîne à apostrophes, protège les `"` bruts sans toucher aux `\\"` déjà échappés."""
    sortie, i = [], 0
    while i < len(corps):
        c = corps[i]
        if c == "\\" and i + 1 < len(corps):
            sortie.append(corps[i : i + 2])
            i += 2
            continue
        sortie.append('\\"' if c == '"' else c)
        i += 1
    return "".join(sortie)


def _normaliser(source: str) -> str:
    """Un littéral JavaScript en JSON, sans rien deviner : `_Ecarte` dès qu'un jeton n'est pas un littéral."""
    if len(source) > NORMALISER_MAX:
        raise _Ecarte("bloc trop gros pour un littéral JavaScript")
    # Les jetons se lisent en flux : le jeton courant, le précédent et le suivant suffisent, jamais la liste entière.
    flux = ((m.lastgroup, m.group()) for m in _RE_JETON.finditer(source) if m.lastgroup != "espace")
    sortie: list[str] = []
    precedent: str | None = None
    courant = next(flux, None)
    while courant is not None:
        genre, texte = courant
        suite = next(flux, None)
        suivant = suite[1] if suite is not None else ""
        if genre == "chaine":
            sortie.append(_chaine_json(texte))
        elif genre == "ident":
            if texte in ("true", "false", "null"):
                sortie.append(texte)
            elif suivant == ":" and precedent is not None and precedent in "{,":
                sortie.append(f'"{texte}"')  # clé sans guillemets
            else:
                raise _Ecarte(f"identifiant JavaScript « {texte} » : pas un littéral")
        elif genre == "autre":
            raise _Ecarte(f"jeton « {texte} » : pas un littéral JSON ni JavaScript simple")
        elif genre == "ponct" and texte in "]}" and sortie and sortie[-1] == ",":
            sortie[-1] = texte  # virgule finale
        else:
            sortie.append(texte)
        precedent, courant = texte, suite
    return "".join(sortie)


class _Budget:
    """Les caractères que tous les `_decouper` d'une même lecture ont le droit de balayer : sans lui, 200 affectations
    jamais fermées feraient balayer 200 fois la page."""

    def __init__(self, caracteres: int) -> None:
        self.reste = caracteres

    @property
    def epuise(self) -> bool:
        return self.reste <= 0


MOTIF_BUDGET = "budget de lecture épuisé (page trop dense en affectations jamais fermées)"


def _decouper(texte: str, debut: int, budget: _Budget | None = None) -> int:
    """Position de la fin (exclue) du tableau ou de l'objet qui commence à `debut`, crochets et accolades équilibrés,
    chaînes respectées. `_Ecarte` si non fermé, mal apparié, trop profond, s'il contient un gabarit, ou si le
    `budget` commun est épuisé (les caractères balayés, même en vain, lui sont retirés)."""
    pile: list[str] = []
    fermant = {"[": "]", "{": "}"}
    limite = len(texte) if budget is None else min(len(texte), debut + max(budget.reste, 0))
    position = debut
    try:
        for trouve in _RE_BALAYAGE.finditer(texte, debut, limite):
            position = trouve.end()
            jeton = trouve.group()
            if jeton in fermant:
                pile.append(fermant[jeton])
                if len(pile) > PROFONDEUR_MAX:
                    raise _Ecarte(f"imbrication au-delà de {PROFONDEUR_MAX} niveaux")
            elif jeton in ("]", "}"):
                if not pile or pile.pop() != jeton:
                    raise _Ecarte("crochets ou accolades mal appariés")
                if not pile:
                    return trouve.end()
            elif jeton in ("'", '"', "`"):
                raise _Ecarte("gabarit entre accents graves" if jeton == "`" else "chaîne non terminée")
        raise _Ecarte("bloc jamais fermé" if limite >= len(texte) else MOTIF_BUDGET)
    finally:
        if budget is not None:
            budget.reste -= position - debut


def _decoder(texte: str) -> Any:
    """Le texte d'un tableau ou d'un objet en valeur : JSON d'abord, sinon littéral JavaScript normalisé."""
    try:
        return _charger(texte)
    except ValueError as premiere:
        try:
            return _charger(_normaliser(texte))
        except _Ecarte:
            raise
        except ValueError:
            raise _Ecarte(f"ni JSON ni littéral JavaScript simple ({str(premiere)[:80]})") from premiere


def _affectation(corps: str, motif: re.Pattern[str], budget: _Budget) -> tuple[list[Any], list[str]]:
    """La première valeur décodable des affectations de `motif` dans le corps d'un script (liste vide si aucune),
    et les motifs des affectations essayées avant elle sans se lire."""
    valeurs: list[Any] = []
    refus: list[str] = []
    for tentative, trouve in enumerate(motif.finditer(corps)):
        if tentative >= TENTATIVES_MAX:
            refus.append(f"plus de {TENTATIVES_MAX} affectations essayées")
            break
        if budget.epuise:
            refus.append(MOTIF_BUDGET)
            break
        debut = trouve.end()
        while debut < len(corps) and corps[debut].isspace():
            debut += 1
        if debut >= len(corps) or corps[debut] not in "[{":
            refus.append("la valeur n'est ni un tableau ni un objet")
            continue
        try:
            valeurs.append(_decoder(corps[debut : _decouper(corps, debut, budget)]))
            break
        except _Ecarte as erreur:
            refus.append(str(erreur))
    return valeurs, refus


# ═══ Lecture d'une page ═══════════════════════════════════════════════════════════════════════════


def _scripts(html: str) -> list[tuple[str, str]]:
    """(attributs, corps) de chaque `<script>` : un seul balayage, linéaire. Un script jamais fermé court jusqu'à la fin
    de la page, et c'est le dernier."""
    trouves: list[tuple[str, str]] = []
    position = 0
    fin_balise = -2  # dernière position de `>` connue (-1 : plus aucune)
    while True:
        debut = _RE_SCRIPT.search(html, position)
        if debut is None:
            return trouves
        position = debut.end()
        if fin_balise != -1 and fin_balise < position:
            fin_balise = html.find(">", position)
        if fin_balise == -1:
            return trouves
        if fin_balise - position > LONGUEUR_BALISE_MAX:
            continue
        attributs = html[position:fin_balise]
        fermeture = _RE_FIN_SCRIPT.search(html, fin_balise)
        if fermeture is None:
            trouves.append((attributs, html[fin_balise + 1 :]))
            return trouves
        trouves.append((attributs, html[fin_balise + 1 : fermeture.start()]))
        position = fermeture.end()


def _motif_affectation(bloc: str) -> re.Pattern[str]:
    genre, nom = bloc.split(":", 1)
    nom = re.escape(nom)
    if genre == "variable":
        return re.compile(rf"(?<![\w$.])(?:var|let|const)\s+{nom}(?![\w$])\s*=(?![=>])")
    return re.compile(rf"(?<![\w$.])window\s*\.\s*{nom}(?![\w$])\s*=(?![=>])")


def lire_reponse(corps: str) -> Lecture:
    """Le corps d'une réponse qui est du JSON (une API), lu en entier. Pur ; rien n'est exécuté. Un corps vide, coupé,
    qui n'est pas du JSON (une page HTML à la place), qui porte `NaN` ou une imbrication trop profonde est écarté avec
    son motif. Le dernier corps de moins de 1 Mo est mémorisé (le jugement, l'extraction et les liens d'une même page
    ne le décodent qu'une fois) ; un plus gros est décodé à chaque lecture plutôt que gardé en mémoire."""
    if len(corps) > MEMOIRE_REPONSE_MAX:
        return _decoder_reponse(corps)
    return _decoder_reponse_memorise(corps)


@lru_cache(maxsize=1)
def _decoder_reponse_memorise(corps: str) -> Lecture:
    return _decoder_reponse(corps)


def _decoder_reponse(corps: str) -> Lecture:
    if len(corps) > REPONSE_MAX:
        return Lecture(ecartes=(f"{BLOC_REPONSE} : réponse de plus de {REPONSE_MAX} caractères, non lue",))
    if not corps.strip():
        return Lecture(ecartes=(f"{BLOC_REPONSE} : corps vide",))
    try:
        return Lecture(_charger(corps), True)
    except ValueError as erreur:
        return Lecture(ecartes=(f"{BLOC_REPONSE} : JSON invalide ({str(erreur)[:80]})",))


def lire_script(html: str, identifiant: str) -> Lecture:
    """Le JSON du `<script id="identifiant">` de la page (un jeton posé par le site pour son propre code). Pur."""
    for attributs, corps in _scripts(html[:TAILLE_MAX]):
        trouve = _RE_ID.search(attributs)
        if trouve is None or trouve.group(1) != identifiant:
            continue
        try:
            return Lecture(_charger(corps), True)
        except ValueError as erreur:
            return Lecture(ecartes=(f"script {identifiant} : JSON invalide ({str(erreur)[:80]})",))
    return Lecture()


def lire_bloc(html: str, bloc: str) -> Lecture:
    """Cherche le bloc dans la page et le décode. Pur : aucune requête, aucun JavaScript exécuté.

    Un bloc trouvé mais illisible n'arrête rien : il est écarté avec son motif dans `ecartes`, les autres blocs
    sont lus (`ld+json` : un script cassé n'empêche pas les suivants).
    """
    valider_bloc(bloc)
    if bloc == BLOC_REPONSE:
        return lire_reponse(html)
    if bloc == BLOC_MICRODONNEES:
        from .microdonnees import lire_microdonnees

        objets = lire_microdonnees(html)
        return Lecture(objets or None, bool(objets))
    coupee = len(html) > TAILLE_MAX
    scripts = _scripts(html[:TAILLE_MAX])
    budget = _Budget(min(len(html), TAILLE_MAX))
    ecartes: list[str] = []
    trouve, valeur = False, None

    if bloc == "ld+json":
        blocs: list[Any] = []
        for attributs, corps in scripts:
            genre = _RE_TYPE.search(attributs)
            if genre is None or genre.group(1).lower() != "application/ld+json":
                continue
            try:
                lu = _charger(corps)
            except ValueError as erreur:
                ecartes.append(f"ld+json n°{len(blocs) + len(ecartes) + 1} : JSON invalide ({str(erreur)[:80]})")
                continue
            blocs.extend(lu if isinstance(lu, list) else [lu])
        trouve, valeur = bool(blocs), blocs or None
    elif bloc == "next_data":
        for attributs, corps in scripts:
            identifiant = _RE_ID.search(attributs)
            if identifiant is None or identifiant.group(1) != "__NEXT_DATA__":
                continue
            try:
                valeur, trouve = _charger(corps), True
                break
            except ValueError as erreur:
                ecartes.append(f"next_data : JSON invalide ({str(erreur)[:80]})")
    else:
        motif = _motif_affectation(bloc)
        for attributs, corps in scripts:
            genre = _RE_TYPE.search(attributs)
            if genre is not None and "json" in genre.group(1).lower():
                continue  # un bloc de données, pas du code
            valeurs, refus = _affectation(corps, motif, budget)
            ecartes += [f"{bloc} : {m}" for m in refus]
            if valeurs:
                valeur, trouve = valeurs[0], True
                break
    if not trouve and coupee:
        ecartes.append(f"{bloc} : page lue sur ses {TAILLE_MAX} premiers caractères seulement (plafond)")
    return Lecture(valeur, trouve, tuple(ecartes))


# ═══ Inventaire d'une page (sans connaître le bloc à l'avance) ═══════════════════════════════════

CANDIDATS_MAX = 200  # affectations de tableau ou d'objet examinées dans une page
CLES_MAX = 8  # premières clés rendues pour un bloc
_RE_AFFECTATION = re.compile(
    r"(?<![\w$.])(?:window\s*\.\s*(?P<etat>[A-Za-z_$][\w$]*)|(?:var|let|const)\s+(?P<variable>[A-Za-z_$][\w$]*))"
    r"\s*=(?![=>])"
)


@dataclass(frozen=True)
class BlocTrouve:
    """Un bloc JSON lu dans la page : sa désignation (celle des recettes), sa taille en caractères, sa forme."""

    bloc: str
    taille: int
    forme: str  # « objet », « tableau de N éléments »
    cles: tuple[str, ...] = ()  # premières clés (de l'objet, ou du premier élément d'un tableau)
    types: tuple[str, ...] = ()  # `ld+json` : les `@type` rencontrés


@dataclass(frozen=True)
class Inventaire:
    blocs: tuple[BlocTrouve, ...] = ()
    ecartes: tuple[str, ...] = ()


def _forme(valeur: Any) -> tuple[str, tuple[str, ...]]:
    if isinstance(valeur, list):
        premier = next((v for v in valeur if isinstance(v, dict)), None)
        cles = tuple(list(premier)[:CLES_MAX]) if premier else ()
        return f"tableau de {len(valeur)} élément{'s' if len(valeur) > 1 else ''}", cles
    if isinstance(valeur, dict):
        return "objet", tuple(list(valeur)[:CLES_MAX])
    return type(valeur).__name__, ()


def _types_ld(valeur: Any, profondeur: int = 0) -> list[str]:
    """Les `@type` d'un bloc `ld+json` (et de son `@graph`), sans doublon."""
    if profondeur > 3:
        return []
    trouves: list[str] = []
    if isinstance(valeur, dict):
        genre = valeur.get("@type")
        trouves += [str(g) for g in genre] if isinstance(genre, list) else [str(genre)] if genre else []
        trouves += _types_ld(valeur.get("@graph"), profondeur + 1)
    elif isinstance(valeur, list):
        for element in valeur:
            trouves += _types_ld(element, profondeur + 1)
    return list(dict.fromkeys(trouves))


def inventaire(html: str) -> Inventaire:
    """Tous les blocs JSON que la page livre (`ld+json`, `next_data`, `etat:NOM`, `variable:NOM`), lus comme
    `lire_bloc` les lit, avec leur taille et leurs premières clés ; les blocs trouvés mais illisibles sont écartés avec
    leur motif. Pur : aucune requête, aucun JavaScript exécuté. Seules les affectations d'un tableau ou d'un objet
    sont des candidates (un `var x = 3` n'est pas un bloc de données)."""
    scripts = _scripts(html[:TAILLE_MAX])
    budget = _Budget(min(len(html), TAILLE_MAX))
    blocs: list[BlocTrouve] = []
    ecartes: list[str] = []
    lds: list[Any] = []
    taille_ld = 0
    deja: set[str] = set()
    candidats = 0
    for attributs, corps in scripts:
        genre = _RE_TYPE.search(attributs)
        genre_texte = genre.group(1).lower() if genre else ""
        identifiant = _RE_ID.search(attributs)
        if genre_texte == "application/ld+json":
            taille_ld += len(corps)
            try:
                lu = _charger(corps)
            except ValueError as erreur:
                ecartes.append(f"ld+json n°{len(lds) + 1} : JSON invalide ({str(erreur)[:80]})")
                continue
            lds.extend(lu if isinstance(lu, list) else [lu])
            continue
        if identifiant is not None and identifiant.group(1) == "__NEXT_DATA__":
            if "next_data" in deja:
                continue
            try:
                valeur = _charger(corps)
            except ValueError as erreur:
                ecartes.append(f"next_data : JSON invalide ({str(erreur)[:80]})")
                continue
            deja.add("next_data")
            forme, cles = _forme(valeur)
            blocs.append(BlocTrouve("next_data", len(corps), forme, cles))
            continue
        if "json" in genre_texte:
            continue  # un bloc de données d'un autre genre : pas du code
        for trouve in _RE_AFFECTATION.finditer(corps):
            if candidats >= CANDIDATS_MAX:
                break
            if budget.epuise:
                if MOTIF_BUDGET not in ecartes:
                    ecartes.append(MOTIF_BUDGET)
                break
            debut = trouve.end()
            while debut < len(corps) and corps[debut].isspace():
                debut += 1
            if debut >= len(corps) or corps[debut] not in "[{":
                continue
            candidats += 1
            nom = trouve.group("etat") or trouve.group("variable")
            designation = ("etat:" if trouve.group("etat") else "variable:") + nom
            if designation in deja:
                continue
            try:
                fin = _decouper(corps, debut, budget)
                valeur = _decoder(corps[debut:fin])
            except _Ecarte as erreur:
                ecartes.append(MOTIF_BUDGET if str(erreur) == MOTIF_BUDGET else f"{designation} : {erreur}")
                continue
            deja.add(designation)
            forme, cles = _forme(valeur)
            blocs.append(BlocTrouve(designation, fin - debut, forme, cles))
    if lds:
        forme, cles = _forme(lds)
        blocs.insert(0, BlocTrouve("ld+json", taille_ld, forme, cles, tuple(_types_ld(lds))))
    if len(html) > TAILLE_MAX:
        ecartes.append(f"page lue sur ses {TAILLE_MAX} premiers caractères seulement (plafond)")
    return Inventaire(tuple(blocs), tuple(ecartes))
