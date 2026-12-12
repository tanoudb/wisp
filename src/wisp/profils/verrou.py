"""Verrou d'empreinte : un profil navigateur complet et cohérent, maintenu stable dans le temps.

Un « verrou » réunit toutes les couches qu'un WAF peut corréler — l'UA et les Client Hints, la cible TLS
(JA3/JA4), le WebGL, le Canvas, l'audio, les fonts, la timezone, la locale, le viewport et le matériel
(cœurs, mémoire) — en un seul objet :

- `verrouiller` assemble un `ProfilNavigateur` et sa cible TLS (déduite de la version Chrome si absente) ;
- `verifier` contrôle la cohérence interne : il réutilise `coherence.valider` et ajoute la cohérence
  TLS ↔ version Chrome et UA ↔ Client Hints ;
- `empreinte` calcule un digeste stable de l'ensemble (le même profil rechargé a la même empreinte) ;
- `detection_derive` compare le profil verrouillé à un profil observé et nomme les écarts.

La cible TLS est le nom d'impersonation curl_cffi du chemin HTTP (`chrome131`, …) : elle doit annoncer la
**même** version Chrome que l'UA du navigateur, sinon un WAF qui corrèle JA3/JA4 et UA voit une incohérence.
C'est le cœur du pilier « ne pas se faire détecter » : on verrouille une empreinte, on ne la laisse pas
dériver couche par couche.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from .coherence import Anomalie, valider
from .generateur import ProfilNavigateur

# La cible « chrome » non versionnée suit la dernière version connue de curl_cffi : elle peut dériver d'un
# build à l'autre sans qu'on le voie. Un verrou épingle donc toujours une version.
CIBLE_NON_EPINGLEE = "chrome"
_RE_CIBLE_VERSIONNEE = re.compile(r"^chrome(\d+)$")

# Les couches qui font l'empreinte (l'ordre est figé : il détermine le digeste).
_COUCHES = (
    "os",
    "os_version",
    "chrome_major",
    "chrome_full",
    "gpu_vendor",
    "gpu_renderer",
    "screen_width",
    "screen_height",
    "device_pixel_ratio",
    "locale",
    "accept_language",
    "timezone",
    "fonts",
    "webgl_extensions",
    "hardware_concurrency",
    "device_memory",
    "canvas_seed",
    "audio_seed",
    "user_agent",
    "platform",
    "platform_name",
    "sec_ch_ua",
    "sec_ch_ua_platform",
)


@dataclass(frozen=True)
class Verrou:
    """Un profil navigateur verrouillé : le profil lui-même et la cible TLS (JA3/JA4) du chemin HTTP."""

    profil: ProfilNavigateur
    tls_cible: str

    def en_dict(self) -> dict:
        """Représentation sérialisable : le profil tel quel, plus la cible TLS."""
        donnees = self.profil.en_dict()
        donnees["tls_cible"] = self.tls_cible
        return donnees

    @classmethod
    def de_dict(cls, donnees: dict) -> Verrou:
        """Reconstruit un verrou depuis sa représentation (la cible TLS est retirée avant de relire le profil)."""
        tls_cible = donnees.get("tls_cible", "")
        profil_donnees = {k: v for k, v in donnees.items() if k != "tls_cible"}
        return cls(profil=ProfilNavigateur.de_dict(profil_donnees), tls_cible=tls_cible)


def cible_tls(profil: ProfilNavigateur) -> str:
    """La cible TLS qui correspond à la version Chrome du profil : `chrome<major>`."""
    return f"chrome{profil.chrome_major}"


def chrome_major_de_cible(cible: str) -> str | None:
    """La version Chrome lue dans une cible TLS (`chrome131` → `131`) ; `None` si non versionnée ou inconnue."""
    if cible == CIBLE_NON_EPINGLEE:
        return None
    trouve = _RE_CIBLE_VERSIONNEE.match(cible)
    return trouve.group(1) if trouve else None


def verrouiller(profil: ProfilNavigateur, tls_cible: str | None = None) -> Verrou:
    """Assemble le verrou. Sans cible fournie, la cible est déduite de la version Chrome du profil."""
    return Verrou(profil=profil, tls_cible=tls_cible or cible_tls(profil))


def verifier(verrou: Verrou) -> list[Anomalie]:
    """Cohérence interne du verrou : celle du profil (`coherence.valider`), plus la cohérence TLS ↔ Chrome et
    UA ↔ Client Hints. Un verrou sain ne rend aucune anomalie de sévérité « erreur »."""
    anomalies = valider(verrou.profil)

    # TLS ↔ version Chrome : la cible d'impersonation du chemin HTTP doit annoncer la même version que l'UA.
    majeur = chrome_major_de_cible(verrou.tls_cible)
    if majeur is None:
        if verrou.tls_cible == CIBLE_NON_EPINGLEE:
            anomalies.append(
                Anomalie(
                    "tls_cible_non_epinglee",
                    "la cible TLS est 'chrome' non versionnée : elle peut dériver sans être vue",
                    "avertissement",
                )
            )
        else:
            anomalies.append(
                Anomalie("tls_cible_inconnue", f"cible TLS {verrou.tls_cible!r} non reconnue", "avertissement")
            )
    elif majeur != verrou.profil.chrome_major:
        anomalies.append(
            Anomalie(
                "tls_chrome_incoherent",
                (
                    f"cible TLS {verrou.tls_cible!r} (Chrome {majeur}) incohérente avec "
                    f"l'UA Chrome {verrou.profil.chrome_major}"
                ),
                "erreur",
            )
        )

    # UA ↔ Client Hints : la marque Google Chrome de `sec-ch-ua` doit porter la même version majeure que l'UA.
    marque = f'"Google Chrome";v="{verrou.profil.chrome_major}"'
    if marque not in verrou.profil.sec_ch_ua:
        anomalies.append(
            Anomalie(
                "client_hints_chrome_incoherent",
                f"sec-ch-ua n'annonce pas {marque} (Chrome {verrou.profil.chrome_major})",
                "erreur",
            )
        )

    return anomalies


def empreinte(verrou: Verrou) -> str:
    """Digeste stable de toutes les couches du verrou (profil + cible TLS).

    Le même verrou, rechargé depuis sa représentation, rend la même empreinte ; deux verrous qui diffèrent
    d'une seule couche rendent deux empreintes distinctes. Le `nom` n'entre pas dans l'empreinte : c'est un
    libellé d'identité, pas un signal observé par un site.
    """
    couches = {cle: verrou.profil.en_dict().get(cle) for cle in _COUCHES}
    couches["tls_cible"] = verrou.tls_cible
    canonique = json.dumps(couches, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonique.encode("utf-8")).hexdigest()


# Les champs dont un changement entre le profil verrouillé et un profil observé trahit une dérive. Un champ
# absent d'une comparaison n'est pas une dérive : on ne compare que ce qu'on a réellement observé.
_CHAMPS_DE_DERIVE = (
    ("gpu_vendor", "derive_gpu"),
    ("gpu_renderer", "derive_gpu"),
    ("chrome_major", "derive_chrome"),
    ("canvas_seed", "derive_canvas"),
    ("audio_seed", "derive_audio"),
    ("timezone", "derive_timezone"),
    ("locale", "derive_locale"),
    ("screen_width", "derive_ecran"),
    ("screen_height", "derive_ecran"),
    ("device_pixel_ratio", "derive_ecran"),
)


def detection_derive(verrou: Verrou, observe: ProfilNavigateur) -> list[Anomalie]:
    """Les écarts entre le profil verrouillé et un profil observé (par ex. le Chromium réel après une mise à
    jour). Chaque écart est une anomalie « erreur » : une couche qui a bougé seule casse la cohérence du tout."""
    derives: list[Anomalie] = []
    attendu = verrou.profil
    for champ, code in _CHAMPS_DE_DERIVE:
        valeur_attendue = getattr(attendu, champ, None)
        valeur_observee = getattr(observe, champ, None)
        if valeur_observee is not None and valeur_observee != valeur_attendue:
            derives.append(
                Anomalie(
                    code,
                    f"{champ} a dérivé : verrouillé {valeur_attendue!r}, observé {valeur_observee!r}",
                    "erreur",
                )
            )
    return derives
