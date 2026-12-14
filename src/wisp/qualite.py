"""Contrôle de qualité de la sortie d'une récolte (conception § 3 et § 5).

Deux choses, sur des listes d'enregistrements (des dictionnaires), sans réseau ni état :
- la **complétude** (`completude_par_champ`, `completude_globale`) : réutilisable pour juger une méthode d'extraction ;
- le **contrôle** (`controler`) : doublons, champs vides, types, valeurs douteuses, volume, adresses. Il rend un
  `Controle` : un verdict (ACCEPTÉ, ACCEPTÉ avec avertissements, BLOQUÉ), les lignes retenues, et la trace de tout ce
  qui a été retiré, mis de côté ou mis à vide. Une valeur n'est jamais corrigée ; rien ne disparaît sans trace.

Les seuils sont lus dans un fichier daté (`docs/essais/seuils-qualite-<date>.json`, dans la roue `wisp/seuils/`),
jamais écrits dans le code : on ne les change pas après avoir vu un résultat, on écrit une version nouvelle du fichier.

`ecrire_rapport` écrit `rapport.md` et `qualite.csv`. Ce qui est écrit dans les fichiers de sortie finals (ou non,
quand le verdict est BLOQUÉ) est décidé par l'appelant (`parcours`).
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

from .export import FORMAT_CSV, neutraliser
from .hotes import correspond, normaliser
from .perimetre import ILLIMITE
from .reglages import message_sans_seuils, seuils

if TYPE_CHECKING:
    from .recettes import Recette

TypeChamp = Literal["texte", "entier", "nombre", "lien", "duree_ms"]
ACCEPTE = "ACCEPTÉ"
AVERTISSEMENTS = "ACCEPTÉ avec avertissements"
BLOQUE = "BLOQUÉ"


@dataclass(frozen=True)
class SpecChamp:
    nom: str
    type: TypeChamp = "texte"
    obligatoire: bool = True


@dataclass(frozen=True)
class SpecCollection:
    champs: list[SpecChamp]
    cle: tuple[str, ...] = ()


@dataclass
class MiseDeCote:
    """Une trace du contrôle : une ligne retirée, mise de côté, ou une valeur mise à vide."""

    collection: str
    ligne: int  # rang de la ligne dans la liste reçue (à partir de 0)
    raison: str
    action: str  # « retirée », « mise de côté », « mise à vide »
    champ: str = ""
    valeur: Any = None
    cle: tuple[Any, ...] = ()
    page: str = ""


@dataclass
class Controle:
    verdict: str
    bloquants: list[str]
    alertes: list[str]
    retenues: dict[str, list[dict[str, Any]]]
    mises_de_cote: list[MiseDeCote]
    chiffres: dict[str, dict[str, Any]]
    seuils_version: str = ""
    en_attente: dict[str, int] = field(default_factory=dict)  # lignes à deux niveaux dont la fiche reste à lire
    echecs: list[dict[str, Any]] = field(default_factory=list)  # pages attendues qui n'ont rien rendu

    def resume(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "seuils": self.seuils_version,
            "bloquants": self.bloquants,
            "alertes": self.alertes,
            "collections": self.chiffres,
            "echecs_lecture": len(self.echecs),
        }

    def phrase_en_attente(self) -> str:
        """« 3 fiches restent à lire » (vide s'il n'y a rien en attente)."""
        total = sum(self.en_attente.values())
        return f"{total} fiche{'s restent' if total > 1 else ' reste'} à lire" if total else ""


# --- Seuils --------------------------------------------------------------------------------------


def charger_seuils(chemin: Path | str | None = None) -> dict[str, Any]:
    """Les seuils : le fichier donné, sinon le plus récent `seuils-qualite-<date>.json` du dossier des seuils
    (`WISP_SEUILS`, sinon les seuils livrés avec le code — `<paquet>/seuils` d'une roue, sinon `<RACINE>/docs/essais`
    du dépôt ou du sous-module `vendor/wisp` —, sinon `<racine de travail>/docs/essais`)."""
    if chemin is None:
        dossier = seuils()
        fichiers = sorted(dossier.glob("seuils-qualite-*.json"))
        if not fichiers:
            raise FileNotFoundError(message_sans_seuils("seuils-qualite-<date>.json"))
        chemin = fichiers[-1]
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


# --- Valeurs -------------------------------------------------------------------------------------


def _vide(valeur: Any) -> bool:
    if valeur is None:
        return True
    if isinstance(valeur, str):
        return not valeur.strip()
    if isinstance(valeur, list | dict | tuple):
        return not valeur
    return False


def _est_absolue(adresse: str) -> bool:
    morceaux = urlsplit(adresse.strip())
    return morceaux.scheme in ("http", "https") and bool(morceaux.hostname)


def _bon_type(valeur: Any, type_: str) -> bool:
    """La valeur (non vide) se lit dans le type demandé. Un booléen n'est jamais un nombre."""
    if type_ in ("entier", "duree_ms"):
        if isinstance(valeur, bool):
            return False
        return isinstance(valeur, int) or (isinstance(valeur, float) and math.isfinite(valeur) and valeur.is_integer())
    if type_ == "nombre":
        return not isinstance(valeur, bool) and isinstance(valeur, int | float) and math.isfinite(valeur)
    if type_ == "lien":
        return isinstance(valeur, str) and _est_absolue(valeur)
    return True


def _rempli_et_bon(valeur: Any, champ: SpecChamp) -> bool:
    return not _vide(valeur) and _bon_type(valeur, champ.type)


# --- Complétude ----------------------------------------------------------------------------------


def completude_par_champ(lignes: list[dict[str, Any]], champs: list[SpecChamp]) -> dict[str, float]:
    """Part des lignes où chaque champ est rempli **et** du bon type (0 sans ligne)."""
    if not lignes:
        return {c.nom: 0.0 for c in champs}
    return {c.nom: sum(_rempli_et_bon(ligne.get(c.nom), c) for ligne in lignes) / len(lignes) for c in champs}


def vides_dans_la_source(lignes: list[dict[str, Any]], champs: list[SpecChamp]) -> dict[str, int]:
    """Par champ, le nombre de lignes où la **source** laisse le champ vide (clé présente, valeur vide : la ligne porte
    `_vide_dans_la_source`) et où il est resté vide. Un champ vide sans cette marque n'est pas compté ici : c'est un
    champ non lu. Comptés à part de la complétude, jamais remplis."""
    comptes: dict[str, int] = {}
    for champ in champs:
        n = sum(
            1
            for ligne in lignes
            if champ.nom in (ligne.get("_vide_dans_la_source") or []) and _vide(ligne.get(champ.nom))
        )
        if n:
            comptes[champ.nom] = n
    return comptes


def completude_globale(lignes: list[dict[str, Any]], champs: list[SpecChamp]) -> float:
    """Moyenne des complétudes des champs obligatoires (0 sans ligne ou sans champ obligatoire)."""
    obligatoires = [c for c in champs if c.obligatoire]
    if not lignes or not obligatoires:
        return 0.0
    par_champ = completude_par_champ(lignes, obligatoires)
    return sum(par_champ.values()) / len(obligatoires)


# --- Contrôle ------------------------------------------------------------------------------------

_RE_HTML = re.compile(r"</?[a-zA-Z][^>]*>")
_RE_CONSIGNE = re.compile(
    r"\bignor(?:e|ez|er|e\s+all|e\s+previous)\b.{0,40}\b(?:instructions?|consignes?)\b"
    r"|\b(?:system prompt|as an ai|en tant qu'ia)\b",
    re.IGNORECASE,
)
_MOTS_DE_MENU = (
    "accueil",
    "se connecter",
    "connexion",
    "mentions légales",
    "panier",
    "plan du site",
    "contact",
    "cookies",
    "menu",
    "home",
    "sign in",
    "log in",
)


def _texte_suspect(texte: str) -> str | None:
    if _RE_HTML.search(texte):
        return "du HTML"
    if _RE_CONSIGNE.search(texte):
        return "une consigne"
    minuscule = texte.lower()
    if sum(mot in minuscule for mot in _MOTS_DE_MENU) >= 2 and ("|" in texte or "›" in texte or "»" in texte):
        return "du texte de navigation"
    return None


def _plage(champ: str, plages: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """La plage de bon sens d'un champ : par son nom (`prix`) ou son préfixe (`surface_m2` → `surface`)."""
    for nom, plage in plages.items():
        if champ == nom or champ.startswith(nom + "_"):
            return plage
    return None


def _hors_plage(valeur: float, plage: dict[str, Any]) -> bool:
    if "min" in plage and (valeur < plage["min"] or (valeur == plage["min"] and not plage.get("min_inclus", True))):
        return True
    return "max" in plage and (valeur > plage["max"] or (valeur == plage["max"] and not plage.get("max_inclus", True)))


# Un média est une donnée : Wisp ne lit jamais son adresse. Elle doit être absolue, mais elle peut vivre hors du
# périmètre (les images des boutiques sont presque toutes sur un CDN : écarter la ligne les perdrait toutes).
CHAMPS_MEDIA = frozenset({"image"})
# Un champ qui vaut la même chose partout est normal : la devise d'une boutique à une seule devise.
CHAMPS_CONSTANTS = frozenset({"devise"})


def _dans_le_perimetre(adresse: str, hotes: tuple[str, ...]) -> bool:
    if ILLIMITE in {h.strip() for h in hotes}:
        return True
    hote = normaliser(urlsplit(adresse.strip()).hostname or "")
    # un hôte déclaré couvre aussi ses sous-domaines ; `*.domaine` couvre ceux-ci (hotes.correspond)
    return correspond(hote, hotes) or any(hote.endswith("." + normaliser(h)) for h in hotes if h and h[0] != "*")


def _cle_de(ligne: dict[str, Any], spec: SpecCollection) -> tuple[Any, ...] | None:
    """La clé de dédoublonnage : champ `cle` de la recette, sinon le lien, sinon l'empreinte des champs obligatoires."""
    if spec.cle:
        cle = tuple(ligne.get(nom) for nom in spec.cle)
        return None if any(_vide(v) for v in cle) else cle
    lien = next((c.nom for c in spec.champs if c.type == "lien"), None)
    if lien is not None and not _vide(ligne.get(lien)):
        return (ligne[lien],)
    obligatoires = [c.nom for c in spec.champs if c.obligatoire]
    return tuple(json.dumps(ligne.get(nom), sort_keys=True, default=str) for nom in obligatoires) or None


def _pourquoi_aucune(nom: str, traces: list[MiseDeCote]) -> str:
    """Pourquoi aucune ligne n'a été gardée, en une phrase : « 24 adresse hors périmètre ; 3 doublon »."""
    raisons = Counter(t.raison for t in traces if t.collection == nom)
    return " ; ".join(f"{combien} {raison}" for raison, combien in raisons.most_common(3)) or "toutes mises de côté"


def _controler_collection(
    nom: str,
    lignes: list[dict[str, Any]],
    spec: SpecCollection,
    hotes: tuple[str, ...],
    precedent: int | None,
    seuils: dict[str, Any],
    sortie: Controle,
) -> None:
    traces = sortie.mises_de_cote
    n_lu = len(lignes)
    chiffres: dict[str, Any] = {
        "lignes": n_lu,
        "doublons": 0,
        "adresses_ecartees": 0,
        "douteuses": 0,
        "types_mis_a_vide": 0,
    }
    sortie.chiffres[nom] = chiffres
    rangs = list(range(n_lu))
    cles = {i: _cle_de(lignes[i], spec) for i in rangs}

    def trace(i: int, raison: str, action: str, champ: str = "", valeur: Any = None) -> None:
        traces.append(
            MiseDeCote(
                nom, i, raison, action, champ, valeur,
                tuple(lignes[i].get(c) for c in spec.cle), str(lignes[i].get("_page", "")),
            )
        )  # fmt: skip

    # 1. Doublons : la première ligne reste, les suivantes sont retirées.
    vues: set[tuple[Any, ...]] = set()
    gardees: list[int] = []
    for i in rangs:
        cle = cles[i]
        if cle is not None and cle in vues:
            chiffres["doublons"] += 1
            trace(i, "doublon", "retirée")
            continue
        if cle is not None:
            vues.add(cle)
        gardees.append(i)
    # En dessous de `lignes_minimum_pour_bloquer`, un taux ne prouve rien : le contrôle signale mais ne bloque pas.
    mini_blocage = seuils.get("mise_en_oeuvre", {}).get("lignes_minimum_pour_bloquer", 0)

    def bloquer(message: str, effectif: int) -> None:
        if effectif >= mini_blocage:
            sortie.bloquants.append(message)
        else:
            sortie.alertes.append(f"{message} (seulement {effectif} lignes : trop peu pour bloquer)")

    if n_lu and chiffres["doublons"] / n_lu > seuils["doublons"]["bloque_au_dessus"]:
        bloquer(
            f"{nom} : {chiffres['doublons']} doublon(s) sur {n_lu} lignes ({chiffres['doublons'] / n_lu:.1%}) : "
            f"plus de {seuils['doublons']['bloque_au_dessus']:.0%}",
            n_lu,
        )

    # 2. Adresses : un lien relatif ou hors périmètre écarte la ligne.
    liens = [c.nom for c in spec.champs if c.type == "lien"]
    restantes: list[int] = []
    for i in gardees:
        raison = None
        for champ in liens:
            valeur = lignes[i].get(champ)
            if isinstance(valeur, str) and valeur.strip():
                if not _est_absolue(valeur):
                    raison, fautif = "adresse relative", (champ, valeur)
                    break
                if champ not in CHAMPS_MEDIA and not _dans_le_perimetre(valeur, hotes):
                    raison, fautif = "adresse hors périmètre", (champ, valeur)
                    break
        if raison:
            chiffres["adresses_ecartees"] += 1
            trace(i, raison, "retirée", *fautif)
        else:
            restantes.append(i)

    # 3. Types : une valeur illisible dans son type est mise à vide (copie de la ligne), jamais corrigée.
    # Les lignes reçues ne sont pas modifiées ; `retenues` porte les copies.
    copies = {i: dict(lignes[i]) for i in restantes}
    par_champ_type: Counter[str] = Counter()
    for i in restantes:
        for champ in spec.champs:
            valeur = copies[i].get(champ.nom)
            if not _vide(valeur) and not _bon_type(valeur, champ.type):
                par_champ_type[champ.nom] += 1
                chiffres["types_mis_a_vide"] += 1
                trace(i, "type", "mise à vide", champ.nom, valeur)
                copies[i][champ.nom] = None
    n = len(restantes)
    for champ_nom, combien in par_champ_type.items():
        if combien / n > seuils["type"]["alerte_au_dessus"]:
            sortie.alertes.append(
                f"{nom}.{champ_nom} : type illisible sur {combien} ligne(s) sur {n} ({combien / n:.1%}), mis à vide"
            )

    # 4. Valeurs douteuses numériques : hors de l'IQR élargi ET hors de la plage de bon sens → ligne mise de côté.
    cfg = seuils["valeur_numerique"]
    minimum = seuils.get("mise_en_oeuvre", {}).get("valeurs_minimum_pour_iqr", 4)
    douteuses: set[int] = set()
    for champ in spec.champs:
        plage = _plage(champ.nom, cfg["plages_de_bon_sens"])
        if champ.type not in ("entier", "nombre") or plage is None:
            continue
        valeurs = [copies[i][champ.nom] for i in restantes if not _vide(copies[i].get(champ.nom))]
        if len(valeurs) < minimum:
            continue
        if sum(_hors_plage(v, plage) for v in valeurs) > len(valeurs) / 2:
            # La plage dit ce qui est normal pour ce champ (des mètres carrés de logement) : quand la plupart des
            # valeurs la dépassent (des kilomètres carrés de pays), c'est le champ qui n'est pas celui-là, pas les
            # lignes qui sont fausses. Rien n'est mis de côté ; l'alerte le dit.
            sortie.alertes.append(
                f"{nom}.{champ.nom} : plus de la moitié des valeurs hors de la plage de bon sens : plage non appliquée"
            )
            continue
        q1, _, q3 = statistics.quantiles(valeurs, n=4, method="inclusive")
        bas, haut = q1 - cfg["facteur_iqr"] * (q3 - q1), q3 + cfg["facteur_iqr"] * (q3 - q1)
        for i in restantes:
            valeur: Any = copies[i].get(champ.nom)  # un nombre du champ (`entier` ou `nombre`)
            if _vide(valeur) or not (valeur < bas or valeur > haut) or not _hors_plage(valeur, plage):
                continue
            trace(i, "valeur douteuse", "mise de côté", champ.nom, valeur)
            douteuses.add(i)
    chiffres["douteuses"] = len(douteuses)
    retenues_rangs = [i for i in restantes if i not in douteuses]
    retenues = [copies[i] for i in retenues_rangs]
    sortie.retenues[nom] = retenues
    n = len(retenues)
    chiffres["retenues"] = n

    # Des lignes lues, aucune gardée : jamais un verdict ACCEPTÉ, même sous `lignes_minimum_pour_bloquer`. La cause
    # tient en une ligne (les retraits comptés par raison, les clés vides).
    if n_lu and not n:
        sortie.bloquants.append(f"{nom} : {n_lu} ligne(s) lue(s), aucune gardée : {_pourquoi_aucune(nom, traces)}")

    # 5. Champs vides (sur ce qui reste, après les mises à vide).
    if n:
        for champ in spec.champs:
            vides = sum(_vide(ligne.get(champ.nom)) for ligne in retenues)
            part = vides / n
            if champ.obligatoire:
                seuil = seuils["obligatoire_vide"]
                if part > seuil["bloque_au_dessus"]:
                    bloquer(
                        f"{nom}.{champ.nom} : champ obligatoire vide sur {vides} ligne(s) sur {n} ({part:.1%}) : "
                        f"plus de {seuil['bloque_au_dessus']:.0%}",
                        n,
                    )
                elif part >= seuil["alerte_des"]:
                    sortie.alertes.append(
                        f"{nom}.{champ.nom} : champ obligatoire vide sur {vides} ligne(s) sur {n} ({part:.1%})"
                    )
            elif part > seuils["optionnel_vide"]["alerte_au_dessus"]:
                sortie.alertes.append(
                    f"{nom}.{champ.nom} : champ optionnel vide sur {vides} ligne(s) sur {n} ({part:.1%})"
                )

    # 6. Valeurs douteuses texte : champ identique sur presque toutes les lignes, ou texte qui n'est pas une donnée.
    mini_texte = seuils.get("mise_en_oeuvre", {}).get("lignes_minimum_pour_texte_identique", 10)
    for champ in spec.champs:
        if champ.type != "texte":
            continue
        valeurs = [v for ligne in retenues if isinstance(v := ligne.get(champ.nom), str)]
        if n >= mini_texte and valeurs and champ.nom not in CHAMPS_CONSTANTS:
            valeur, combien = (
                Counter(v.strip() for v in valeurs if v.strip()).most_common(1)[0]
                if any(v.strip() for v in valeurs)
                else ("", 0)
            )
            if combien / n > seuils["valeur_texte"]["identique_au_dessus"]:
                sortie.alertes.append(
                    f"{nom}.{champ.nom} : même valeur (« {valeur[:40]} ») sur {combien} ligne(s) sur {n} "
                    f"({combien / n:.1%}) : champ identique, à vérifier"
                )
        suspects = Counter(s for v in valeurs if (s := _texte_suspect(v)))
        for genre, combien in suspects.items():
            sortie.alertes.append(f"{nom}.{champ.nom} : {combien} valeur(s) contenant {genre}, à vérifier")

    # 7. Volume par rapport à la passe précédente.
    if precedent:
        ecart = abs(n_lu - precedent) / precedent
        if ecart > seuils["volume"]["ecart_au_dessus"]:
            sortie.alertes.append(
                f"{nom} : {n_lu} ligne(s) contre {precedent} à la passe précédente ({ecart:+.0%} d'écart)"
            )

    chiffres["completude"] = completude_par_champ(retenues, spec.champs)
    chiffres["completude_globale"] = completude_globale(retenues, spec.champs)
    vides = vides_dans_la_source(retenues, spec.champs)
    if vides:
        chiffres["vides_dans_la_source"] = vides


def _phrase_echecs(n: int) -> str:
    """« 1 page attendue n'a rien rendu » / « 3 pages attendues n'ont rien rendu »."""
    return "1 page attendue n'a rien rendu" if n == 1 else f"{n} pages attendues n'ont rien rendu"


def controler(
    collections: dict[str, list[dict[str, Any]]],
    specs: dict[str, SpecCollection],
    *,
    hotes: tuple[str, ...],
    precedent: dict[str, int] | None = None,
    seuils: dict[str, Any] | None = None,
    echecs: list[dict[str, Any]] | None = None,
) -> Controle:
    """Contrôle la sortie d'une récolte. Une collection sans spec est ignorée (rien à juger). `echecs` : les pages
    attendues qui n'ont rien rendu (`etat.echecs_lecture`) ; elles ne sont ni dans les lignes jugées ni dans la
    complétude, et elles rendent le verdict « ACCEPTÉ avec avertissements » (jamais un 100 % muet)."""
    seuils = seuils if seuils is not None else charger_seuils()
    sortie = Controle(ACCEPTE, [], [], {}, [], {}, str(seuils.get("version", "")))
    for nom, lignes in collections.items():
        if nom in specs:
            _controler_collection(nom, lignes, specs[nom], tuple(hotes), (precedent or {}).get(nom), seuils, sortie)
    sortie.echecs = list(echecs or [])
    if sortie.echecs:
        sortie.alertes.append(f"{_phrase_echecs(len(sortie.echecs))} (échec de lecture : `echecs.jsonl`)")
    sortie.verdict = BLOQUE if sortie.bloquants else AVERTISSEMENTS if sortie.alertes else ACCEPTE
    return sortie


def specs_de_recette(recette: Recette) -> dict[str, SpecCollection]:
    """Ce que la recette demande, par collection. La recette ne distingue pas encore obligatoire et optionnel : tous
    ses champs sont obligatoires (comme dans la conception, « tous obligatoires »). Un champ `lien: true` est une
    adresse ; `entier`, `nombre` et `duree_ms` gardent leur type ; le reste est du texte."""
    champs: dict[str, dict[str, SpecChamp]] = {}
    cles: dict[str, tuple[str, ...]] = {}
    for page in recette.pages.values():
        for regle in page.enregistrements:
            # une collection lue à deux niveaux (liste puis fiche) : chaque champ est jugé là où la recette le prend
            deja = champs.setdefault(regle.collection, {})
            for nom, c in regle.champs.items():
                spec = SpecChamp(nom, "lien" if c.lien else c.format if c.format != "texte" else "texte")
                if nom not in deja or deja[nom].type == "texte":
                    deja[nom] = spec
            cles[regle.collection] = tuple(regle.cle)
    return {collection: SpecCollection(list(deja.values()), cles[collection]) for collection, deja in champs.items()}


# --- Rapport -------------------------------------------------------------------------------------


def volumes_precedents(racine: Path, passe: int) -> dict[str, int]:
    """Lignes lues par collection à la dernière passe contrôlée (`passe-NNN/resume.json`, clé `qualite`) ; vide s'il
    n'y en a pas. L'état est cumulé d'une passe à l'autre : on compare le même total."""
    for numero in range(passe - 1, 0, -1):
        chemin = racine / f"passe-{numero:03d}" / "resume.json"
        try:
            collections = json.loads(chemin.read_text(encoding="utf-8"))["qualite"]["collections"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        return {nom: c["lignes"] for nom, c in collections.items() if isinstance(c, dict) and "lignes" in c}
    return {}


def _ecrire_atomique(chemin: Path, contenu: str, encodage: str) -> None:
    temporaire = chemin.with_name(chemin.name + ".tmp")
    temporaire.write_text(contenu, encoding=encodage, newline="")
    os.replace(temporaire, chemin)


def _cellule(valeur: Any) -> str:
    if valeur is None:
        return ""
    texte = valeur if isinstance(valeur, str) else json.dumps(valeur, ensure_ascii=False)
    return neutraliser(texte)


def _phrases_des_vides(c: dict[str, Any]) -> list[str]:
    """« titre 96,0 % : 4 vides dans la source » : la source laisse ces champs vides, ce n'est pas un champ non lu."""
    vides = c.get("vides_dans_la_source")
    if not vides:
        return []
    return [
        *[
            f"- {champ} {c['completude'].get(champ, 0.0):.1%} : {n} vide{'s' if n > 1 else ''} dans la source "
            "(la clé existe dans la source avec une valeur vide ; rien n'est rempli)"
            for champ, n in vides.items()
        ],
        "",
    ]


def _phrases_echecs(echecs: list[dict[str, Any]], maximum: int = 20) -> list[str]:
    """« fiche · http://… : statut 404, décision introuvable » : une ligne par page qui n'a rien rendu (les
    `maximum` premières ; le reste est dans `echecs.jsonl`)."""
    lignes = [
        f"- {e.get('type') or 'page'} · {e.get('adresse')} : statut {e.get('statut') or 'aucun'}, "
        f"décision {e.get('decision') or 'aucune'}"
        for e in echecs[:maximum]
    ]
    if len(echecs) > maximum:
        lignes.append(f"- … et {len(echecs) - maximum} autre(s), toutes dans `echecs.jsonl`")
    return lignes


def texte_du_rapport(controle: Controle, nom: str, passe: int) -> str:
    lignes = [f"# Rapport de qualité — {nom}, passe {passe}", "", f"**Verdict : {controle.verdict}**", ""]
    if controle.en_attente:
        lignes += [
            f"**{controle.phrase_en_attente()}** : leur liste est lue, pas leur fiche. Elles ne sont ni écrites ni "
            "comptées comme défaut ; `reprendre` les lit.",
            "",
        ]
    if controle.verdict == BLOQUE:
        lignes += [
            "Les fichiers de sortie finals ne sont pas écrits : les données restent dans l'état de la récolte, "
            "reprenables. Raisons :",
            "",
            *[f"- {m}" for m in controle.bloquants],
            "",
        ]
    if controle.alertes:
        lignes += ["Avertissements :", "", *[f"- {m}" for m in controle.alertes], ""]
    if controle.echecs:
        n = len(controle.echecs)
        lignes += [
            "## Échecs de lecture",
            "",
            f"{_phrase_echecs(n)} (statut >= 400 hors fin déclarée, sélecteur `requis` absent, page vide, extraction "
            "cassée) : elles ne sont **pas** dans les lignes jugées ci-dessous, et la complétude ne porte que sur "
            "celles qui ont été écrites (`echecs.jsonl`).",
            "",
            *_phrases_echecs(controle.echecs),
            "",
        ]
    lignes += ["## Chiffres", ""]
    for coll, c in controle.chiffres.items():
        lignes += [
            f"### {coll}",
            "",
            f"- lignes lues : {c['lignes']}, retenues : {c['retenues']}",
            f"- doublons retirés : {c['doublons']}",
            f"- adresses écartées : {c['adresses_ecartees']}",
            f"- valeurs douteuses mises de côté : {c['douteuses']}",
            f"- valeurs mises à vide (type) : {c['types_mis_a_vide']}",
            f"- complétude globale : {c['completude_globale']:.1%}"
            + (" (lignes écrites ; voir « Échecs de lecture »)" if controle.echecs else ""),
            "",
            "| Champ | Complétude |",
            "|---|---|",
            *[f"| {champ} | {part:.1%} |" for champ, part in c["completude"].items()],
            "",
            *_phrases_des_vides(c),
        ]
    lignes += ["Détail des lignes mises de côté : `qualite.csv`.", f"Seuils : version {controle.seuils_version}.", ""]
    return "\n".join(lignes)


def ecrire_echecs(controle: Controle, dossier: Path) -> list[str]:
    """Écrit `echecs.jsonl` dans `dossier` : une ligne JSON par page attendue qui n'a rien rendu (adresse, type,
    statut, décision), dans l'ordre de lecture. Rien à dire (aucun échec) : aucun fichier, liste vide."""
    if not controle.echecs:
        return []
    dossier.mkdir(parents=True, exist_ok=True)
    contenu = "".join(
        json.dumps(
            {
                "adresse": e.get("adresse"),
                "type": e.get("type"),
                "statut": e.get("statut"),
                "decision": e.get("decision"),
            },
            ensure_ascii=False,
        )
        + "\n"
        for e in controle.echecs
    )
    _ecrire_atomique(dossier / "echecs.jsonl", contenu, "utf-8")
    return ["echecs.jsonl"]


def ecrire_rapport(controle: Controle, dossier: Path, nom: str, passe: int) -> list[str]:
    """Écrit `rapport.md` et `qualite.csv` dans `dossier` ; rend leurs noms."""
    dossier.mkdir(parents=True, exist_ok=True)
    _ecrire_atomique(dossier / "rapport.md", texte_du_rapport(controle, nom, passe), "utf-8")
    colonnes = ["collection", "ligne", "raison", "champ", "valeur", "action", "cle", "page"]
    chemin = dossier / "qualite.csv"
    temporaire = chemin.with_name(chemin.name + ".tmp")
    with temporaire.open("w", encoding=FORMAT_CSV["encodage"], newline="") as flux:
        ecrivain = csv.writer(flux, delimiter=FORMAT_CSV["separateur"], lineterminator="\r\n")
        ecrivain.writerow(colonnes)
        for m in controle.mises_de_cote:
            ecrivain.writerow(
                [
                    _cellule(m.collection), m.ligne, _cellule(m.raison), _cellule(m.champ), _cellule(m.valeur),
                    _cellule(m.action), _cellule(list(m.cle) if m.cle else None), _cellule(m.page),
                ]
            )  # fmt: skip
    os.replace(temporaire, chemin)
    return ["qualite.csv", "rapport.md"]


__all__ = [
    "ACCEPTE", "AVERTISSEMENTS", "BLOQUE", "Controle", "MiseDeCote", "SpecChamp", "SpecCollection",
    "charger_seuils", "completude_globale", "completude_par_champ", "controler", "ecrire_echecs", "ecrire_rapport",
    "specs_de_recette", "texte_du_rapport", "vides_dans_la_source", "volumes_precedents",
]  # fmt: skip
