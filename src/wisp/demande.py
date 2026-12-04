"""La demande en langage simple devient une liste de champs typés (étape 3 de la conception, § 2, point 1).

Aucun service de modèle de langue : des règles et un petit vocabulaire. « prix, ville, surface et lien de chaque
annonce » donne quatre champs (nom, type attendu, obligatoire ou non).

Trois règles, dans l'ordre où elles s'appliquent à chaque morceau de la phrase :
1. un mot du vocabulaire donne son champ et son type (`prix` → nombre, `lien` → adresse…) ;
2. un mot qui recouvre **deux** champs possibles (`adresse` : le lien ou l'adresse postale) n'est jamais deviné : il est
   dit dans `ambigus`, avec les deux lectures, et ne devient aucun champ ;
3. un mot inconnu devient un champ « texte » et est listé dans `inconnus` : l'utilisateur le voit, rien n'est caché.

Ce que `Demande.texte()` affiche est la **seule donnée** qui juge la suite (le plan, l'essai, le contrôle de qualité).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .qualite import SpecChamp, TypeChamp

LONGUEUR_MAX = 2000
CHAMPS_MAX = 30
MOTS_MAX_PAR_CHAMP = 5

_LIBELLES_TYPE = {"texte": "texte", "entier": "entier", "nombre": "nombre", "lien": "adresse", "duree_ms": "durée"}


def _sans_accents(texte: str) -> str:
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()


def _cle(texte: str) -> str:
    """Forme de comparaison : minuscules, sans accents, apostrophes et tirets en espaces, espaces réduits."""
    sans = _sans_accents(texte.lower().replace("’", "'"))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans).split())


# nom du champ → (type, mots qui le désignent). Le vocabulaire est celui des demandes d'annonces et de catalogues.
_VOCABULAIRE: dict[str, tuple[TypeChamp, tuple[str, ...]]] = {
    "prix": ("nombre", ("prix", "tarif", "montant")),
    "loyer": ("nombre", ("loyer",)),
    "surface": ("nombre", ("surface", "superficie", "surface habitable", "m2")),
    "ville": ("texte", ("ville", "commune", "localite")),
    "lien": (
        "lien",
        (
            "lien",
            "url",
            "href",
            "permalien",
            "adresse web",
            "adresse internet",
            "adresse url",
            "lien de la fiche",
            "lien de l annonce",
            "lien web",
        ),
    ),
    "titre": ("texte", ("titre", "intitule")),
    "nom": ("texte", ("nom",)),
    "description": ("texte", ("description", "descriptif")),
    "reference": ("texte", ("reference", "ref", "identifiant", "id")),
    "pieces": ("entier", ("pieces", "nombre de pieces", "nb de pieces", "nb pieces", "nombre de piece")),
    "chambres": ("entier", ("chambres", "nombre de chambres", "nb de chambres")),
    "note": ("nombre", ("note",)),
    "adresse_postale": ("texte", ("adresse postale",)),
}
_PAR_MOT = {mot: (nom, type_) for nom, (type_, mots) in _VOCABULAIRE.items() for mot in mots}

# Un mot qui recouvre deux champs : jamais deviné.
_AMBIGUS: dict[str, tuple[str, ...]] = {
    "adresse": (
        "« adresse web » (le lien de l'annonce, un champ de type adresse)",
        "« adresse postale » (la rue et la ville, un champ texte)",
    ),
    "taille": ("« surface » (en m²)", "« nombre de pièces »"),
    "numero": ("« numéro de rue »", "« référence » de l'annonce", "« numéro de téléphone »"),
}

_ENTREE = re.compile(
    r"^(?:je\s+(?:veux|voudrais|souhaite)|donne(?:z)?[- ]moi|extrais|extraire|recupere|recuperer|liste|trouve|"
    r"sors|sortir)\s+(?:moi\s+)?",
)
_ENTITE = re.compile(
    r"(?:^|\s+)(?:de|pour|par)\s+(?:chaque|tous\s+les|toutes\s+les|tout|toute)\s+([\w'’-]+)\s*$", re.IGNORECASE
)
_FACULTATIF = re.compile(
    r"\(\s*(?:facultatif|optionnel|si possible)\s*\)|"
    r"\b(?:facultatif|optionnel|si possible|eventuellement|éventuellement)\b",
    re.IGNORECASE,
)
_ARTICLE = re.compile(r"^(?:le|la|les|l'|l’|un|une|des|du|de la|de l'|de l’|d'|d’|mon|ma|mes)\s*", re.IGNORECASE)
_SEPARATEUR = re.compile(r"\s*(?:,|;|\bet\b|\bainsi que\b)\s*", re.IGNORECASE)


@dataclass(frozen=True)
class Ambigu:
    """Un mot de la demande qui recouvre plusieurs champs : il n'en devient aucun, les lectures sont dites."""

    mot: str
    lectures: tuple[str, ...]


@dataclass(frozen=True)
class Demande:
    texte_brut: str
    champs: list[SpecChamp]
    entite: str | None = None  # « annonce » (la chose dont on lit un enregistrement par ligne), si la phrase la dit
    ambigus: tuple[Ambigu, ...] = ()
    inconnus: tuple[str, ...] = ()  # les mots devenus des champs texte faute de mieux

    @property
    def collection(self) -> str:
        """Le nom de la collection de sortie : l'entité au pluriel, sinon « enregistrements »."""
        if not self.entite:
            return "enregistrements"
        base = re.sub(r"[^a-z0-9]+", "_", _sans_accents(self.entite.lower())).strip("_") or "enregistrement"
        return base if base.endswith(("s", "x")) else f"{base}s"

    def en_texte_de_champs(self) -> str:
        """La forme `prix:nombre,ville,lien:lien,note:nombre?` que lisent `plan.lire_champs` et `wisp profiler`."""
        return ",".join(
            f"{c.nom}{'' if c.type == 'texte' else ':' + c.type}{'' if c.obligatoire else '?'}" for c in self.champs
        )

    def texte(self) -> str:
        """Une ligne : les champs avec leur type, puis ce qui est obligatoire ou non."""
        liste = ", ".join(f"{c.nom} ({_LIBELLES_TYPE[c.type]})" for c in self.champs)
        facultatifs = [c.nom for c in self.champs if not c.obligatoire]
        reste = f"facultatif : {', '.join(facultatifs)}" if facultatifs else "tous obligatoires"
        n = len(self.champs)
        return f"{n} champ{'s' if n > 1 else ''} : {liste} — {reste}"

    def avertissements(self) -> list[str]:
        """Ce qui reste flou, dit en clair (jamais deviné)."""
        lignes = [
            f"« {mot} » n'est pas dans le vocabulaire : lu comme un champ texte, sans type" for mot in self.inconnus
        ]
        for a in self.ambigus:
            lignes.append(f"« {a.mot} » est ambigu, il n'est pas lu : écris plutôt " + " ou ".join(a.lectures))
        return lignes


def _nom_de_champ(mot: str) -> str:
    nom = re.sub(r"[^a-z0-9]+", "_", _sans_accents(mot.lower())).strip("_")[:60]
    return nom if re.match(r"[a-z]", nom) else f"champ_{nom}"


def comprendre(texte: str) -> Demande:
    """Découpe la demande en champs. Lève `ValueError` (raison dite) si rien n'en sort ou si elle est trop longue."""
    if len(texte) > LONGUEUR_MAX:
        raise ValueError(f"demande trop longue ({len(texte)} caractères, {LONGUEUR_MAX} au plus)")
    reste = " ".join(texte.split()).strip(" .!?")
    # Le verbe d'entrée se cherche sans accents ni casse (même longueur) ; la phrase garde ses accents.
    trouve = _ENTREE.match(_sans_accents(reste.lower()))
    if trouve:
        reste = reste[trouve.end() :]
    entite = None
    m = _ENTITE.search(reste)
    if m:
        entite = re.sub(r"s$", "", m.group(1).lower().replace("’", "'").split("'")[-1])
        reste = reste[: m.start()]
    champs: list[SpecChamp] = []
    vus: set[str] = set()
    inconnus: list[str] = []
    ambigus: list[Ambigu] = []
    for morceau in _SEPARATEUR.split(reste):
        brut = morceau.strip(" .:()")
        if not brut:
            continue
        facultatif = bool(_FACULTATIF.search(brut))
        mot = _FACULTATIF.sub("", brut).strip(" .:()")
        mot = _ARTICLE.sub("", mot, count=1).strip()
        if not mot:
            continue
        cle = _cle(mot)
        if cle in _AMBIGUS:
            ambigus.append(Ambigu(mot, _AMBIGUS[cle]))
            continue
        if cle in _PAR_MOT:
            nom, type_ = _PAR_MOT[cle]
        else:
            if len(cle.split()) > MOTS_MAX_PAR_CHAMP:
                ambigus.append(
                    Ambigu(mot, ("des champs séparés par des virgules (ce morceau est trop long pour un seul)",))
                )
                continue
            nom, type_ = _nom_de_champ(mot), "texte"
            if nom not in vus:
                inconnus.append(mot)
        if nom in vus:
            continue
        vus.add(nom)
        champs.append(SpecChamp(nom, type_, not facultatif))
    if len(champs) > CHAMPS_MAX:
        raise ValueError(f"trop de champs ({len(champs)}, {CHAMPS_MAX} au plus)")
    if not champs and not ambigus:
        raise ValueError(
            "aucun champ demandé : dis ce que tu veux lire (« prix, ville, surface et lien de chaque annonce »)"
        )
    return Demande(texte, champs, entite, tuple(ambigus), tuple(inconnus))
