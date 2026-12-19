"""Veille et alerte de disponibilité : relance périodique, fenêtre de pic, heures calmes, budget de volume par hôte,
filtres et notifications.

Ce module orchestre des passes successives sur une ou plusieurs recettes, compare les nouveautés produites par
l'état (`nouveautés.jsonl`) contre des filtres déclaratifs, et déclenche les alertes (terminal, notification macOS,
webhook, ouverture du lien dans le navigateur). Les heures calmes (`HeuresCalmes`, `--heures-calmes`) sont la plage
où aucune passe n'est lancée : la veille attend la fin de la plage. Le budget de volume par hôte (`BudgetVolume`,
`attente_du_budget`, `--budget` / `--plafond`) : avant chaque cycle, un hôte à son seuil n'est pas relu, la veille
attend que sa fenêtre le laisse lire (`attente_pour`) puis reprend. Aucun contournement de file d'attente, aucun
solveur, aucun achat.
"""

from __future__ import annotations

import json
import math
import os
import random
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import time as Heure
from pathlib import Path
from typing import Any, Literal, TextIO

import httpx

from .sources import BudgetVolume

INTERVALLE_DEFAUT_S = 60.0
INTERVALLE_MIN_S = 5.0
BACKOFF_ERREUR_S = 120.0
# Budget de volume par hôte de la veille : même fenêtre et même marge que la commande multi-source
# (`multisource.PlanSources` : 3600 s, 0,8) ; un test les garde d'accord.
FENETRE_BUDGET_S = 3600.0
MARGE_BUDGET = 0.8
# Capturé à l'import : un test qui remplace `veille.time.sleep` (pour avancer une horloge) ne doit pas être pris pour le
# vrai sommeil, que `SIGTERM` doit pouvoir réveiller.
_DORMIR = time.sleep

Operateur = Literal["=", "!=", "~=", "<=", ">=", "<", ">"]
_OPERATEURS: tuple[Operateur, ...] = ("<=", ">=", "!=", "~=", "=", "<", ">")
_OPERATEURS_NUMERIQUES = frozenset({"<", "<=", ">", ">="})

_CHAMPS_PRIORITAIRES = (
    "titre",
    "nom",
    "produit",
    "prix",
    "statut",
    "disponibilite",
    "stock",
    "taille",
    "pointure",
    "ville",
    "lien",
    "url",
)


@dataclass(frozen=True)
class Filtre:
    """Critère simple appliqué à un enregistrement produit par une passe."""

    champ: str
    operateur: Operateur
    valeur: str


def _nombre_fini(valeur: Any) -> float | None:
    if isinstance(valeur, bool) or valeur is None:
        return None
    if isinstance(valeur, (int, float)):
        nombre = float(valeur)
        return nombre if math.isfinite(nombre) else None
    if isinstance(valeur, str):
        texte = valeur.strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
        if not texte:
            return None
        try:
            nombre = float(texte)
        except ValueError:
            return None
        return nombre if math.isfinite(nombre) else None
    return None


def analyser_filtre(texte: str) -> Filtre:
    """Analyse une expression `champ<op>valeur` (`=`, `!=`, `~=`, `<=`, `>=`, `<`, `>`)."""
    brut = texte.strip()
    if not brut:
        raise ValueError("filtre vide")

    meilleur_pos: int | None = None
    meilleur_op: Operateur | None = None
    for op in _OPERATEURS:
        pos = brut.find(op)
        if pos == -1:
            continue
        if meilleur_pos is None or pos < meilleur_pos or (pos == meilleur_pos and len(op) > len(meilleur_op or "")):
            meilleur_pos = pos
            meilleur_op = op

    if meilleur_pos is None or meilleur_op is None:
        raise ValueError(f"opérateur manquant dans le filtre {texte!r} (attendu : =, !=, ~=, <=, >=, < ou >)")

    champ = brut[:meilleur_pos].strip()
    valeur = brut[meilleur_pos + len(meilleur_op) :].strip()
    if not champ:
        raise ValueError(f"nom de champ manquant dans le filtre {texte!r}")
    if not valeur:
        raise ValueError(f"valeur manquante dans le filtre {texte!r}")

    if meilleur_op in _OPERATEURS_NUMERIQUES and _nombre_fini(valeur) is None:
        raise ValueError(f"valeur numérique attendue pour {meilleur_op} dans {texte!r}, reçu {valeur!r}")

    return Filtre(champ=champ, operateur=meilleur_op, valeur=valeur)


def _correspond_un(enregistrement: Mapping[str, Any], filtre: Filtre) -> bool:
    present = filtre.champ in enregistrement and enregistrement[filtre.champ] is not None
    brut = enregistrement.get(filtre.champ)

    if filtre.operateur in _OPERATEURS_NUMERIQUES:
        if not present:
            return False
        gauche = _nombre_fini(brut)
        droite = _nombre_fini(filtre.valeur)
        if gauche is None or droite is None:
            return False
        if filtre.operateur == "<":
            return gauche < droite
        if filtre.operateur == "<=":
            return gauche <= droite
        if filtre.operateur == ">":
            return gauche > droite
        return gauche >= droite

    if filtre.operateur == "!=":
        if not present:
            return True
        return str(brut).strip().casefold() != filtre.valeur.casefold()

    if not present:
        return False
    texte_gauche = str(brut).strip().casefold()
    texte_droite = filtre.valeur.casefold()
    if filtre.operateur == "=":
        return texte_gauche == texte_droite
    return texte_droite in texte_gauche


def correspond(enregistrement: Mapping[str, Any], filtres: Sequence[Filtre]) -> bool:
    """Vrai si tous les `filtres` sont satisfaits (ET logique)."""
    return all(_correspond_un(enregistrement, f) for f in filtres)


@dataclass(frozen=True)
class FenetrePic:
    """Fenêtre de surveillance resserrée autour d'une date/heure d'ouverture."""

    debut: datetime
    duree_s: float = 900.0
    intervalle_s: float = 15.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.duree_s) or self.duree_s <= 0:
            raise ValueError("la durée du pic doit être positive")
        if not math.isfinite(self.intervalle_s) or self.intervalle_s <= 0:
            raise ValueError("l'intervalle du pic doit être positif")


@dataclass(frozen=True)
class HeuresCalmes:
    """Plage horaire calme, à l'heure murale de l'instant lu (`datetime.now().astimezone()` en vrai) :
    `debut` inclus, `fin` exclue ; une `fin` plus petite que `debut` traverse minuit (`22:00-07:00`)."""

    debut: Heure
    fin: Heure

    def __post_init__(self) -> None:
        if self.debut == self.fin:
            raise ValueError("début et fin égaux : plage vide ou sans fin")


def _heure_murale(texte: str, origine: str) -> Heure:
    morceaux = texte.strip().split(":")
    if len(morceaux) != 2 or not all(morceau.isdigit() for morceau in morceaux):
        raise ValueError(f"heure attendue en HH:MM dans {origine!r}, reçu {texte!r}")
    heures, minutes = int(morceaux[0]), int(morceaux[1])
    if not (0 <= heures <= 23 and 0 <= minutes <= 59):
        raise ValueError(f"heure hors de 00:00 à 23:59 dans {origine!r} : {texte!r}")
    return Heure(heures, minutes)


def analyser_heures_calmes(texte: str) -> HeuresCalmes:
    """Analyse `HH:MM-HH:MM` : début et fin d'une plage calme, à l'heure murale de l'instant de la veille.
    `fin` plus petite que `debut` traverse minuit ; début égal à la fin est refusé (plage vide ou sans fin)."""
    morceaux = texte.strip().split("-")
    if len(morceaux) != 2:
        raise ValueError(f"heures calmes attendues en HH:MM-HH:MM, reçu {texte!r}")
    return HeuresCalmes(
        debut=_heure_murale(morceaux[0], texte),
        fin=_heure_murale(morceaux[1], texte),
    )


def est_en_heures_calmes(instant: datetime, plage: HeuresCalmes) -> bool:
    """Vrai si l'instant tombe dans la plage : l'heure murale de son propre fuseau (celle de
    `datetime.now().astimezone()` en vrai), début inclus, fin exclue."""
    heure = instant.time().replace(tzinfo=None)
    if plage.debut < plage.fin:
        return plage.debut <= heure < plage.fin
    return heure >= plage.debut or heure < plage.fin


def fin_des_heures_calmes(instant: datetime, plage: HeuresCalmes) -> datetime:
    """Le prochain instant où la plage se termine (l'heure `fin`, même fuseau que l'instant) : le jour même
    si `fin` vient après l'instant, sinon le lendemain. Aucune autre valeur n'est devinée."""
    fin = instant.replace(hour=plage.fin.hour, minute=plage.fin.minute, second=0, microsecond=0)
    if fin <= instant:
        fin += timedelta(days=1)
    return fin


def analyser_date_iso(texte: str) -> datetime:
    """Parse une date ISO 8601 ; si elle n'a pas de fuseau, l'interprète dans le fuseau local."""
    brut = texte.strip()
    if not brut:
        raise ValueError("date vide")
    dt = datetime.fromisoformat(brut)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt


def _aligner_fuseau(instant: datetime, reference: datetime) -> datetime:
    if instant.tzinfo is None and reference.tzinfo is not None:
        return instant.replace(tzinfo=reference.tzinfo)
    if instant.tzinfo is not None and reference.tzinfo is None:
        return instant.replace(tzinfo=None)
    return instant


def prochain_delai_s(
    maintenant: datetime,
    intervalle_s: float,
    pic: FenetrePic | None = None,
    jitter: float = 0.15,
    alea: Callable[[float, float], float] = random.uniform,
) -> float:
    """Calcule l'attente avant le prochain cycle en tenant compte d'une éventuelle fenêtre de pic."""
    base = max(0.0, float(intervalle_s))
    if pic is not None:
        debut = _aligner_fuseau(pic.debut, maintenant)
        fin = debut + timedelta(seconds=pic.duree_s)
        if debut <= maintenant <= fin:
            base = pic.intervalle_s
        elif maintenant < debut:
            ecart = (debut - maintenant).total_seconds()
            if ecart <= base:
                return max(0.0, ecart)

    if jitter > 0 and base > 0:
        facteur = 1.0 + alea(-jitter, jitter)
        return max(0.0, base * facteur)
    return base


@dataclass(frozen=True)
class Alerte:
    """Nouveauté ou modification détectée méritant une notification."""

    recette: str
    passe: int
    enregistrement: dict[str, Any]
    horodatage: str


def lire_nouveautes(dossier_passe: Path | None) -> list[dict[str, Any]]:
    """Lit `nouveautes.jsonl` dans le dossier d'une passe ; liste vide si absent ou vide."""
    if dossier_passe is None:
        return []
    chemin = dossier_passe / "nouveautes.jsonl"
    if not chemin.is_file():
        return []
    lignes: list[dict[str, Any]] = []
    for brute in chemin.read_text(encoding="utf-8").splitlines():
        texte = brute.strip()
        if not texte:
            continue
        try:
            objet = json.loads(texte)
        except json.JSONDecodeError:
            continue
        if isinstance(objet, dict):
            lignes.append(objet)
    return lignes


def formater_alerte(alerte: Alerte) -> str:
    """Formate une alerte en une ligne lisible pour terminal, notification et webhook."""
    enr = alerte.enregistrement
    changement = str(enr.get("_changement") or "nouveau")
    morceaux: list[str] = []
    vus: set[str] = set()

    for cle in _CHAMPS_PRIORITAIRES:
        val = enr.get(cle)
        if val is not None and str(val).strip():
            morceaux.append(f"{cle}={val}")
            vus.add(cle)

    for cle, val in enr.items():
        if cle.startswith("_") or cle in vus:
            continue
        if val is not None and str(val).strip():
            morceaux.append(f"{cle}={val}")
        if len(morceaux) >= 6:
            break

    resume = " · ".join(morceaux) if morceaux else "(enregistrement vide)"
    return f"[{alerte.horodatage}] {alerte.recette} (passe {alerte.passe}) [{changement}] {resume}"


def notifier_terminal(alerte: Alerte, sortie: TextIO | None = None) -> None:
    """Affiche l'alerte sur la sortie donnée (par défaut `sys.stdout`)."""
    cible = sys.stdout if sortie is None else sortie
    print(f"ALERTE : {formater_alerte(alerte)}", file=cible, flush=True)


def _echapper_applescript(texte: str) -> str:
    return texte.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")


def notifier_macos(alerte: Alerte, *, titre: str = "Wisp — Veille") -> bool:
    """Envoie une notification locale macOS via `osascript` (sans effet hors macOS, ne lève jamais)."""
    if sys.platform != "darwin":
        return False
    corps = _echapper_applescript(formater_alerte(alerte))
    titre_propre = _echapper_applescript(titre)
    script = f'display notification "{corps}" with title "{titre_propre}" sound name "Glass"'
    try:
        res = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        return res.returncode == 0
    except Exception:  # noqa: BLE001 — une alerte ne doit jamais planter la veille
        return False


def _est_discord(url: str) -> bool:
    bas = url.lower()
    return "discord.com/api/webhooks/" in bas or "discordapp.com/api/webhooks/" in bas


def verifier_url_webhook(url: str) -> str:
    """Vérifie qu'une URL de webhook est bien http:// ou https://."""
    propre = url.strip()
    if not (propre.startswith("http://") or propre.startswith("https://")):
        raise ValueError(f"URL de webhook invalide (http:// ou https:// attendu) : {url!r}")
    return propre


def notifier_webhook(
    alerte: Alerte,
    url: str,
    *,
    client_post: Callable[..., Any] | None = None,
) -> bool:
    """Envoie l'alerte en JSON vers un webhook HTTP(S) (format Discord détecté automatiquement)."""
    try:
        cible = verifier_url_webhook(url)
    except ValueError:
        return False

    texte = formater_alerte(alerte)
    if _est_discord(cible):
        payload: dict[str, Any] = {"content": texte}
    else:
        payload = {
            "recette": alerte.recette,
            "passe": alerte.passe,
            "horodatage": alerte.horodatage,
            "texte": texte,
            "enregistrement": alerte.enregistrement,
        }

    poster = client_post or httpx.post
    try:
        reponse = poster(cible, json=payload, timeout=10.0)
        statut = int(getattr(reponse, "status_code", 0))
        return 200 <= statut < 300
    except Exception:  # noqa: BLE001 — un échec réseau du webhook ne doit pas casser la veille
        return False


def ouvrir_lien(enregistrement: Mapping[str, Any]) -> bool:
    """Ouvre le champ `lien` ou `url` de l'enregistrement dans le navigateur ; ne lève jamais."""
    cible = enregistrement.get("lien") or enregistrement.get("url")
    if not isinstance(cible, str):
        return False
    propre = cible.strip()
    if not (propre.startswith("http://") or propre.startswith("https://")):
        return False
    try:
        if sys.platform == "darwin":
            subprocess.Popen(
                ["open", propre],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        return bool(webbrowser.open(propre))
    except Exception:  # noqa: BLE001
        return False


@dataclass(frozen=True)
class ResultatPasse:
    """Résumé minimal d'une passe exécutée pendant la veille."""

    recette: str
    code: int
    statut: str
    passe: int
    dossier_passe: Path | None
    arret: dict[str, Any] | None = None


@dataclass(frozen=True)
class ConfigurationVeille:
    """Paramètres d'exécution de la boucle de veille."""

    intervalle_s: float = INTERVALLE_DEFAUT_S
    pic: FenetrePic | None = None
    filtres: tuple[Filtre, ...] = ()
    cycles_max: int | None = None
    alerter_au_depart: bool = False
    arreter_au_trouve: bool = False
    arreter_sur_alerte_site: bool = True
    backoff_erreur_s: float = BACKOFF_ERREUR_S
    jitter: float = 0.15
    journal: Path | None = None
    heures_calmes: HeuresCalmes | None = None
    # Budget de volume par hôte (`sources.BudgetVolume`, un seul par commande, partagé entre les cycles et les
    # recettes) : avant chaque cycle, un hôte plafonné à son seuil (`budget.decision` « basculer ») n'est pas
    # relu — la veille attend que sa fenêtre le laisse lire (`attente_du_budget`, `attente_pour`), écrit une
    # ligne `budget` au journal et reprend. None (défaut) : rien ne change.
    budget: BudgetVolume | None = None


@dataclass(frozen=True)
class BilanVeille:
    """Compte rendu final d'une session de veille."""

    cycles: int
    passes: int
    alertes: int
    arret: Literal["cycles", "trouve", "alerte_site", "interrompue"]
    calmes: int = 0  # attentes en heures calmes (aucune passe n'y est lancée)
    attentes_budget: int = 0  # attentes au budget de volume par hôte (hôte à son seuil avant un cycle)


def attente_du_budget(budget: BudgetVolume) -> tuple[str, float] | None:
    """Le prochain cycle attend-il le budget de volume ? Pour chaque hôte plafonné du budget
    (`budget.plafonds`), `sources.BudgetVolume.attente_pour` donne les secondes avant qu'une page de plus soit
    permise : rend (hôte, délai) de l'hôte qui fait attendre le plus longtemps (le plus serré) ; à égalité,
    l'ordre des plafonds l'emporte. None si aucun hôte plafonné n'est à son seuil (aucune attente)."""
    pire: tuple[str, float] | None = None
    for hote in budget.plafonds:
        delai = budget.attente_pour(hote)
        if delai > 0 and (pire is None or delai > pire[1]):
            pire = (hote, delai)
    return pire


def _horloge_murale() -> float:
    """L'horloge murale du budget de volume de la veille (`time.time`), lue à la construction du budget par la
    commande (`wisp recolte veiller --budget`) : une horloge factice d'essai peut la remplacer."""
    return time.time()


def _horodatage_defaut() -> datetime:
    return datetime.now().astimezone()


def _ecrire_journal(chemin: Path | None, entree: Mapping[str, Any]) -> None:
    if chemin is None:
        return
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.open("a", encoding="utf-8") as flux:
        flux.write(json.dumps(dict(entree), ensure_ascii=False) + "\n")
        flux.flush()
        os.fsync(flux.fileno())


def _poser_les_signaux(arret: threading.Event) -> dict[int, Any]:
    """`SIGTERM` demande un arrêt propre (c'est le signal d'un service systemd). Rend les gestes d'avant, à remettre.

    Seulement dans le fil principal : `signal.signal` y est réservé. Le signal ne lève rien et n'interrompt pas une
    passe en cours ; il pose un drapeau, la boucle s'arrête entre deux passes ou pendant l'attente."""
    if threading.current_thread() is not threading.main_thread():
        return {}
    sig = getattr(signal, "SIGTERM", None)
    if sig is None:  # plateforme sans SIGTERM
        return {}
    try:
        ancien = signal.getsignal(sig)
        signal.signal(sig, lambda *_: arret.set())
    except (ValueError, OSError):  # hors du fil principal, ou geste refusé : la veille reste utilisable
        return {}
    return {sig: ancien}


def _remettre_les_signaux(anciens: Mapping[int, Any]) -> None:
    for sig, ancien in anciens.items():
        try:
            signal.signal(sig, ancien)
        except (ValueError, OSError):
            pass


def veiller(
    recettes: Sequence[Path],
    executer_passe: Callable[[Path], ResultatPasse],
    config: ConfigurationVeille,
    *,
    sur_alerte: Callable[[Alerte], None] | None = None,
    horloge: Callable[[], datetime] | None = None,
    dormir: Callable[[float], None] | None = None,
    alea: Callable[[float, float], float] | None = None,
) -> BilanVeille:
    """Exécute la boucle de veille sur `recettes` jusqu'à une condition d'arrêt.

    `config.heures_calmes` : aucune passe n'est lancée pendant la plage (heure murale de l'instant lu) ; la
    veille attend la fin de la plage (`fin_des_heures_calmes`, réveillée par SIGTERM), écrit une ligne au
    journal (`"calme": true`, `attente_s`, `reprise`) et la compte dans `BilanVeille.calmes`. Sans plage,
    rien ne change.

    `config.budget` : avant chaque cycle, un hôte plafonné à son seuil (`attente_du_budget`) n'est pas relu :
    la veille attend que sa fenêtre le laisse lire (`sources.BudgetVolume.attente_pour`, réveillée par SIGTERM
    comme les heures calmes), écrit une ligne au journal (`"budget": true`, `hote`, `attente_s`, `reprise`), la
    compte dans `BilanVeille.attentes_budget` puis reprend. Les cycles ne sont pas comptés pendant l'attente.
    Sans budget, rien ne change."""
    if not recettes:
        raise ValueError("au moins une recette est requise pour veiller")
    if config.cycles_max is not None and config.cycles_max < 1:
        raise ValueError("cycles_max doit être >= 1")

    lire_heure = _horodatage_defaut if horloge is None else horloge
    attendre = time.sleep if dormir is None else dormir
    tirer = random.uniform if alea is None else alea

    cycles = 0
    passes = 0
    total_alertes = 0
    attentes_calmes = 0
    attentes_budget = 0
    arret = threading.Event()
    anciens_signaux = _poser_les_signaux(arret)

    def attendre_un_peu(delai: float) -> None:
        if delai <= 0:
            return
        if attendre is _DORMIR:  # réveillé tout de suite par SIGTERM, sans attendre la fin du délai
            arret.wait(delai)
        else:
            attendre(delai)

    try:
        while config.cycles_max is None or cycles < config.cycles_max:
            if arret.is_set():
                return BilanVeille(
                    cycles=cycles, passes=passes, alertes=total_alertes, arret="interrompue",
                    calmes=attentes_calmes, attentes_budget=attentes_budget,
                )  # fmt: skip
            if config.heures_calmes is not None:  # heures calmes : aucune passe n'y est lancée
                maintenant = lire_heure()
                if est_en_heures_calmes(maintenant, config.heures_calmes):
                    reprise = fin_des_heures_calmes(maintenant, config.heures_calmes)
                    delai_calme = max(0.0, (reprise - maintenant).total_seconds())
                    _ecrire_journal(
                        config.journal,
                        {
                            "cycle": cycles,
                            "horodatage": maintenant.isoformat(timespec="seconds"),
                            "calme": True,
                            "attente_s": delai_calme,
                            "reprise": reprise.isoformat(timespec="seconds"),
                        },
                    )
                    attentes_calmes += 1
                    attendre_un_peu(delai_calme)  # la veille attend la fin de la plage, puis reprend
                    continue
            if config.budget is not None:  # budget de volume par hôte : un hôte à son seuil n'est pas relu
                attente = attente_du_budget(config.budget)
                if attente is not None:
                    hote, delai_budget = attente
                    maintenant = lire_heure()
                    reprise = maintenant + timedelta(seconds=delai_budget)
                    _ecrire_journal(
                        config.journal,
                        {
                            "cycle": cycles,
                            "horodatage": maintenant.isoformat(timespec="seconds"),
                            "budget": True,
                            "hote": hote,
                            "attente_s": delai_budget,
                            "reprise": reprise.isoformat(timespec="seconds"),
                        },
                    )
                    attentes_budget += 1
                    attendre_un_peu(delai_budget)  # la veille attend la fenêtre du budget, puis reprend
                    continue
            cycles += 1
            alertes_du_cycle = 0
            erreur_dans_cycle = False

            for chemin in recettes:
                if arret.is_set():  # SIGTERM reçu pendant la passe d'avant : on ne commence pas la suivante
                    return BilanVeille(
                        cycles=cycles, passes=passes, alertes=total_alertes, calmes=attentes_calmes,
                        attentes_budget=attentes_budget, arret="interrompue",
                    )  # fmt: skip
                res = executer_passe(chemin)
                passes += 1
                maintenant = lire_heure()
                horo_str = maintenant.isoformat(timespec="seconds")

                nouveautes = lire_nouveautes(res.dossier_passe)
                correspondantes = [n for n in nouveautes if correspond(n, config.filtres)]
                doit_alerter = cycles > 1 or config.alerter_au_depart
                nb_alertes_passe = 0

                if doit_alerter and correspondantes:
                    for enr in correspondantes:
                        alerte = Alerte(
                            recette=res.recette,
                            passe=res.passe,
                            enregistrement=enr,
                            horodatage=horo_str,
                        )
                        if sur_alerte is not None:
                            sur_alerte(alerte)
                        total_alertes += 1
                        alertes_du_cycle += 1
                        nb_alertes_passe += 1

                _ecrire_journal(
                    config.journal,
                    {
                        "cycle": cycles,
                        "horodatage": horo_str,
                        "recette": res.recette,
                        "code": res.code,
                        "statut": res.statut,
                        "passe": res.passe,
                        "nouveautes": len(nouveautes),
                        "alertes": nb_alertes_passe,
                    },
                )

                if res.code != 0:
                    if config.arreter_sur_alerte_site:
                        return BilanVeille(
                            cycles=cycles,
                            passes=passes,
                            alertes=total_alertes,
                            calmes=attentes_calmes,
                            attentes_budget=attentes_budget,
                            arret="alerte_site",
                        )
                    erreur_dans_cycle = True

            if config.arreter_au_trouve and alertes_du_cycle > 0:
                return BilanVeille(
                    cycles=cycles, passes=passes, alertes=total_alertes, arret="trouve",
                    calmes=attentes_calmes, attentes_budget=attentes_budget,
                )  # fmt: skip

            if arret.is_set():  # SIGTERM pendant le cycle : la passe est finie, on s'arrête proprement
                return BilanVeille(
                    cycles=cycles, passes=passes, alertes=total_alertes, arret="interrompue",
                    calmes=attentes_calmes, attentes_budget=attentes_budget,
                )  # fmt: skip
            if config.cycles_max is not None and cycles >= config.cycles_max:
                break

            delai = prochain_delai_s(
                lire_heure(),
                config.intervalle_s,
                pic=config.pic,
                jitter=config.jitter,
                alea=tirer,
            )
            if erreur_dans_cycle:
                delai = max(delai, config.backoff_erreur_s)
            attendre_un_peu(delai)
    except KeyboardInterrupt:
        return BilanVeille(
            cycles=cycles, passes=passes, alertes=total_alertes, arret="interrompue",
            calmes=attentes_calmes, attentes_budget=attentes_budget,
        )  # fmt: skip
    finally:
        _remettre_les_signaux(anciens_signaux)

    return BilanVeille(
        cycles=cycles, passes=passes, alertes=total_alertes, arret="cycles",
        calmes=attentes_calmes, attentes_budget=attentes_budget,
    )  # fmt: skip
