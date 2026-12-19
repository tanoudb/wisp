"""L'identité HTTP du Chrome installé sur la machine, pour que le cran HTTP du moteur `auto` et le vrai Chrome qui
prend le relais se présentent comme UN visiteur.

Pourquoi : un site peut lier le client HTTP refusé et le navigateur de la montée par ce que l'adresse porte (jeton de
session). Si le client HTTP annonce une autre machine que Chrome (autre système, autre version, autre langue), la
montée est classée incohérente. Ici on ne réécrit rien dans Chrome (identité native) : c'est le cran HTTP qui reprend
l'identité de Chrome, lue sans le lancer (`chrome --version`). Lecture impossible : aucune identité n'est inventée et le
cran HTTP garde la sienne.
"""

from __future__ import annotations

import json
import locale
import os
import platform
import shutil
import subprocess
import time
from pathlib import Path

from .moteur import version_chromium_depuis_sortie
from .reglages import outputs

DUREE_CACHE_S = 24 * 3600  # la version de Chrome et la langue de la machine changent rarement

_EXECUTABLES = {
    "Darwin": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
    "Windows": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ],
    "Linux": ["google-chrome", "google-chrome-stable"],
}
# (jeton de plateforme du User-Agent réduit de Chrome, valeur de Sec-CH-UA-Platform)
_PLATEFORMES = {
    "Darwin": ("Macintosh; Intel Mac OS X 10_15_7", "macOS"),
    "Windows": ("Windows NT 10.0; Win64; x64", "Windows"),
    "Linux": ("X11; Linux x86_64", "Linux"),
}


def _sortie_version_locale(systeme: str) -> str | None:
    """La sortie de `chrome --version` du Chrome installé, ou None (absent, illisible, trop lent)."""
    for candidat in _EXECUTABLES.get(systeme, []):
        exe = candidat if Path(candidat).is_absolute() else shutil.which(candidat)
        if not exe or not Path(exe).exists():
            continue
        try:
            return subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15).stdout
        except (OSError, subprocess.SubprocessError):
            return None
    return None


def _executable_local(systeme: str) -> str | None:
    for candidat in _EXECUTABLES.get(systeme, []):
        exe = candidat if Path(candidat).is_absolute() else shutil.which(candidat)
        if exe and Path(exe).exists():
            return exe
    return None


def _lecture_de_la_machine(systeme: str) -> tuple[str | None, str | None]:
    """(sortie de `chrome --version`, langue) : deux sous-processus (≈ 30 ms), gardés sur disque 24 h tant que le
    binaire de Chrome ne change pas (même chemin, même date). Un cache illisible ou absent : la machine est relue."""
    exe = _executable_local(systeme)
    cle = None
    if exe is not None:
        try:
            etat = Path(exe).stat()
            cle = f"{systeme}|{exe}|{etat.st_mtime_ns}|{etat.st_size}"
        except OSError:
            cle = None
    dossier = Path(os.environ.get("WISP_CACHE_MACHINE") or outputs() / "cache")
    fichier = dossier / "entetes-locaux.json"
    if cle is not None:
        try:
            gardee = json.loads(fichier.read_text(encoding="utf-8"))
            if gardee["cle"] == cle and 0 <= time.time() - float(gardee["le"]) < DUREE_CACHE_S:
                return gardee["version"], gardee["langue"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    version, langue = _sortie_version_locale(systeme), _langue_de_la_machine(systeme)
    if cle is not None and version is not None:
        try:
            dossier.mkdir(parents=True, exist_ok=True)
            fichier.write_text(
                json.dumps({"cle": cle, "le": time.time(), "version": version, "langue": langue}), encoding="utf-8"
            )
        except OSError:
            pass
    return version, langue


def langue_depuis_preferences_macos(sortie: str) -> str | None:
    """La première langue de `defaults read -g AppleLanguages` (« ( "fr-FR", "en-US" ) ») au format `fr_FR`, ou None."""
    for ligne in sortie.splitlines():
        etiquette = ligne.strip().strip(",").strip('"')
        if len(etiquette) == 5 and etiquette[2] == "-" and etiquette[:2].isalpha() and etiquette[3:].isalpha():
            return etiquette[:2] + "_" + etiquette[3:]
    return None


def _langue_de_la_machine(systeme: str) -> str | None:
    """La langue préférée : celle des réglages de macOS (Chrome l'annonce), sinon celle de l'environnement."""
    if systeme == "Darwin":
        try:
            sortie = subprocess.run(
                ["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True, timeout=5
            ).stdout
        except (OSError, subprocess.SubprocessError):
            sortie = ""
        langue = langue_depuis_preferences_macos(sortie)
        if langue is not None:
            return langue
    return locale.getlocale()[0]


def _accept_language(langue: str | None) -> str | None:
    """`fr_FR` → `fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7` (la forme que Chrome envoie) ; langue inconnue : None."""
    if not langue or "_" not in langue:
        return None
    base, region = langue.split(".")[0].split("_")[:2]
    if (base, region) == ("en", "US"):
        return "en-US,en;q=0.9"
    return f"{base}-{region},{base};q=0.9,en-US;q=0.8,en;q=0.7"


def _version_os(systeme: str) -> str:
    """Version de l'OS pour `Sec-CH-UA-Platform-Version`, telle que Chrome la rapporte."""
    if systeme == "Darwin":
        try:
            v = platform.mac_ver()[0]
            parts = v.split(".")
            return ".".join(parts[:3]) if len(parts) >= 3 else v + ".0" * (3 - len(parts))
        except Exception:
            return "15.0.0"
    if systeme == "Windows":
        try:
            v = platform.version()
            return v.split(".")[-1] if "." in v else "0"
        except Exception:
            return "0"
    try:
        return platform.release()
    except Exception:
        return "6.1.0"


def entetes_du_chrome_local(
    systeme: str | None = None, sortie_version: str | None = None, langue: str | None = None
) -> dict[str, str] | None:
    """Les en-têtes d'identité (User-Agent, client hints, langue) que le Chrome local enverrait ; None si sa version
    n'est pas lisible. Sans argument : lit la machine. Les arguments servent aux tests."""
    systeme = systeme or platform.system()
    if systeme not in _PLATEFORMES:
        return None
    if sortie_version is None and langue is None:
        sortie_version, langue = _lecture_de_la_machine(systeme)
    elif sortie_version is None:
        sortie_version = _sortie_version_locale(systeme)
    version = version_chromium_depuis_sortie(sortie_version or "")
    if version is None:
        return None
    majeure = version[0]
    jeton, plateforme = _PLATEFORMES[systeme]
    version_complete = version[1]
    arch = "arm" if systeme == "Darwin" else "x86"
    entetes = {
        "User-Agent": (
            f"Mozilla/5.0 ({jeton}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{majeure}.0.0.0 Safari/537.36"
        ),
        "Sec-CH-UA": f'"Chromium";v="{majeure}", "Google Chrome";v="{majeure}", "Not-A.Brand";v="24"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": f'"{plateforme}"',
        "Sec-CH-UA-Full-Version-List": (
            f'"Chromium";v="{version_complete}", "Google Chrome";v="{version_complete}", "Not-A.Brand";v="24.0.0.0"'
        ),
        "Sec-CH-UA-Platform-Version": f'"{_version_os(systeme)}"',
        "Sec-CH-UA-Arch": f'"{arch}"',
        "Sec-CH-UA-Bitness": '"64"',
        "Sec-CH-UA-Model": '""',
    }
    accept = _accept_language(langue if langue is not None else _langue_de_la_machine(systeme))
    if accept is not None:
        entetes["Accept-Language"] = accept
    return entetes
