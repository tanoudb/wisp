"""Identité persistante du moteur : un dossier par visiteur (profil Chrome, état, journal des visites, verrou).

Disposition (I4, `docs/recherche/identite-qui-dure-2026-11-12.md` § 5.2) :

    <racine>/<nom>/identite.json   nom, date de création, état (ok, alerte, banni), `alerte_le` / `banni_le` et
                                   `raison` après un signe de la sentinelle, `porte_franchie_le` (§ 5.5), `connexions`
                                   (compte → date de la connexion, I10 ; jamais de mot de passe)
                   chrome/         dossier de profil de Chrome (cookies, stockage, cache)
                   visites.jsonl   une ligne par visite
                   verrou          un seul processus à la fois sur une identité
                   proxy.json      facultatif : le proxy de l'identité, avec ses identifiants (0600, jamais lisible par
                                   un autre ; `docs/recherche/proxy-par-identite-2026-11-17.md`)

La racine est `outputs/identites` (ignoré par git), ou `WISP_IDENTITES` (tests). Ce n'est jamais une
option de campagne : une option ne doit pas pouvoir pointer vers le profil d'une personne.

Après un signe d'alerte (I6, § 5.5) : `alerte` refuse l'identité pendant `ATTENTE_ALERTE_S` (1 h) sauf `maintenant` ;
`banni` la refuse pour toujours et rien ne l'efface. La sentinelle ne fait que s'arrêter : ici, on ne fait que noter.

Usure (`usure.py`) : `identite.json` garde les compteurs de l'identité (`usure` : défis, alertes, refus de ressource,
pages lues). Au-delà d'un seuil, la récolte la retire AVANT le bannissement : état `retiree`, refusée pour toujours
comme une bannie, jamais effacée (son dossier et son profil restent).
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import stat
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import usure
from .proxy_identite import ProxyIdentite, ProxyInvalide, analyser
from .reglages import outputs

NOM_VALIDE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
ETATS = ("ok", "alerte", "banni", "retiree")
VERDICTS = ("alerte", "banni")
ATTENTE_ALERTE_S = 3600  # une identité en alerte ne sert pas avant 1 h (comme `parcours.ATTENTE_APRES_ALERTE_S`)
FICHIER_PROXY = "proxy.json"
DOSSIER_RESERVE_PROXYS = "proxys"  # sous la racine des identités : les proxys des identités neuves (renouvellement)


class IdentiteRefusee(RuntimeError):
    """L'identité ne peut pas servir maintenant (bannie, retirée, ou déjà prise par un autre lancement)."""


def verifier_nom(nom: str) -> str:
    if not isinstance(nom, str) or not NOM_VALIDE.fullmatch(nom):
        raise ValueError(
            f"nom d'identité invalide : {nom!r} (minuscules, chiffres et tirets, 40 caractères au plus, "
            "commence par une lettre ou un chiffre)"
        )
    return nom


def racine_identites() -> Path:
    valeur = os.environ.get("WISP_IDENTITES")
    return Path(valeur) if valeur else outputs() / "identites"


def _maintenant() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _aware(quand: datetime) -> datetime:
    return quand if quand.tzinfo is not None else quand.replace(tzinfo=UTC)


def _date(texte: object) -> datetime | None:
    try:
        return _aware(datetime.fromisoformat(str(texte)))
    except ValueError:
        return None


def age_jours(nom: str) -> int:
    """Âge en jours de l'identité ; 0 si elle n'existe pas encore."""
    fichier = racine_identites() / verifier_nom(nom) / "identite.json"
    try:
        creee = datetime.fromisoformat(json.loads(fichier.read_text(encoding="utf-8"))["creee_le"])
    except (OSError, ValueError, KeyError):
        return 0
    return max(0, (datetime.now(UTC) - creee).days)


def lire_etat(nom: str) -> dict[str, Any] | None:
    """L'état noté de l'identité (`identite.json`), lu sans verrou ni création : la campagne le consulte avant chaque
    créneau d'un bras espacé (I9), y compris avant d'ouvrir le pilote. None si l'identité n'existe pas, ou illisible."""
    fichier = racine_identites() / verifier_nom(nom) / "identite.json"
    try:
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return donnees if isinstance(donnees, dict) else None


def fin_d_alerte(donnees: dict[str, Any], maintenant: datetime) -> datetime | None:
    """Quand une identité en alerte pourra resservir : `alerte_le` + `ATTENTE_ALERTE_S` (même règle que
    `controler_etat`). None si elle n'est pas en alerte. Date illisible : l'attente court depuis `maintenant`."""
    if donnees.get("etat") != "alerte":
        return None
    depuis = _date(donnees.get("alerte_le")) or _aware(maintenant)
    return depuis + timedelta(seconds=ATTENTE_ALERTE_S)


def controler_etat(
    nom: str, donnees: dict[str, Any], horloge: Callable[[], datetime], *, maintenant: bool = False
) -> None:
    """La règle d'admission d'une identité, à l'ouverture comme avant chaque visite : bannie, jamais ; en alerte,
    pas avant `ATTENTE_ALERTE_S` (sauf `maintenant`). Lève `IdentiteRefusee`."""
    etat = donnees.get("etat", "ok")
    if etat == "banni":
        raise IdentiteRefusee(f"identité {nom!r} bannie : elle ne sert plus jamais")
    if etat == "retiree":
        raise IdentiteRefusee(f"identité {nom!r} retirée (usure) : elle ne sert plus jamais")
    if etat == "alerte" and not maintenant:
        depuis = _date(donnees.get("alerte_le"))
        ecoule = (horloge() - depuis).total_seconds() if depuis else 0.0
        if ecoule < ATTENTE_ALERTE_S:
            reste = int((ATTENTE_ALERTE_S - ecoule) // 60) + 1
            raise IdentiteRefusee(
                f"identité {nom!r} en alerte ({donnees.get('raison', 'raison inconnue')}) : "
                f"attendre encore {reste} min, ou `--maintenant`"
            )


class Identite:
    """Une identité ouverte : verrou pris, état vérifié. `liberer()` rend le verrou."""

    def __init__(self, nom: str, dossier: Path, verrou, horloge: Callable[[], datetime] | None = None) -> None:
        self.nom = nom
        self.dossier = dossier
        self._verrou = verrou
        self._horloge = horloge or (lambda: datetime.now(UTC))
        self._visite: dict[str, Any] | None = None
        self._verdict: str | None = None  # `alerte` ou `banni` marqué pendant la visite en cours

    @property
    def dossier_profil(self) -> Path:
        return self.dossier / "chrome"

    @property
    def fichier(self) -> Path:
        return self.dossier / "identite.json"

    def etat(self) -> dict[str, Any]:
        return json.loads(self.fichier.read_text(encoding="utf-8"))

    def verifier_etat(self) -> None:
        """Relit l'état et refuse si l'identité ne peut plus servir (bannie, alerte récente) : à appeler avant chaque
        lancement de Chrome, l'état ayant pu changer depuis `ouvrir` (une visite d'avant l'a marquée)."""
        controler_etat(self.nom, self.etat(), self._horloge)

    def debut_visite(self, details: dict[str, Any] | None = None) -> None:
        self._visite = {"debut": _maintenant(), **(details or {})}

    def _ecrire(self, donnees: dict[str, Any]) -> None:
        temporaire = self.fichier.with_suffix(".tmp")
        temporaire.write_text(json.dumps(donnees, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporaire, self.fichier)

    def marquer(self, verdict: str, raison: str, quand: datetime | None = None) -> None:
        """Note le verdict de la sentinelle (`alerte` ou `banni`) avec sa date et sa raison. Un bannissement ne se
        remplace jamais ; la visite en cours finira avec ce statut."""
        if verdict not in VERDICTS:
            raise ValueError(f"verdict inconnu : {verdict!r} (admis : {', '.join(VERDICTS)})")
        quand = _aware(quand or self._horloge())
        donnees = self.etat()
        if donnees.get("etat") != "banni":
            donnees.update({"etat": verdict, f"{verdict}_le": quand.isoformat(timespec="seconds"), "raison": raison})
            donnees["usure"] = _plus(donnees, "alertes", 1)
            self._ecrire(donnees)
        self._verdict = "banni" if donnees.get("etat") == "banni" else verdict

    def compter(self, compteur: str, n: int = 1) -> None:
        """Ajoute `n` au compteur d'usure `compteur` (`usure.COMPTEURS`) : défi rencontré, refus de ressource…"""
        if compteur not in usure.COMPTEURS:
            raise ValueError(f"compteur d'usure inconnu : {compteur!r} (admis : {', '.join(usure.COMPTEURS)})")
        donnees = self.etat()
        self._ecrire({**donnees, "usure": _plus(donnees, compteur, n)})

    def usure(self) -> dict[str, Any]:
        """Les compteurs, l'âge et le score d'usure de l'identité (`usure.detail`)."""
        return usure.detail(self.etat())

    def retirer(self, raison: str, quand: datetime | None = None) -> bool:
        """Retire l'identité (état `retiree`, avec sa date et sa raison) : elle ne sert plus jamais ; rien n'est effacé.
        Une identité bannie reste bannie (rend False)."""
        donnees = self.etat()
        if donnees.get("etat") == "banni":
            return False
        quand = _aware(quand or self._horloge())
        donnees.update({"etat": "retiree", "retiree_le": quand.isoformat(timespec="seconds"), "raison": raison})
        self._ecrire(donnees)
        return True

    def noter_porte(self, quand: datetime) -> None:
        """Date du dernier passage de la porte d'entrée du site (défi franchi)."""
        donnees = self.etat()
        donnees["porte_franchie_le"] = _aware(quand).isoformat(timespec="seconds")
        self._ecrire(donnees)

    def porte_franchie_le(self) -> datetime | None:
        valeur = self.etat().get("porte_franchie_le")
        return _date(valeur) if valeur else None

    def noter_connexion(self, compte: str, quand: datetime | None = None) -> None:
        """L'identité s'est connectée à `compte` (I10) : l'identifiant et la date, jamais le mot de passe. Le
        cookie de connexion vit dans le profil Chrome ; cette note dit au scénario de lire l'espace sans se reconnecter,
        et qu'un renvoi vers la connexion est un signe d'alerte."""
        donnees = self.etat()
        brut = donnees.get("connexions")
        connexions: dict[str, Any] = brut if isinstance(brut, dict) else {}
        connexions[compte] = _aware(quand or self._horloge()).isoformat(timespec="seconds")
        self._ecrire({**donnees, "connexions": connexions})

    def connectee_a(self, compte: str) -> datetime | None:
        """Date de la connexion notée à `compte`, ou None (jamais connectée, ou date illisible)."""
        connexions = self.etat().get("connexions")
        valeur = connexions.get(compte) if isinstance(connexions, dict) else None
        return _date(valeur) if valeur else None

    def fin_visite(self, pages: int, statut: str | None = None) -> None:
        """Journalise la visite. Sans `statut` : celui que la sentinelle a marqué, sinon `ok`. Une visite `ok` finie
        sur une identité qui sortait d'une alerte la remet à l'état `ok` : l'attente est derrière elle."""
        statut = statut or self._verdict or "ok"
        self._verdict = None
        donnees = self.etat()
        if pages > 0:
            donnees["usure"] = _plus(donnees, "pages", pages)
        if statut == "ok" and donnees.get("etat") == "alerte":
            donnees = {k: v for k, v in donnees.items() if k not in ("alerte_le", "raison")} | {"etat": "ok"}
        self._ecrire(donnees)
        if self._visite is None:
            return
        ligne = {**self._visite, "fin": _maintenant(), "pages": pages, "statut": statut}
        self._visite = None
        with (self.dossier / "visites.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")

    def liberer(self) -> None:
        if self._verrou is not None:
            try:
                fcntl.flock(self._verrou, fcntl.LOCK_UN)
            finally:
                self._verrou.close()
                self._verrou = None


def ouvrir(nom: str, *, horloge: Callable[[], datetime] | None = None, maintenant: bool = False) -> Identite:
    """Ouvre (ou crée) l'identité : refuse si elle est bannie, en alerte depuis moins d'une heure (sauf `maintenant`),
    ou déjà utilisée par un autre lancement. L'horloge est injectable (tests)."""
    horloge = horloge or (lambda: datetime.now(UTC))
    verifier_nom(nom)
    dossier = racine_identites() / nom
    dossier.mkdir(parents=True, exist_ok=True, mode=0o700)
    dossier.chmod(0o700)
    verrou = (dossier / "verrou").open("a+")
    try:
        fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        verrou.close()
        raise IdentiteRefusee(f"identité {nom!r} déjà utilisée par un autre lancement (verrou pris)") from None
    try:
        fichier = dossier / "identite.json"
        if fichier.exists():
            controler_etat(nom, json.loads(fichier.read_text(encoding="utf-8")), horloge, maintenant=maintenant)
        else:
            fichier.write_text(
                json.dumps({"nom": nom, "creee_le": _maintenant(), "etat": "ok"}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        (dossier / "chrome").mkdir(exist_ok=True, mode=0o700)
    except BaseException:
        fcntl.flock(verrou, fcntl.LOCK_UN)
        verrou.close()
        raise
    return Identite(nom, dossier, verrou, horloge)


def marquer_sensible(nom: str, mission: str) -> bool:
    """Note dans `identite.json` (clé `sensible`) que l'identité a servi à la mission sensible `mission` : ses
    tentatives ne seront jamais versées à la mémoire partagée, même plus tard hors mission sensible. Rend False si
    l'identité n'existe pas encore (rien n'est créé)."""
    fichier = racine_identites() / verifier_nom(nom) / "identite.json"
    try:
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    missions = donnees.get("sensible") if isinstance(donnees.get("sensible"), list) else []
    if mission in missions:
        return True
    temporaire = fichier.with_suffix(".sensible.tmp")
    temporaire.write_text(json.dumps({**donnees, "sensible": [*missions, mission]}, ensure_ascii=False, indent=2),
                          encoding="utf-8")  # fmt: skip
    os.replace(temporaire, fichier)
    return True


def _plus(donnees: dict[str, Any], compteur: str, n: int) -> dict[str, Any]:
    """Les compteurs d'usure de `donnees`, avec `n` de plus sur `compteur` (les autres clés de `usure` sont gardées)."""
    brut = donnees.get("usure")
    notes: dict[str, Any] = brut if isinstance(brut, dict) else {}
    return {**notes, compteur: usure.compteurs(donnees)[compteur] + n}


def retirer(nom: str, raison: str, horloge: Callable[[], datetime] | None = None) -> bool:
    """Retire l'identité `nom` (état `retiree`) : à appeler entre deux visites, quand personne ne la tient. Rend False
    si elle ne peut pas être retirée (bannie, déjà retirée, ou tenue par un autre processus) : rien n'est changé."""
    try:
        ouverte = ouvrir(nom, horloge=horloge, maintenant=True)
    except IdentiteRefusee:
        return False
    try:
        return ouverte.retirer(raison)
    finally:
        ouverte.liberer()


def declarer_proxy(
    nom: str,
    serveur: str,
    utilisateur: str | None = None,
    mot_de_passe: str | None = None,
    *,
    adresse_simulee: str | None = None,
) -> Path:
    """Écrit le proxy de l'identité (`proxy.json`, droits 0600, dossier 0700) ; rien n'est écrit s'il est invalide. Le
    fichier est remplacé d'un coup : un ancien fichier plus ouvert ne laisse pas ses droits au nouveau. Un lien
    symbolique n'est jamais suivi : un `proxy.tmp` déjà là (reste d'un plantage, ou lien posé dans le dossier) est
    retiré avant l'écriture, et `proxy.json`, même si c'était un lien, est remplacé par un fichier ordinaire."""
    verifier_nom(nom)
    amont = analyser(serveur, utilisateur, mot_de_passe, adresse_simulee)
    dossier = racine_identites() / nom
    dossier.mkdir(parents=True, exist_ok=True, mode=0o700)
    dossier.chmod(0o700)
    champs = {
        "serveur": serveur,
        "utilisateur": utilisateur,
        "mot_de_passe": mot_de_passe,
        "adresse_simulee": amont.adresse_simulee,  # sous sa forme normale, schéma `local` seulement
    }
    fichier = dossier / FICHIER_PROXY
    temporaire = fichier.with_suffix(".tmp")
    try:
        os.unlink(temporaire)  # retire un lien lui-même, jamais sa cible
    except FileNotFoundError:
        pass
    # Création exclusive et sans suivre de lien : un `proxy.tmp` réapparu depuis (course) fait échouer, jamais écrire
    # ailleurs.
    descripteur = os.open(temporaire, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descripteur, "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), 0o600)  # avant d'écrire : l'umask ne compte pas
        json.dump({cle: valeur for cle, valeur in champs.items() if valeur is not None}, f)
    os.replace(temporaire, fichier)
    return fichier


def lire_proxy(nom: str) -> ProxyIdentite | None:
    """Le proxy déclaré de l'identité, ou None sans fichier (rien n'est créé). Lève `ProxyInvalide` si le fichier est
    lisible par le groupe ou les autres, d'un autre propriétaire, ou invalide : un proxy déclaré mais inutilisable ne
    doit jamais devenir un accès direct. Aucun message ne cite le contenu du fichier."""
    libelle = f"proxy de l'identité {nom!r}"
    donnees = _donnees_proxy(racine_identites() / verifier_nom(nom) / FICHIER_PROXY, libelle)
    return None if donnees is None else _analyser_proxy(donnees, libelle)


def _donnees_proxy(chemin: Path, libelle: str) -> dict[str, Any] | None:
    """Le contenu d'un fichier proxy (None s'il n'existe pas) : fichier ordinaire de l'utilisateur, droits 0600, sans
    lien symbolique, objet JSON. Rien du contenu n'est cité dans les messages."""
    try:
        # Un seul descripteur pour contrôler les droits et lire (rien ne change entre les deux), sans lien symbolique.
        descripteur = os.open(chemin, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError:
        raise ProxyInvalide(f"{libelle} : fichier illisible (lien symbolique ?)") from None
    with os.fdopen(descripteur, encoding="utf-8") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ProxyInvalide(f"{libelle} : fichier ordinaire de l'utilisateur attendu")
        if info.st_mode & 0o077:
            raise ProxyInvalide(f"{libelle} : droits trop larges (0600 attendu)")
        try:
            donnees = json.load(f)
        except ValueError:
            raise ProxyInvalide(f"{libelle} : JSON invalide") from None
    if not isinstance(donnees, dict):
        raise ProxyInvalide(f"{libelle} : un objet JSON est attendu")
    return donnees


def _analyser_proxy(donnees: dict[str, Any], libelle: str) -> ProxyIdentite:
    try:
        # Le JSON d'un fichier proxy est contrôlé par `analyser` (un serveur absent ou d'un autre type est refusé là).
        serveur: Any = donnees.get("serveur")
        utilisateur: Any = donnees.get("utilisateur")
        mot_de_passe: Any = donnees.get("mot_de_passe")
        adresse: Any = donnees.get("adresse_simulee")
        return analyser(serveur, utilisateur, mot_de_passe, adresse)
    except ProxyInvalide as erreur:
        raise ProxyInvalide(f"{libelle} : {erreur}") from None


def lire_reserve_proxy(fichier: str) -> tuple[dict[str, Any], ProxyIdentite]:
    """Un proxy de la réserve des identités neuves (`<identités>/proxys/<fichier>`, même format et mêmes contrôles que
    `proxy.json`) : son contenu et son analyse. `ProxyInvalide` s'il manque ou s'il est inutilisable."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", fichier):
        raise ProxyInvalide(f"proxy de réserve {fichier!r} : nom de fichier simple attendu")
    libelle = f"proxy de réserve {fichier!r}"
    donnees = _donnees_proxy(racine_identites() / DOSSIER_RESERVE_PROXYS / fichier, libelle)
    if donnees is None:
        raise ProxyInvalide(f"{libelle} : fichier absent de {racine_identites() / DOSSIER_RESERVE_PROXYS}")
    return donnees, _analyser_proxy(donnees, libelle)


def attribuer_proxy(nom: str, donnees: dict[str, Any]) -> Path:
    """Donne à l'identité `nom` le proxy d'un fichier de la réserve (`lire_reserve_proxy`) : son `proxy.json` à elle,
    en 0600. Rien d'une autre identité n'est copié."""
    # `analyser` (dans `declarer_proxy`) contrôle ces champs : rien de ce JSON n'est pris pour un texte avant lui.
    serveur: Any = donnees.get("serveur")
    utilisateur: Any = donnees.get("utilisateur")
    mot_de_passe: Any = donnees.get("mot_de_passe")
    adresse: Any = donnees.get("adresse_simulee")
    return declarer_proxy(nom, serveur, utilisateur, mot_de_passe, adresse_simulee=adresse)


def cle_proxy(proxy: ProxyIdentite) -> tuple[str, int, str | None]:
    """Ce qui fait la sortie d'une identité : le serveur et l'utilisateur (deux identités n'en partagent jamais)."""
    return (proxy.hote.lower(), proxy.port, proxy.utilisateur)
