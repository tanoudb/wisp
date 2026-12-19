"""Veille et alerte de disponibilité : relance périodique, fenêtre de pic, filtres et notifications.

Ce module orchestre des passes successives sur une ou plusieurs recettes, compare les nouveautés produites par
l'état (`nouveautes.jsonl`) contre des filtres déclaratifs, et déclenche les alertes (terminal, notification macOS,
webhook, ouverture du lien dans le navigateur). Aucun contournement de file d'attente, aucun solveur, aucun achat.
"""

from __future__ import annotations

import hashlib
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
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, TextIO

import httpx

INTERVALLE_DEFAUT_S = 60.0
INTERVALLE_MIN_S = 5.0
BACKOFF_ERREUR_S = 120.0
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


def diff_structures(
    precedent: Sequence[Mapping[str, Any]],
    actuel: Sequence[Mapping[str, Any]],
    cle_id: str = "id",
) -> list[dict[str, Any]]:
    """Compare deux instantanés structurés et retourne les changements.

    Chaque enregistrement retourné porte ``_changement`` (``nouveau``, ``modifie``, ``supprime``)
    et, pour les modifications, ``_champs_modifies`` (dictionnaire {champ: {avant, apres}}).
    ``cle_id`` identifie un enregistrement d'une passe à l'autre (par défaut ``id``).
    """
    index_prec: dict[Any, dict[str, Any]] = {}
    for enr in precedent:
        cid = enr.get(cle_id)
        if cid is not None:
            index_prec[cid] = dict(enr)

    changements: list[dict[str, Any]] = []
    ids_vus: set[Any] = set()

    for enr in actuel:
        cid = enr.get(cle_id)
        if cid is not None:
            ids_vus.add(cid)

        ancien = index_prec.get(cid) if cid is not None else None
        if ancien is None:
            changements.append({**enr, "_changement": "nouveau"})
        else:
            diffs: dict[str, dict[str, Any]] = {}
            toutes_cles = set(ancien) | set(enr)
            for k in toutes_cles:
                if k.startswith("_"):
                    continue
                v_avant = ancien.get(k)
                v_apres = enr.get(k)
                if v_avant != v_apres:
                    diffs[k] = {"avant": v_avant, "apres": v_apres}
            if diffs:
                changements.append({**enr, "_changement": "modifie", "_champs_modifies": diffs})

    for cid, enr in index_prec.items():
        if cid not in ids_vus:
            changements.append({**enr, "_changement": "supprime"})

    return changements


def precheck_conditionnel(url: str, etag: str | None, last_modified: str | None, *, timeout: float = 10.0) -> tuple[bool, str | None, str | None]:
    """HEAD conditionnel : retourne (a_change, nouvel_etag, nouveau_last_modified).

    Envoie If-None-Match / If-Modified-Since. Si le serveur répond 304, le contenu
    n'a pas changé et la passe complète peut être sautée.
    """
    entetes: dict[str, str] = {}
    if etag:
        entetes["If-None-Match"] = etag
    if last_modified:
        entetes["If-Modified-Since"] = last_modified
    if not entetes:
        return True, None, None
    try:
        r = httpx.head(url, headers=entetes, timeout=timeout, follow_redirects=True)
        if r.status_code == 304:
            return False, etag, last_modified
        nouveau_etag = r.headers.get("etag")
        nouveau_lm = r.headers.get("last-modified")
        return True, nouveau_etag, nouveau_lm
    except Exception:
        return True, etag, last_modified


def hacher_contenu(enregistrements: Sequence[Mapping[str, Any]]) -> str:
    """Hash stable du contenu structuré — permet de sauter le diff si rien n'a changé."""
    brut = json.dumps(
        [dict(sorted(e.items())) for e in enregistrements],
        ensure_ascii=False, sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(brut).hexdigest()[:16]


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
    cle_diff: str | None = None
    url_precheck: str | None = None  # URL à vérifier par HEAD conditionnel avant chaque passe


@dataclass(frozen=True)
class BilanVeille:
    """Compte rendu final d'une session de veille."""

    cycles: int
    passes: int
    alertes: int
    arret: Literal["cycles", "trouve", "alerte_site", "interrompue"]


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
    """Exécute la boucle de veille sur `recettes` jusqu'à une condition d'arrêt."""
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
    arret = threading.Event()
    anciens_signaux = _poser_les_signaux(arret)
    # État précédent par recette pour le diff structuré
    etats_precedents: dict[str, list[dict[str, Any]]] = {}
    hashes_precedents: dict[str, str] = {}
    # Cache des headers conditionnels pour le precheck HTTP
    cache_etag: str | None = None
    cache_last_modified: str | None = None

    try:
        while config.cycles_max is None or cycles < config.cycles_max:
            if arret.is_set():
                return BilanVeille(cycles=cycles, passes=passes, alertes=total_alertes, arret="interrompue")
            cycles += 1
            alertes_du_cycle = 0
            erreur_dans_cycle = False

            for chemin in recettes:
                if arret.is_set():  # SIGTERM reçu pendant la passe d'avant : on ne commence pas la suivante
                    return BilanVeille(cycles=cycles, passes=passes, alertes=total_alertes, arret="interrompue")
                # Pré-vérification conditionnelle : si le serveur dit 304, sauter la passe
                if config.url_precheck and cycles > 1:
                    a_change, cache_etag, cache_last_modified = precheck_conditionnel(
                        config.url_precheck, cache_etag, cache_last_modified,
                    )
                    if not a_change:
                        continue
                res = executer_passe(chemin)
                passes += 1
                # Capturer les headers conditionnels au premier cycle
                if config.url_precheck and cache_etag is None and cache_last_modified is None:
                    try:
                        r = httpx.head(config.url_precheck, timeout=10.0, follow_redirects=True)
                        cache_etag = r.headers.get("etag")
                        cache_last_modified = r.headers.get("last-modified")
                    except Exception:
                        pass
                maintenant = lire_heure()
                horo_str = maintenant.isoformat(timespec="seconds")

                nouveautes_brutes = lire_nouveautes(res.dossier_passe)
                cle_recette = str(chemin)

                # Court-circuit par hash : si le contenu est identique, pas de diff
                if nouveautes_brutes:
                    h = hacher_contenu(nouveautes_brutes)
                    if h == hashes_precedents.get(cle_recette):
                        nouveautes = []
                    elif config.cle_diff:
                        precedent = etats_precedents.get(cle_recette, [])
                        nouveautes = diff_structures(precedent, nouveautes_brutes, config.cle_diff)
                        etats_precedents[cle_recette] = nouveautes_brutes
                    else:
                        nouveautes = nouveautes_brutes
                    hashes_precedents[cle_recette] = h
                else:
                    nouveautes = nouveautes_brutes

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
                        return BilanVeille(cycles=cycles, passes=passes, alertes=total_alertes, arret="alerte_site")
                    erreur_dans_cycle = True

            if config.arreter_au_trouve and alertes_du_cycle > 0:
                return BilanVeille(cycles=cycles, passes=passes, alertes=total_alertes, arret="trouve")

            if arret.is_set():  # SIGTERM pendant le cycle : la passe est finie, on s'arrête proprement
                return BilanVeille(cycles=cycles, passes=passes, alertes=total_alertes, arret="interrompue")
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
            if delai > 0:
                if attendre is _DORMIR:  # réveillé tout de suite par SIGTERM, sans attendre la fin de l'intervalle
                    arret.wait(delai)
                else:
                    attendre(delai)
    except KeyboardInterrupt:
        return BilanVeille(cycles=cycles, passes=passes, alertes=total_alertes, arret="interrompue")
    finally:
        _remettre_les_signaux(anciens_signaux)

    return BilanVeille(cycles=cycles, passes=passes, alertes=total_alertes, arret="cycles")
