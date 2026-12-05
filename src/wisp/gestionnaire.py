"""Gestionnaire d'identités (étape 4.2 du plan) : plusieurs identités persistantes se partagent une récolte.

Ce module tient ce qui est commun à la commande (`wisp recolte lancer --identites a,b,c`) et à la campagne
(bras d'une même `recolte_partagee`) :
- le **verrou de travail** d'une identité dans une récolte (`verrou_travailleur`, `travailleur_vivant`) : tenu par le
  processus qui travaille pour elle, toute sa vie ; libre, ses pages en cours sont orphelines et reviennent en file
  (`Etat.liberer_orphelines`) ;
- **rien de partagé** (`controler_identites`, au lancement, avant toute requête) : ni profil Chrome (chemin réel,
  inode, et marqueur écrit dans le profil : une copie porte le nom de l'autre), ni proxy (même serveur et même
  utilisateur), ni graine ; plusieurs identités sans proxy sur un site qui n'est pas local sont refusées (elles
  sortiraient par la même adresse) ;
- la **graine** de chaque identité (`preparer_identite`) : tirée une fois du hasard du système (`secrets`), écrite dans
  son `identite.json`, jamais dérivée d'une graine commune (graine de campagne, `random.seed`). Elle nourrit ses tirages
  (rythme des visites, lecture d'une page) : deux identités ne tirent jamais la même suite ;
- la **vie d'une identité** dans une récolte partagée (`vie_d_une_identite`) : ses visites à son rythme (ordonnanceur de
  visites, `Rythme`), jusqu'à la fin de la récolte ; bannie, plus jamais ; en alerte, elle attend la fin de l'alerte ;
- le **superviseur** (`superviser`) : une identité par processus neuf (`spawn`), ou par fil pour les tests ;
- le **renouvellement** (`Politique`, `Renouveleur`, `creer_identite_neuve`) : une identité bannie ou retirée (usure,
  `usure.py`) est remplacée par une neuve, au plus `max` fois par récolte, par le seul superviseur (un seul endroit
  compte le budget et attribue les proxys). Une identité tombée ne resservira jamais : la neuve a un autre nom, un autre
  profil, une autre graine, et rien n'est copié d'elle.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import multiprocessing
import multiprocessing.connection
import os
import queue
import random
import re
import secrets
import sys
import threading
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import IO, Any

from . import usure, visites
from .gardes import retrait_final
from .identite import (
    IdentiteRefusee,
    attribuer_proxy,
    cle_proxy,
    fin_d_alerte,
    lire_etat,
    lire_proxy,
    lire_reserve_proxy,
    ouvrir,
    racine_identites,
    retirer,
    verifier_nom,
)
from .parcours import Bilan, RefusParcours
from .proxy_identite import ProxyIdentite, ProxyInvalide
from .recettes import Recette, _est_local

DOSSIER_TRAVAILLEURS = "travailleurs"
ATTENTE_VERROU_S = 5.0  # un autre processus peut tenir ce verrou une fraction de seconde : il le teste
# Écrit dans le dossier de profil Chrome de l'identité, au premier passage par le gestionnaire : un profil copié dans
# une autre identité porte encore le nom de la première. Chrome ignore ce fichier.
MARQUEUR_PROFIL = ".identite-recolte.json"
# Rien à prendre (les autres tiennent les dernières pages) : l'attente de la file commence à ATTENTE_FILE_MIN_S,
# double à chaque visite à vide de suite, et ne dépasse jamais ATTENTE_FILE_S. Un plafond fixe de 30 s endormait
# les autres Chrome (étude réelle du 05/12/2026 : 113,9 s pour 15 pages locales avec 3 Chrome).
ATTENTE_FILE_MIN_S = 0.5
ATTENTE_FILE_S = 5.0
PAUSE_IDENTITE_PRISE_S = 5.0  # l'identité est tenue par un autre processus : pause entre deux essais (verrou à libérer)
PAS_REVEIL_S = 0.5  # l'attente de la file regarde l'événement (et la demande d'arrêt) à ce rythme
PAS_ARRET_S = 5.0  # une attente longue (écart, alerte) regarde la demande d'arrêt à ce rythme
# Fin d'une identité dans une récolte partagée, et code de sortie de son processus.
FINS = {"fini": 0, "bannie": 3, "interrompue": 4, "retiree": 5, "bloquee": 6}
# Une visite (un Chrome lancé, quelques pages lues, fermé) ne dépasse jamais ce plafond : au-delà, son processus
# s'arrête avec un message (le navigateur ne répond plus), sa page revient en file. Une visite normale dure de
# quelques secondes à quelques minutes ; une attente d'alerte ou de file n'est pas une visite. Constaté le
# 05/12/2026 : une visite sans borne a bloqué une récolte une heure.
PLAFOND_VISITE_S = 900.0
PAS_SUPERVISION_S = 60.0  # le superviseur dit toutes les minutes qui il attend
TOMBEES = ("bannie", "retiree")  # une identité qui ne servira plus jamais : de quoi la remplacer


class PartageRefuse(RefusParcours):
    """Deux identités partageraient quelque chose (profil, proxy, graine, adresse), ou une identité ne peut pas servir :
    refus avant toute requête (code 2 de la commande)."""


@dataclass(frozen=True)
class IdentiteDeRecolte:
    """Une identité prête pour une récolte partagée : son nom, sa graine, son proxy (ou None)."""

    nom: str
    graine: int
    proxy: ProxyIdentite | None = None

    @property
    def proxy_masque(self) -> str | None:
        return None if self.proxy is None else self.proxy.masque()


def _ecrire_json(chemin: Path, donnees: dict) -> None:
    temporaire = chemin.with_name(f"{chemin.name}.{os.getpid()}.tmp")
    temporaire.write_text(json.dumps(donnees, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporaire, chemin)


def preparer_identite(nom: str, *, accepter_bannie: bool = False) -> IdentiteDeRecolte:
    """Ouvre l'identité un instant (crée son dossier au besoin ; refuse une identité bannie, sauf `accepter_bannie`, ou
    prise par un autre lancement), lui donne sa graine si elle n'en a pas, pose le marqueur de son profil Chrome s'il
    manque, puis la rend. Ne lance rien, ne fait aucune requête."""
    try:
        ouverte = ouvrir(nom, maintenant=True)
    except IdentiteRefusee as erreur:
        raise PartageRefuse(str(erreur)) from None  # bannie, retirée ou prise : le message de l'identité
    try:
        donnees = ouverte.etat()
        if donnees.get("etat") == "banni" and not accepter_bannie:
            raise PartageRefuse(f"identité {nom!r} bannie : elle ne sert plus jamais")
        graine = donnees.get("graine")
        if not isinstance(graine, int) or isinstance(graine, bool):
            graine = secrets.randbits(63)  # le hasard du système : jamais une graine de campagne ni `random.seed`
            _ecrire_json(ouverte.fichier, {**donnees, "graine": graine})
        marqueur = ouverte.dossier_profil / MARQUEUR_PROFIL
        if not marqueur.exists():
            _ecrire_json(marqueur, {"nom": nom})
    finally:
        ouverte.liberer()
    return IdentiteDeRecolte(nom, graine, None)


def _etat_note(nom: str) -> str | None:
    try:
        donnees = json.loads((racine_identites() / nom / "identite.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return donnees.get("etat") if isinstance(donnees, dict) else None


def controler_identites(
    noms: Sequence[str], recette: Recette, *, ecarter_bannies: bool = False
) -> tuple[list[IdentiteDeRecolte], list[str]]:
    """Les identités d'une récolte partagée, prêtes, et celles écartées parce que bannies ou retirées
    (`ecarter_bannies`, une reprise : une identité tombée en route ne resservira jamais ; au lancement, c'est un
    refus). Lève
    `PartageRefuse` avant toute requête si quelque chose serait partagé ou si une identité ne peut pas servir."""
    if not noms:
        raise PartageRefuse("aucune identité (`--identites a,b,c`)")
    for nom in noms:
        try:
            verifier_nom(nom)
        except ValueError as erreur:
            raise PartageRefuse(str(erreur)) from None
    doubles = sorted({n for n in noms if list(noms).count(n) > 1})
    if doubles:
        raise PartageRefuse(f"identité nommée deux fois : {', '.join(doubles)}")
    ecartees = [n for n in noms if ecarter_bannies and _etat_note(n) in ("banni", "retiree")]
    gardees = [preparer_identite(n) for n in noms if n not in ecartees]
    _controler_graines(gardees)  # d'abord : une identité copiée en entier a aussi le profil de l'autre
    _controler_profils([i.nom for i in gardees])
    gardees = [IdentiteDeRecolte(i.nom, i.graine, _proxy_de(i.nom)) for i in gardees]
    _controler_proxys(gardees, recette)
    return gardees, ecartees


def _controler_profils(noms: list[str]) -> None:
    vus: dict[tuple, str] = {}
    for nom in noms:
        profil = racine_identites() / nom / "chrome"
        info = profil.stat()
        for cle in (("chemin", str(profil.resolve())), ("inode", info.st_dev, info.st_ino)):
            if cle in vus:
                raise PartageRefuse(f"identités {vus[cle]!r} et {nom!r} : même profil Chrome ({profil.resolve()})")
            vus[cle] = nom
        try:
            proprietaire = json.loads((profil / MARQUEUR_PROFIL).read_text(encoding="utf-8")).get("nom")
        except (OSError, ValueError, AttributeError):
            proprietaire = None
        if proprietaire != nom:
            raise PartageRefuse(
                f"identité {nom!r} : son profil Chrome est celui de l'identité {proprietaire!r} (copié ?) : "
                "deux identités ne partagent jamais un profil (même cookie, même visiteur)"
            )


def _controler_graines(identites: list[IdentiteDeRecolte]) -> None:
    vues: dict[int, str] = {}
    for i in identites:
        if i.graine in vues:
            raise PartageRefuse(
                f"identités {vues[i.graine]!r} et {i.nom!r} : même graine (identité copiée ?) : leurs tirages seraient "
                "les mêmes"
            )
        vues[i.graine] = i.nom


def _proxy_de(nom: str) -> ProxyIdentite | None:
    try:
        return lire_proxy(nom)
    except (ProxyInvalide, OSError) as erreur:
        message = str(erreur) if isinstance(erreur, ProxyInvalide) else "fichier illisible"
        raise PartageRefuse(f"proxy inutilisable : {message}") from None


def _controler_proxys(identites: list[IdentiteDeRecolte], recette: Recette) -> None:
    vus: dict[tuple, str] = {}
    sans = [i.nom for i in identites if i.proxy is None]
    for i in identites:
        if i.proxy is None:
            continue
        cle = (i.proxy.hote.lower(), i.proxy.port, i.proxy.utilisateur)
        if cle in vus:
            raise PartageRefuse(
                f"identités {vus[cle]!r} et {i.nom!r} : même proxy (même serveur et même utilisateur, "
                f"{i.proxy.masque()}) : elles sortiraient par la même adresse"
            )
        vus[cle] = i.nom
    if len(sans) >= 2 and not all(_est_local(h) for h in recette.hotes):
        raise PartageRefuse(
            f"identités sans proxy ({', '.join(sans)}) sur un site qui n'est pas local : elles sortiraient par la même "
            "adresse (celle du poste) ; une identité au plus sans proxy (`proxy.json`)"
        )


# ═══ Renouvellement des identités tombées ══════════════════════════════════════════════════════


class RenouvellementImpossible(Exception):
    """Une identité neuve ne peut pas être créée : le message est le motif de l'arrêt (budget, proxys)."""


@dataclass(frozen=True)
class Politique:
    """Ce que la récolte fait d'une identité tombée (bannie, ou retirée parce qu'usée) : en créer une neuve, au plus
    `max` fois par récolte (0 : jamais, une identité tombée ne resservira pas et rien ne la remplace). `prefixe` : le
    début du nom des neuves. `proxys` : les fichiers de la réserve de proxys (`identite.DOSSIER_RESERVE_PROXYS`), pris
    dans l'ordre. `seuil_usure` : le score à partir duquel une identité est retirée (`usure.py`)."""

    max: int = 0
    prefixe: str = "renouv"
    proxys: tuple[str, ...] = ()
    seuil_usure: float = usure.SEUIL_DEFAUT

    def donnees(self) -> dict[str, Any]:
        """Sous forme de données (gardée dans les options de la passe : la reprise retrouve la politique)."""
        return {"max": self.max, "prefixe": self.prefixe, "proxys": list(self.proxys), "seuil_usure": self.seuil_usure}


def prefixe_par_defaut(recette: Recette) -> str:
    """Le nom de la recette, rendu valide pour un nom d'identité (minuscules, chiffres et tirets), et raccourci."""
    propre = re.sub(r"[^a-z0-9-]+", "-", recette.nom.lower()).strip("-")[:30].strip("-")
    return f"{propre or 'recolte'}-r"


def politique_de(
    recette: Recette,
    *,
    renouveler: int | None = None,
    seuil_usure: float | None = None,
    gardee: Mapping[str, Any] | None = None,
) -> Politique:
    """La politique effective : celle de la passe quand on la reprend (`gardee`), sinon la clé `renouvellement` de la
    recette ; `--renouveler` et `--seuil-usure` l'emportent sur les deux."""
    if gardee:
        politique = Politique(
            max=int(gardee.get("max", 0)),
            prefixe=str(gardee.get("prefixe") or prefixe_par_defaut(recette)),
            proxys=tuple(gardee.get("proxys") or ()),
            seuil_usure=float(gardee.get("seuil_usure") or usure.SEUIL_DEFAUT),
        )
    else:
        cle = recette.renouvellement
        politique = Politique(
            max=cle.max if cle else 0,
            prefixe=(cle.prefixe if cle and cle.prefixe else prefixe_par_defaut(recette)),
            proxys=tuple(cle.proxys) if cle else (),
            seuil_usure=cle.seuil_usure if cle and cle.seuil_usure else usure.SEUIL_DEFAUT,
        )
    if renouveler is not None:
        politique = replace(politique, max=renouveler)
    if seuil_usure is not None:
        politique = replace(politique, seuil_usure=seuil_usure)
    return politique


def controler_reserve(politique: Politique) -> None:
    """Avant toute requête : chaque proxy de la réserve existe et est utilisable, et deux fichiers ne donnent jamais la
    même sortie (même serveur, même utilisateur). Sans effet quand rien ne sera renouvelé."""
    if politique.max == 0:
        return
    vus: dict[tuple, str] = {}
    for fichier in politique.proxys:
        try:
            _, proxy = lire_reserve_proxy(fichier)
        except (ProxyInvalide, OSError) as erreur:
            raise PartageRefuse(
                f"renouvellement : {erreur if isinstance(erreur, ProxyInvalide) else 'illisible'}"
            ) from None
        cle = cle_proxy(proxy)
        if cle in vus:
            raise PartageRefuse(
                f"renouvellement : les proxys de réserve {vus[cle]!r} et {fichier!r} ont le même serveur et le même "
                f"utilisateur ({proxy.masque()}) : deux identités sortiraient par la même adresse"
            )
        vus[cle] = fichier


def _proxy_note(nom: str) -> ProxyIdentite | None:
    try:
        return lire_proxy(nom)
    except (ProxyInvalide, OSError):
        return None  # illisible : on ne peut pas le comparer


def _tombee(nom: str) -> bool:
    return _etat_note(nom) in ("banni", "retiree")


def creer_identite_neuve(
    politique: Politique, recette: Recette, noms_de_la_recolte: Sequence[str]
) -> IdentiteDeRecolte:
    """Une identité NEUVE pour remplacer une tombée : un nom jamais pris (`<prefixe>-<n>`, aucun dossier existant n'est
    réutilisé), un profil Chrome neuf, une graine neuve tirée du hasard du système, et rien copié d'une ancienne. Son
    proxy : le premier de la réserve qu'aucune identité de la récolte (même tombée) n'a utilisé ; sans réserve, aucun
    (refusé si une autre identité encore active sort déjà sans proxy et que le site n'est pas local). Lève
    `RenouvellementImpossible` (le motif de l'arrêt) quand aucune identité sûre ne peut être créée."""
    choisi: tuple[dict[str, Any], ProxyIdentite] | None = None
    if politique.proxys:
        utilises = {cle_proxy(p) for n in noms_de_la_recolte if (p := _proxy_note(n)) is not None}
        for fichier in politique.proxys:
            try:
                donnees, proxy = lire_reserve_proxy(fichier)
            except (ProxyInvalide, OSError) as erreur:
                motif = erreur if isinstance(erreur, ProxyInvalide) else "illisible"
                raise RenouvellementImpossible(f"proxy de réserve inutilisable : {motif}") from None
            if cle_proxy(proxy) not in utilises:
                choisi = (donnees, proxy)
                break
        if choisi is None:
            raise RenouvellementImpossible(
                f"plus aucun proxy non utilisé dans la réserve ({len(politique.proxys)} fichier(s), tous déjà pris par "
                "une identité de la récolte)"
            )
    else:
        sans = [n for n in noms_de_la_recolte if not _tombee(n) and _proxy_note(n) is None]
        if sans and not all(_est_local(h) for h in recette.hotes):
            raise RenouvellementImpossible(
                f"pas de proxy pour une identité neuve ({', '.join(sans)} sort déjà sans proxy, par l'adresse du "
                "poste) : sur un site qui n'est pas local, il faut une réserve de proxys (`renouvellement.proxys`)"
            )
    existants = set(noms_de_la_recolte)
    numero = 1
    while (
        f"{politique.prefixe}-{numero}" in existants or (racine_identites() / f"{politique.prefixe}-{numero}").exists()
    ):
        numero += 1
    nom = verifier_nom(f"{politique.prefixe}-{numero}")
    neuve = preparer_identite(nom)  # dossier, profil Chrome neuf (vide), graine du système, marqueur du profil
    if choisi is None:
        return neuve
    attribuer_proxy(nom, choisi[0])
    return IdentiteDeRecolte(nom, neuve.graine, _proxy_de(nom))


class Renouveleur:
    """Le remplacement des identités tombées, dans le processus qui supervise : un seul endroit compte le budget et
    attribue les proxys. Appelé à la fin d'une identité bannie ou retirée ; rend la tâche de la neuve, ou None (la
    récolte continue avec les autres, ou s'arrête si c'était la dernière : le motif est gardé).

    `modele` : le parcours de la récolte partagée (son état : budget déjà consommé, identités de la passe) ;
    `fabrique(identite)` : la tâche d'une identité (une vie, dans son processus)."""

    def __init__(
        self,
        politique: Politique,
        recette: Recette,
        modele: Any,
        fabrique: Callable[[IdentiteDeRecolte], Callable[[], str]],
        ecran: Callable[[str], None] = lambda _message: None,
    ) -> None:
        self.politique, self.recette, self.modele = politique, recette, modele
        self._fabrique, self._ecran = fabrique, ecran
        self.dernier_motif: str | None = None

    def __call__(self, nom: str, fin: str) -> tuple[str, Callable[[], str]] | None:
        """Le remplacement d'une identité qui vient de finir (`bannie` ou `retiree`) : (nom, tâche) de la neuve."""
        neuve = self.creer(nom, fin)
        return None if neuve is None else (neuve.nom, self._fabrique(neuve))

    def creer(self, nom: str, fin: str) -> IdentiteDeRecolte | None:
        """Crée l'identité neuve qui remplace `nom` et la note dans l'état de la passe (un seul geste : coupée avant, la
        neuve n'existe pas pour la récolte ; coupée après, la reprise la trouve). None : pas de remplaçante (budget
        épuisé, proxys épuisés, récolte déjà finie), le motif est gardé et noté."""
        if self.politique.max == 0 or self.modele.passe_finie():
            return None
        refus = getattr(self.modele, "refus_explicite", lambda: None)()
        if refus is not None:  # l'hôte a refusé l'accès (`gardes`) : une identité neuve le contournerait
            return self._refuser(nom, fin, f"refus explicite d'accès reçu dans la passe ({refus.get('detail', '')})")
        utilise = self.modele.nb_renouvellements()
        if utilise >= self.politique.max:
            return self._refuser(nom, fin, f"budget de renouvellement épuisé ({utilise} sur {self.politique.max})")
        try:
            neuve = creer_identite_neuve(self.politique, self.recette, self.modele.noms_identites())
        except (RenouvellementImpossible, PartageRefuse) as erreur:
            return self._refuser(nom, fin, str(erreur))
        self.modele.noter_renouvellement(nom, fin, neuve.nom, neuve.proxy_masque)
        self._ecran(
            f"identité {nom} {'bannie' if fin == 'bannie' else 'retirée'} : remplacée par {neuve.nom} "
            f"(renouvellement {utilise + 1} sur {self.politique.max})"
        )
        return neuve

    def _refuser(self, nom: str, fin: str, motif: str) -> None:
        self.dernier_motif = motif
        self.modele.noter_renouvellement_refuse(nom, fin, motif)
        self._ecran(f"identité {nom} non remplacée : {motif}")
        return None

    def remplacer_les_tombees(
        self, tombees: Sequence[str], deja_remplacees: Collection[str]
    ) -> list[IdentiteDeRecolte]:
        """À la reprise : les identités tombées avant la coupure que rien ne remplace encore (la coupure est venue entre
        le bannissement et la création de la neuve) reçoivent leur remplaçante, dans la limite du budget. Celles qui ont
        déjà la leur (notée dans l'état de la passe) ne sont pas refaites."""
        creees = []
        for nom in tombees:
            if nom in deja_remplacees:
                continue
            neuve = self.creer(nom, "bannie" if _etat_note(nom) == "banni" else "retiree")
            if neuve is None:
                break  # budget ou proxys épuisés : le motif est gardé
            creees.append(neuve)
        return creees


def _chemin_verrou(dossier: Path, nom: str) -> Path:
    return Path(dossier) / DOSSIER_TRAVAILLEURS / f"{verifier_nom(nom)}.verrou"


def verrou_travailleur(dossier: Path, nom: str, attente_s: float = ATTENTE_VERROU_S) -> IO[str]:
    """Prend le verrou de travail de l'identité `nom` dans la récolte `dossier` et le rend ouvert : le processus le
    garde (référence vivante) tant qu'il travaille pour elle ; il disparaît avec lui, même tué. Un autre processus peut
    le tenir un instant pour tester s'il est libre (`travailleur_vivant`) : on réessaie pendant `attente_s`. Pris par un
    autre travailleur au-delà : `BlockingIOError` (une identité ne travaille qu'à un endroit à la fois)."""
    chemin = _chemin_verrou(dossier, nom)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fichier = chemin.open("a+", encoding="utf-8")
    limite = time.monotonic() + attente_s
    while True:
        try:
            fcntl.flock(fichier, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fichier
        except OSError:
            if time.monotonic() >= limite:
                fichier.close()
                raise BlockingIOError(
                    f"identité {nom!r} : un autre processus travaille déjà pour elle ({chemin})"
                ) from None
            time.sleep(0.05)


def travailleur_vivant(dossier: Path, nom: str) -> bool:
    """Vrai si un processus tient le verrou de travail de `nom` dans cette récolte (essai non bloquant, aussitôt
    relâché). Faux : personne ne travaille pour elle, ses pages en cours sont orphelines."""
    chemin = _chemin_verrou(dossier, nom)
    if not chemin.exists():
        return False
    with chemin.open("a+", encoding="utf-8") as fichier:
        try:
            fcntl.flock(fichier, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(fichier, fcntl.LOCK_UN)
        return False


# ═══ Vie d'une identité dans une récolte partagée ══════════════════════════════════════════════


@dataclass(frozen=True)
class Rythme:
    """Le rythme des visites d'une identité : l'ordonnanceur de visites par défaut (plage 8 h à 23 h, écart de 45 à
    180 min tiré, 5 à 40 pages par visite, 120 pages par heure et 200 par jour) ; pour un essai, des pages et un
    écart fixes, une autre plage (`(0, 24)` : à toute heure). Les plafonds par heure et par jour restent ceux de
    l'ordonnanceur."""

    pages: int | None = None
    ecart_min: float | None = None
    plage: tuple[int, int] | None = None

    def ordonnanceur(
        self, graine: int, horloge: Callable[[], datetime], dormir: Callable[[float], None]
    ) -> visites.Ordonnanceur:
        champs: dict = {}
        if self.pages is not None:
            champs.update(pages_min=self.pages, pages_med=self.pages, pages_max=self.pages)
        if self.ecart_min is not None:
            champs.update(ecart_min_min=self.ecart_min, ecart_med_min=self.ecart_min, ecart_max_min=self.ecart_min)
        if self.plage is not None:
            champs["plage"] = tuple(self.plage)
            if tuple(self.plage) == (0, 24):  # à toute heure : aucune visite repoussée au lendemain
                champs["duree_visite_max_min"] = 0
        reglages = replace(visites.Reglages(), **champs)
        return visites.Ordonnanceur(reglages, random.Random(f"{graine}:ordonnanceur"), horloge, dormir)


class _Arret(Exception):
    """Arrêt demandé pendant une attente."""


def _maintenant() -> datetime:
    return datetime.now().astimezone()


def vie_d_une_identite(
    nom: str,
    graine: int,
    visiter: Callable[[int, random.Random], Bilan],
    rythme: Rythme,
    *,
    horloge: Callable[[], datetime] = _maintenant,
    dormir: Callable[[float], None] = time.sleep,
    arret: Callable[[], bool] = lambda: False,
    attente_file_s: float = ATTENTE_FILE_S,
    ecran: Callable[[str], None] = lambda _message: None,
    seuil_usure: float | None = usure.SEUIL_DEFAUT,
    reveil: Callable[[], bool] | None = None,
    decideur_retrait: Callable[[dict], bool | None] | None = None,
) -> str:
    """Les visites d'une identité dans une récolte partagée, jusqu'à la fin. Rend `fini` (plus rien à faire pour
    personne), `bannie`, `retiree` (usée) ou `interrompue`.

    Avant chaque visite, l'état de l'identité est relu : bannie ou retirée, elle ne visite plus jamais ; dont le score
    d'usure (`usure.py`) atteint `seuil_usure` (None : jamais), elle est retirée (état `retiree`, jamais effacée) avant
    que le site ne la bannisse ; en alerte, elle attend la fin de l'alerte (`identite.ATTENTE_ALERTE_S`). Chaque visite
    commence à l'heure de son ordonnanceur (tiré de
    SA graine) et lit au plus le nombre de pages qu'il donne : `visiter(pages, alea)`, où `alea` vient aussi de sa
    graine. Une visite qui n'a rien pu prendre (les autres tiennent les dernières pages) n'est pas comptée : la file
    est relue à l'événement que dit `reveil` (une page est revenue en file, ou plus personne ne tient rien), regardé
    toutes les `PAS_REVEIL_S`, au plus `attente_file_s` plus tard (le plafond ; sans `reveil`, c'est la durée de
    l'attente)."""

    def patienter(secondes: float) -> None:
        fin = horloge() + timedelta(seconds=secondes)
        while True:
            if arret():
                raise _Arret
            reste = (fin - horloge()).total_seconds()
            if reste <= 0:
                return
            dormir(min(reste, PAS_ARRET_S))

    vides = 0  # visites à vide de suite : l'attente double à chacune (0,5 s, 1 s, 2 s… `attente_file_s` au plus)

    def patienter_la_file() -> None:
        """Attend un événement de la file, au plus la durée progressive ; sans `reveil`, la durée entière."""
        nonlocal vides
        duree = min(attente_file_s, ATTENTE_FILE_MIN_S * 2**vides)
        vides += 1
        if reveil is None:
            patienter(duree)
            return
        fin = horloge() + timedelta(seconds=duree)
        while True:
            if arret():
                raise _Arret
            reste = (fin - horloge()).total_seconds()
            if reste <= 0 or reveil():
                return
            dormir(min(reste, PAS_REVEIL_S))

    ordonnanceur = rythme.ordonnanceur(graine, horloge, patienter)
    numero = 0
    try:
        while True:
            if arret():
                return "interrompue"
            donnees = lire_etat(nom) or {}
            if donnees.get("etat") == "banni":
                ecran(f"identité {nom} bannie : plus aucune visite ({donnees.get('raison', '')})")
                return "bannie"
            if donnees.get("etat") == "retiree":
                ecran(f"identité {nom} retirée : plus aucune visite ({donnees.get('raison', '')})")
                return "retiree"
            regle = usure.depasse(donnees, seuil_usure, horloge())
            modele = None
            if decideur_retrait is not None:
                try:
                    modele = decideur_retrait(donnees)  # le modèle peut AVANCER le retrait, jamais le retarder
                except Exception:  # noqa: BLE001 — un modèle qui plante : la règle seule
                    modele = None
            if retrait_final(regle, modele):
                score = usure.score(donnees, horloge())
                if regle:
                    raison = f"usure : score {score:g} au seuil {seuil_usure:g}"
                else:
                    raison = f"retrait anticipé par le modèle : score {score:g}"
                if retirer(nom, raison):
                    ecran(f"identité {nom} retirée ({raison}) : plus aucune visite")
                    return "retiree"
            fin = fin_d_alerte(donnees, horloge())
            if fin is not None and fin > horloge():
                ecran(f"identité {nom} en alerte : aucune visite avant {fin.isoformat(timespec='seconds')}")
                patienter((fin - horloge()).total_seconds())
                continue
            prevue = ordonnanceur.attendre_prochaine()
            numero += 1
            try:
                bilan = visiter(prevue.pages, random.Random(f"{graine}:visite:{numero}"))
            except IdentiteRefusee as refus:  # l'état relu au tour suivant décide ; prise ailleurs : on réessaie
                ecran(f"identité {nom} : {refus}")
                if (lire_etat(nom) or {}).get("etat", "ok") == "ok":
                    # Tenue par un autre processus : l'événement « file disponible » ne dit rien de la libération du
                    # verrou, et la file contient peut-être des pages (`reveil` vrai) : pause bornée, jamais un
                    # nouvel essai immédiat.
                    patienter(min(PAUSE_IDENTITE_PRISE_S, attente_file_s))
                continue
            if bilan.statut == "interrompue":
                return "interrompue"
            if bilan.resume.get("travail_fini"):
                return "fini"
            lancement = bilan.resume["lancement"]
            demandees = lancement["pages"] + lancement.get("relectures", 0)
            if bilan.statut in ("attente", "finie") and demandees == 0:
                patienter_la_file()  # rien n'a été demandé : ce n'est pas une visite
                continue
            vides = 0
            ordonnanceur.terminer(prevue, demandees)
    except (_Arret, KeyboardInterrupt):
        return "interrompue"


@contextlib.contextmanager
def garde_de_visite(
    nom: str,
    plafond_s: float | None,
    ecran: Callable[[str], None],
    *,
    sortir: Callable[[int], None] = os._exit,
) -> Iterator[None]:
    """Borne une visite : si elle dure plus de `plafond_s`, le message le dit et le processus sort (`sortir`, code
    `FINS["bloquee"]`) ; la page tenue revient en file au prochain départ (le verrou de travail tombe avec le
    processus).
    `plafond_s` None : pas de garde (identités en fils des tests : sortir tuerait tout le processus de test)."""
    if plafond_s is None:
        yield
        return

    def couper() -> None:
        ecran(
            f"identité {nom} : visite sans fin au-delà du plafond de {plafond_s:g} s (navigateur bloqué ?) : "
            "le processus s'arrête, sa page revient en file"
        )
        sortir(FINS["bloquee"])

    minuteur = threading.Timer(plafond_s, couper)
    minuteur.daemon = True
    minuteur.start()
    try:
        yield
    finally:
        minuteur.cancel()


def _dans_un_processus(tache: Callable[[], str]) -> None:
    sys.exit(FINS.get(tache(), 1))


def superviser(
    taches: Mapping[str, Callable[[], str]],
    *,
    en_fils: bool = False,
    remplacer: Callable[[str, str], tuple[str, Callable[[], str]] | None] | None = None,
    pas_s: float = PAS_SUPERVISION_S,
    ecran: Callable[[str], None] = lambda message: print(message, flush=True),
) -> dict[str, str]:
    """Fait vivre chaque identité dans son propre processus neuf (`spawn`), toutes en même temps, et rend la fin de
    chacune (`fini`, `bannie`, `retiree`, `interrompue`, ou l'erreur). Aucune ne partage de mémoire avec une autre :
    elles ne se parlent que par l'état de la récolte. `en_fils` : des fils au lieu des processus (tests ; les tâches
    n'ont alors pas besoin d'être sérialisables).

    `remplacer(nom, fin)` : appelé ICI (le seul processus qui compte le budget), dès qu'une identité finit `bannie` ou
    `retiree`, il rend la tâche d'une identité neuve `(nom, tâche)`, lancée aussitôt, ou None (pas de remplaçante). Une
    identité qui a fini ne reprend jamais : la neuve a un autre nom, un autre profil, une autre graine."""
    fins: dict[str, str] = {}
    en_cours: set[str] = set()
    if en_fils:
        terminees: queue.Queue[tuple[str, str]] = queue.Queue()

        def courir(nom: str, tache: Callable[[], str]) -> None:
            try:
                fin = tache()
            except BaseException as erreur:  # noqa: BLE001 — une identité en erreur n'arrête pas les autres
                fin = f"erreur : {type(erreur).__name__}: {erreur}"
            terminees.put((nom, fin))

        def lancer(nom: str, tache: Callable[[], str]) -> None:
            threading.Thread(target=courir, args=(nom, tache), name=f"identite-{nom}").start()

        def attendre() -> tuple[str, str] | None:
            try:
                return terminees.get(timeout=pas_s)
            except queue.Empty:
                return None

        def interrompre() -> None:
            pass

    else:
        contexte = multiprocessing.get_context("spawn")
        processus: dict[str, Any] = {}
        codes = {code: fin for fin, code in FINS.items()}

        def lancer(nom: str, tache: Callable[[], str]) -> None:
            processus[nom] = contexte.Process(target=_dans_un_processus, args=(tache,), name=f"identite-{nom}")
            processus[nom].start()

        def attendre() -> tuple[str, str] | None:
            for nom in sorted(en_cours):
                if processus[nom].exitcode is not None:
                    code = processus[nom].exitcode
                    return nom, codes.get(code, f"erreur (code {code})")
            multiprocessing.connection.wait([processus[nom].sentinel for nom in en_cours], timeout=pas_s)
            return None

        def interrompre() -> None:  # le Ctrl-C atteint aussi les processus des identités : chacune finit proprement
            for nom in en_cours:
                processus[nom].join(timeout=60)

    try:
        for nom, tache in taches.items():
            lancer(nom, tache)
            en_cours.add(nom)
        debut_attente = time.monotonic()
        while en_cours:
            fini = attendre()
            if fini is None:  # personne n'a fini dans ce pas : le dire (jamais d'attente muette)
                ecran(
                    f"le superviseur attend {', '.join(sorted(en_cours))} depuis "
                    f"{(time.monotonic() - debut_attente) / 60:.1f} min"
                )
                continue
            debut_attente = time.monotonic()
            nom, fin = fini
            en_cours.discard(nom)
            fins[nom] = fin
            if remplacer is not None and fin in TOMBEES:
                try:
                    suite = remplacer(nom, fin)
                except Exception as erreur:  # noqa: BLE001 — les autres identités finissent leur visite proprement
                    fins[f"remplacement de {nom}"] = f"erreur : {type(erreur).__name__}: {erreur}"
                    suite = None
                if suite is not None:
                    lancer(*suite)
                    en_cours.add(suite[0])
    except KeyboardInterrupt:
        interrompre()
        raise
    return fins


def decrire_identites(etat: Any, passe: int, options: Mapping[str, Any] | None) -> dict[str, Any]:
    """Les identités d'une récolte partagée, pour `resume.json` et `wisp recolte etat` : chacune avec son état (`ok`,
    `alerte`, `banni`, `retiree`), son score d'usure et ses compteurs, ses pages, son origine (`initiale`, ou
    `renouvelee` : de qui elle prend la place) et sa remplaçante ; puis le renouvellement : budget, créées, retirées,
    bannies, remplacements refusés (avec leur motif)."""
    evenements = etat.evenements(passe)
    creees = [e["detail"] for e in evenements if e["genre"] == "renouvellement"]
    refus = [e["detail"] for e in evenements if e["genre"] == "renouvellement_refuse"]
    remplacante = {c["ancienne"]: c["neuve"] for c in creees}
    remplacee = {c["neuve"]: c["ancienne"] for c in creees}
    pages = etat.pages_par_identite(passe)
    identites: dict[str, dict[str, Any]] = {}
    for i in etat.identites(passe):
        donnees = lire_etat(i["nom"]) or {}
        identites[i["nom"]] = {
            "etat": donnees.get("etat", "inconnue") if donnees else "inconnue",
            "proxy": i["proxy"],
            "lues": pages.get(i["nom"], {}).get("lues", 0),
            "echecs": pages.get(i["nom"], {}).get("echecs", 0),
            "visites": i["visites"],
            "ajoutee_le": i["ajoutee_le"],
            "usure": usure.detail(donnees) if donnees else None,
            "origine": "renouvelee" if i["nom"] in remplacee else "initiale",
            "remplace": remplacee.get(i["nom"]),
            "remplacee_par": remplacante.get(i["nom"]),
        }
    politique = (options or {}).get("renouvellement") or {}
    return {
        "identites": identites,
        "renouvellement": {
            "max": politique.get("max"),
            "seuil_usure": politique.get("seuil_usure"),
            "utilise": len(creees),
            "creees": [c["neuve"] for c in creees],
            "retirees": [nom for nom, i in identites.items() if i["etat"] == "retiree"],
            "bannies": [nom for nom, i in identites.items() if i["etat"] == "banni"],
            "refus": refus,
        },
    }
