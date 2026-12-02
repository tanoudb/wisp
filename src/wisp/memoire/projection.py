"""Projection en liste blanche : ce que voit le moteur devient des nombres, des énumérations et des empreintes.

Rien de ce qui vient d'une réponse n'entre dans la mémoire sous forme de texte : le motif d'un verdict devient un code
fermé (`MOTIFS`), une adresse devient un modèle de chemin sans requête ni fragment (chiffres et longs segments
remplacés), puis une empreinte salée (`hacher`) ; le sel est propre à l'installation (`outputs/memoire/sel`, 0600).
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import threading
from pathlib import Path
from urllib.parse import urlsplit

from ..blocage import Verdict
from ..hotes import normaliser
from . import racine
from .schema import FOURNISSEURS, MOTIFS

__all__ = ["MOTIFS", "fournisseur_code", "hacher", "modele_de_chemin", "motif_code"]

LONGUEUR_SEGMENT_MAX = 24
_NUMERIQUE = re.compile(r"[0-9]+")
_SEL: dict[Path, bytes] = {}
_VERROU = threading.Lock()


def modele_de_chemin(adresse: str) -> str:
    """`https://Ex.fr/annonce/12345?prix=3#a` → `ex.fr/annonce/{n}` : hôte normalisé, chemin dont chaque segment
    numérique devient `{n}` et chaque segment de plus de 24 caractères `{x}` ; jamais de requête ni de fragment."""
    morceaux = urlsplit(adresse)
    hote = normaliser(morceaux.hostname or "")
    segments = []
    for segment in (morceaux.path or "/").split("/")[1:]:
        if _NUMERIQUE.fullmatch(segment):
            segments.append("{n}")
        elif len(segment) > LONGUEUR_SEGMENT_MAX:
            segments.append("{x}")
        else:
            segments.append(segment)
    return hote + "/" + "/".join(segments)


def _sel(dossier: Path | None = None) -> bytes:
    """Le sel de l'installation, créé au premier usage (mode 0600)."""
    chemin = (dossier or racine()) / "sel"
    with _VERROU:
        if chemin in _SEL:
            return _SEL[chemin]
        try:
            sel = chemin.read_bytes()
        except FileNotFoundError:
            chemin.parent.mkdir(parents=True, exist_ok=True)
            neuf = secrets.token_bytes(32)
            try:
                descripteur = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:  # un autre processus l'a créé entre-temps : on prend le sien
                sel = chemin.read_bytes()
            else:
                with os.fdopen(descripteur, "wb") as fichier:
                    fichier.write(neuf)
                sel = neuf
        if len(sel) < 16:  # un sel tronqué (écriture coupée d'un autre processus) : relu une fois
            sel = chemin.read_bytes()
        _SEL[chemin] = sel
        return sel


def hacher(texte: str, dossier: Path | None = None) -> str:
    """Empreinte salée d'un texte (SHA-256 tronqué à 16 hexadécimaux). Stable sur une installation, illisible
    ailleurs."""
    return hashlib.sha256(_sel(dossier) + texte.encode("utf-8")).hexdigest()[:16]


def fournisseur_code(fournisseur: str | None) -> str:
    """Le fournisseur d'un verdict dans le vocabulaire fixe (`aucun`, `autre` pour un nom inconnu)."""
    if not fournisseur:
        return "aucun"
    nom = fournisseur.strip().lower()
    return nom if nom in FOURNISSEURS else "autre"


def motif_code(verdict: Verdict | None, statut: int | None = None) -> str:
    """Le code fermé d'un verdict (jamais son texte). `statut` (écart au plan : paramètre facultatif ajouté) départage
    un refus franc en 4xx ou 5xx."""
    if verdict is None:
        return "reseau"
    etat = verdict.etat
    motif = (verdict.motif or "").lower()
    if etat == "ok":
        return "aucun"
    if etat == "limite":
        return "retry_after"
    if etat == "defi":
        captcha = fournisseur_code(verdict.fournisseur) in ("turnstile", "recaptcha", "hcaptcha")
        return "captcha" if captcha or "captcha" in motif or "widget" in motif else "defi_js"
    if etat == "vide":
        return "contenu_absent" if "attendu absent" in motif else "vide"
    if etat == "bloque":
        if "bannissement" in motif:
            return "bannissement"
        if statut is not None and 400 <= statut < 500:
            return "statut_4xx"
        if statut is not None and statut >= 500:
            return "statut_5xx"
        return "statut_4xx" if re.search(r"statut 4\d\d", motif) else "aucun"
    return "aucun"
