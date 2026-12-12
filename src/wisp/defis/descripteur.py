"""Le défi vu par le moteur, décrit d'une façon qu'un solveur optionnel peut consommer.

Un `DeFi` ne contient ni jeton ni secret : c'est la description structurée d'un défi détecté dans le
navigateur (type, fournisseur, sitekey, action, adresse du widget, iframes). Le solveur optionnel
(`wisp.solveurs`) le reçoit et rend une `Resolution` ; sans solveur, le moteur s'arrête proprement.

Ce module ne dépend d'aucun solveur : ce sont les solveurs qui l'importent. Il ne fait aucune requête.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class TypeDeFi(StrEnum):
    """Le type de défi, aligné sur ce qu'un solveur sait traiter. `INCONNU` : détecté mais non typé."""

    DATADOME_SLIDER = "datadome_slider"
    TURNSTILE = "turnstile"
    RECAPTCHA_V2 = "recaptcha_v2"
    RECAPTCHA_V3 = "recaptcha_v3"
    AKAMAI = "akamai"
    CLOUDFLARE_MANAGED = "cloudflare_managed"
    INCONNU = "inconnu"


@dataclass(frozen=True)
class DeFi:
    """La description d'un défi servi par un site.

    Champs (tous optionnels sauf `type` et `fournisseur`) :
    - `url` : l'adresse où le défi est servi (celle de la page courante, en général) ;
    - `sitekey` : la clé publique du widget (Turnstile, reCAPTCHA) ;
    - `action` : l'action attendue (reCAPTCHA v3, pageAction DataDome) ;
    - `captcha_url` : l'adresse du widget ou du script du défi (DataDome) ;
    - `iframes` : les adresses des iframes de défi présentes dans la page.
    """

    type: TypeDeFi
    fournisseur: str
    url: str = ""
    sitekey: str = ""
    action: str = ""
    captcha_url: str = ""
    iframes: tuple[str, ...] = ()

    def en_dict(self) -> dict:
        """Représentation sérialisable, sans secret (à écrire dans un journal ou `resume.json`)."""
        return {
            "type": self.type.value,
            "fournisseur": self.fournisseur,
            "url": self.url,
            "sitekey": self.sitekey,
            "action": self.action,
            "captcha_url": self.captcha_url,
            "iframes": list(self.iframes),
        }
