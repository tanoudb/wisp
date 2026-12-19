"""Les méthodes gagnantes gardées (étape 8 de la boucle produit) : de quoi repartir d'un site déjà réussi.

Après une commande réussie, Wisp garde, **par site, par forme d'adresse et par jeu de champs demandés** : la méthode, la
recette (qui porte déjà le cran de transport et les en-têtes nécessaires) et les signatures de champs que `reparation`
sait lire. La commande suivante vérifie cette méthode sur quelques pages avant de s'en servir (`boucle`).

- **Où** : le dossier d'état de l'utilisateur, hors du dépôt : `$WISP_METHODES`, sinon
  `$XDG_STATE_HOME/wisp/methodes`, sinon `~/.local/state/wisp/methodes`. Un fichier JSON par méthode :
  `<hôte>/<empreinte>.json`.
- **La clé** : l'hôte (avec son port s'il n'est pas celui du protocole), la forme du chemin (un segment fait de
  chiffres devient `{n}`, un identifiant hexadécimal `{id}`), les **noms** des paramètres (jamais leurs valeurs) et les
  champs demandés avec leur type, dans l'ordre alphabétique.
- **Rien de secret** : jamais un cookie, un jeton, un en-tête d'identification ni un paramètre d'adresse qui en porte le
  nom (`NonGardable`) ; le texte de l'autorisation n'est pas gardé (la commande la redonne à chaque fois).
- **Écriture atomique et format versionné** (`VERSION`) ; un fichier illisible, d'une autre version ou qui ne
  correspond pas à sa clé est **ignoré avec un avertissement**, jamais une exception.

Une méthode gardée pour un site n'est jamais rendue pour un autre : le fichier est cherché sous l'hôte demandé, et son
contenu doit redire le même hôte, la même forme et les mêmes champs.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qsl, urlsplit

import yaml

from .hotes import normaliser

VERSION = 1
VARIABLE = "WISP_METHODES"
AUTORISATION_ABSENTE = "(redonnée à chaque commande, jamais gardée)"
_PORTS = {"http": 80, "https": 443}
_NOMS_SECRETS = (
    "cookie", "authorization", "authentification", "token", "jeton", "secret", "password", "passwd",
    "motdepasse", "apikey", "session", "bearer", "csrf", "xsrf",
)  # fmt: skip


class NonGardable(ValueError):
    """La méthode porte quelque chose qui ne se garde jamais (cookie, jeton, en-tête d'identification)."""


def dossier() -> Path:
    voulu = os.environ.get(VARIABLE)
    if voulu:
        return Path(voulu)
    etat = os.environ.get("XDG_STATE_HOME")
    base = Path(etat) if etat else Path.home() / ".local" / "state"
    return base / "wisp" / "methodes"


# ── La clé ──────────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Cle:
    hote: str
    forme: str
    champs: tuple[str, ...]
    empreinte: str


def _segment(segment: str) -> str:
    if segment.isdigit():
        return "{n}"
    if re.fullmatch(r"[0-9a-fA-F-]{12,}", segment) and any(c.isdigit() for c in segment):
        return "{id}"
    return segment.lower()


def forme_de(adresse: str) -> str:
    """Le chemin à la forme près et les noms des paramètres : `/annonces/{n}?page&ville`."""
    morceaux = urlsplit(adresse)
    chemin = "/" + "/".join(_segment(s) for s in morceaux.path.split("/") if s)
    noms = sorted({nom.lower() for nom, _ in parse_qsl(morceaux.query, keep_blank_values=True)})
    return chemin + ("?" + "&".join(noms) if noms else "")


def hote_de(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    hote = normaliser(morceaux.hostname or "")
    port = morceaux.port
    return f"{hote}:{port}" if port and port != _PORTS.get(morceaux.scheme) else hote


def cle_de(adresse: str, champs: Iterable[str]) -> Cle:
    """La clé d'une méthode : hôte, forme d'adresse, champs demandés (nom et type, triés)."""
    voulus = tuple(sorted(c.strip().lower() for c in champs if c.strip()))
    hote, forme = hote_de(adresse), forme_de(adresse)
    empreinte = hashlib.sha256(json.dumps([hote, forme, voulus], ensure_ascii=True).encode()).hexdigest()[:16]
    return Cle(hote, forme, voulus, empreinte)


def _nom_de_dossier(hote: str) -> str:
    return re.sub(r"[^a-z0-9._-]", "_", normaliser(hote)) or "_"


# ── Rien de secret ──────────────────────────────────────────────────────────────────────────────────


def _nom_secret(nom: str) -> bool:
    plat = re.sub(r"[^a-z0-9]", "", nom.lower())
    return any(m in plat for m in _NOMS_SECRETS) or "auth" in re.split(r"[^a-z0-9]+", nom.lower())


def _chercher_un_secret(valeur: Any, chemin: str = "") -> str | None:
    if isinstance(valeur, dict):
        for cle, sous in valeur.items():
            # `suite: {jeton: …}` est le NOM du champ qui porte le curseur de la page suivante, pas un jeton de compte
            if _nom_secret(str(cle)) and not chemin.endswith("/suite"):
                return f"{chemin}/{cle}".lstrip("/")
            trouve = _chercher_un_secret(sous, f"{chemin}/{cle}")
            if trouve:
                return trouve
    elif isinstance(valeur, list):
        for i, sous in enumerate(valeur):
            trouve = _chercher_un_secret(sous, f"{chemin}[{i}]")
            if trouve:
                return trouve
    elif isinstance(valeur, str) and re.match(r"\s*(bearer|basic)\s+\S", valeur, re.IGNORECASE):
        return f"{chemin} (valeur d'identification)"
    return None


def verifier_sans_secret(recette: str, adresse: str) -> dict[str, Any]:
    """La recette lue, ou `NonGardable` : un en-tête, une clé ou un paramètre d'adresse d'identification."""
    try:
        brute = yaml.safe_load(recette)
    except yaml.YAMLError as erreur:
        raise NonGardable(f"recette illisible : {erreur}") from erreur
    if not isinstance(brute, dict):
        raise NonGardable("recette illisible : un dictionnaire est attendu")
    trouve = _chercher_un_secret(brute)
    if trouve:
        raise NonGardable(f"la recette porte un élément d'identification ({trouve}) : rien n'est gardé")
    for nom, _ in parse_qsl(urlsplit(adresse).query, keep_blank_values=True):
        if _nom_secret(nom):
            raise NonGardable(f"le paramètre d'adresse « {nom} » ressemble à un jeton : rien n'est gardé")
    return brute


# ── Le souvenir ─────────────────────────────────────────────────────────────────────────────────────


@dataclass
class Souvenir:
    hote: str
    forme: str
    champs: list[str]
    collection: str
    methode: str
    adresse: str  # l'adresse de départ de la passe qui l'a gardé (remplacée par celle de la commande à la reprise)
    recette: str
    signatures: dict[str, Any]
    # ce que le plan complet avait coûté (profil + essai + fabrique), pour dire ce que la mémoire fait gagner
    cout: dict[str, float] = field(default_factory=dict)
    passes: int = 1
    maj: str = ""
    version: int = VERSION

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def depuis_dict(cls, brut: Any) -> Souvenir:
        if not isinstance(brut, dict):
            raise ValueError("un objet JSON est attendu")
        if brut.get("version") != VERSION:
            raise ValueError(f"version {brut.get('version')!r} (celle de ce Wisp : {VERSION})")
        textes = ("hote", "forme", "collection", "methode", "adresse", "recette")
        if any(not isinstance(brut.get(k), str) for k in textes):
            raise ValueError("champs texte manquants")
        if not isinstance(brut.get("champs"), list) or not isinstance(brut.get("signatures"), dict):
            raise ValueError("champs ou signatures manquants")
        cout_brut = brut.get("cout")
        cout: dict[str, float] = cast("dict[str, float]", cout_brut) if isinstance(cout_brut, dict) else {}
        return cls(
            *(
                brut[k]
                for k in ("hote", "forme", "champs", "collection", "methode", "adresse", "recette", "signatures")
            ),
            cout=cout,
            passes=int(brut.get("passes", 1)),
            maj=str(brut.get("maj", "")),
        )

    def resume(self) -> dict[str, Any]:
        """Ce que `wisp memoire methodes` montre : jamais la recette ni les signatures."""
        return {
            "hote": self.hote, "forme": self.forme, "champs": self.champs, "methode": self.methode,
            "collection": self.collection, "passes": self.passes, "maj": self.maj, "cout": self.cout,
            "empreinte": cle_de(self.adresse, self.champs).empreinte,
        }  # fmt: skip


def _recette_sans_autorisation(recette: str, brute: dict[str, Any]) -> str:
    brute = {**brute, "autorisation": AUTORISATION_ABSENTE}
    entete = "# Recette gardée par Wisp (mémoire des méthodes) ; l'autorisation n'est pas gardée.\n"
    return entete + yaml.safe_dump(brute, allow_unicode=True, sort_keys=False, width=110)


class Memoire:
    """Le dossier des méthodes gardées. Aucune méthode ne lève pour un fichier abîmé : elle le dit."""

    def __init__(self, racine: Path | None = None) -> None:
        self.racine = Path(racine) if racine is not None else dossier()
        self.avertissements_de_liste: list[str] = []

    def chemin(self, cle: Cle) -> Path:
        return self.racine / _nom_de_dossier(cle.hote) / f"{cle.empreinte}.json"

    def lire(self, cle: Cle) -> tuple[Souvenir | None, list[str]]:
        chemin = self.chemin(cle)
        if not chemin.is_file():
            return None, []
        try:
            souvenir = Souvenir.depuis_dict(json.loads(chemin.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError, KeyError) as erreur:
            return None, [f"méthode gardée ignorée ({chemin.name}) : fichier illisible ({erreur})"]
        if (souvenir.hote, souvenir.forme, tuple(souvenir.champs)) != (cle.hote, cle.forme, cle.champs):
            return None, [
                f"méthode gardée ignorée ({chemin.name}) : elle n'est pas celle de ce site, de cette forme d'adresse"
            ]
        return souvenir, []

    def ecrire(self, cle: Cle, souvenir: Souvenir) -> Path:
        """Écrit (remplace) la méthode de cette clé, de façon atomique. `NonGardable` : rien n'est écrit."""
        brute = verifier_sans_secret(souvenir.recette, souvenir.adresse)
        chemin = self.chemin(cle)
        avant, _ = self.lire(cle)
        a_garder = Souvenir(
            souvenir.hote, souvenir.forme, list(souvenir.champs), souvenir.collection, souvenir.methode,
            souvenir.adresse, _recette_sans_autorisation(souvenir.recette, brute), souvenir.signatures,
            cout=souvenir.cout or (avant.cout if avant else {}),
            passes=(avant.passes + 1) if avant else 1,
            maj=datetime.now().astimezone().isoformat(timespec="seconds"),
        )  # fmt: skip
        chemin.parent.mkdir(parents=True, exist_ok=True)
        descripteur, temporaire = tempfile.mkstemp(dir=chemin.parent, prefix=".", suffix=".tmp")
        try:
            with os.fdopen(descripteur, "w", encoding="utf-8") as sortie:
                json.dump(a_garder.en_dict(), sortie, ensure_ascii=False, indent=2)
                sortie.write("\n")
            os.replace(temporaire, chemin)
        except BaseException:
            Path(temporaire).unlink(missing_ok=True)
            raise
        return chemin

    def lister(self) -> list[Souvenir]:
        self.avertissements_de_liste = []
        trouves: list[Souvenir] = []
        for chemin in sorted(self.racine.glob("*/*.json")) if self.racine.is_dir() else []:
            try:
                trouves.append(Souvenir.depuis_dict(json.loads(chemin.read_text(encoding="utf-8"))))
            except (OSError, ValueError, TypeError, KeyError) as erreur:
                self.avertissements_de_liste.append(f"{chemin.name} ignoré : fichier illisible ({erreur})")
        return trouves

    def oublier(self, hote: str, empreinte: str | None = None) -> int:
        """Retire les méthodes gardées d'un site (ou celle d'une empreinte) ; rend leur nombre."""
        dossier_hote = self.racine / _nom_de_dossier(hote)
        if not dossier_hote.is_dir():
            return 0
        fichiers = [dossier_hote / f"{empreinte}.json"] if empreinte else sorted(dossier_hote.glob("*.json"))
        retires = 0
        for fichier in fichiers:
            if fichier.is_file():
                fichier.unlink()
                retires += 1
        if not any(dossier_hote.iterdir()):
            dossier_hote.rmdir()
        return retires


def adapter(souvenir: Souvenir, adresse: str, nom: str, autorisation: str) -> str | None:
    """La recette gardée, remise à l'adresse, au nom et à l'autorisation de la commande d'aujourd'hui ; None quand
    elle ne peut pas partir de cette adresse (le plan complet prend alors le relais)."""
    try:
        brute = yaml.safe_load(souvenir.recette)
    except yaml.YAMLError:
        return None
    if not isinstance(brute, dict):
        return None

    remplaces = [0]

    def chemin_et_requete(url: str) -> str:
        morceaux = urlsplit(url)
        return (morceaux.path or "/") + (f"?{morceaux.query}" if morceaux.query else "")

    # L'adresse entière, puis son chemin et sa requête (tels quels, et échappés comme dans un motif d'adresse de la
    # recette : `^/\?ville=lyon$`) : la recette d'une autre valeur de paramètre porte la valeur d'aujourd'hui.
    avant_apres = [(souvenir.adresse, adresse)]
    ancien, nouveau = chemin_et_requete(souvenir.adresse), chemin_et_requete(adresse)
    if ancien != nouveau and len(ancien) > 1 and "?" in ancien:
        avant_apres += [(re.escape(ancien), re.escape(nouveau)), (ancien, nouveau)]

    paires = list(avant_apres)

    def remplacer(valeur: Any) -> Any:
        if isinstance(valeur, str):
            for vieux, neuf in list(paires):
                if vieux in valeur:
                    remplaces[0] += 1
                    valeur = valeur.replace(vieux, neuf)
                    # Le remplacement ne doit pas être repris par une paire suivante : quand l'ancienne adresse est
                    # un préfixe de la nouvelle (même hôte, port différent), la paire « chemin » Ampèrerait la
                    # nouvelle adresse une seconde fois (« lhttp://…/ihttp://… »).
                    paires[:] = [(v, n) for v, n in paires if v not in neuf and n not in vieux]
                    break
            return valeur
        if isinstance(valeur, list):
            return [remplacer(v) for v in valeur]
        if isinstance(valeur, dict):
            return {k: remplacer(v) for k, v in valeur.items()}
        return valeur

    brute = remplacer(brute)
    if adresse != souvenir.adresse and not remplaces[0]:
        return None  # une autre adresse de la même forme que la recette ne porte nulle part : rien à y remettre
    brute["nom"], brute["autorisation"] = nom, autorisation
    departs = brute.get("depart")
    if not isinstance(departs, list) or not departs:
        return None
    for depart in departs:  # chaque départ est `{url, type}` (ou une adresse seule) et doit être du site demandé
        url = depart.get("url") if isinstance(depart, dict) else depart
        if urlsplit(str(url)).netloc != urlsplit(adresse).netloc:
            return None  # la recette ne part pas du site demandé : jamais appliquée à un autre site
    entete = (
        f"# Recette reprise de la mémoire des méthodes (méthode {souvenir.methode}, gardée le {souvenir.maj[:10]})\n"
    )
    return entete + yaml.safe_dump(brute, allow_unicode=True, sort_keys=False, width=110)
