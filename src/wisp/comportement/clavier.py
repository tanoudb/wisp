"""Simulation de frappe clavier humaine.

Utilise le modèle de digraphes (délai inter-touche dépendant de la paire
de caractères) avec distribution ex-gaussienne et auto-corrélation.
Résiste à tout test statistique sur les inter-key intervals.

Références :
- Card, Moran & Newell (1983). The Psychology of Human-Computer Interaction.
- Salthouse (1984). The skill of typing.
"""

from __future__ import annotations

import random
import time

from . import humain

# Touches adjacentes sur un clavier QWERTY pour les erreurs de frappe
VOISINES_QWERTY: dict[str, str] = {
    "a": "sqzw",
    "b": "vghn",
    "c": "xdfv",
    "d": "sfcxer",
    "e": "rdwsf",
    "f": "dgcvrt",
    "g": "fhbvty",
    "h": "gjbnyu",
    "i": "ujko",
    "j": "hknmui",
    "k": "jlmio",
    "l": "kop",
    "m": "njk",
    "n": "bhjm",
    "o": "iklp",
    "p": "ol",
    "q": "wa",
    "r": "etdf",
    "s": "awedxz",
    "t": "rfgy",
    "u": "yhji",
    "v": "cfgb",
    "w": "qase",
    "x": "zsdc",
    "y": "tghu",
    "z": "asx",
}

# Touches adjacentes sur un clavier AZERTY (profils fr_FR, fr_BE, etc.)
VOISINES_AZERTY: dict[str, str] = {
    "a": "qzws",
    "b": "vghn",
    "c": "xdfv",
    "d": "sfcxer",
    "e": "rdzsf",
    "f": "dgcvrt",
    "g": "fhbvty",
    "h": "gjbnyu",
    "i": "ujko",
    "j": "hknui",
    "k": "jlio",
    "l": "kmp",
    "m": "lp",
    "n": "bhjg",
    "o": "iklp",
    "p": "olm",
    "q": "wa",
    "r": "etdf",
    "s": "aqedxw",
    "t": "rfgy",
    "u": "yhji",
    "v": "cfgb",
    "w": "xqs",
    "x": "wsdc",
    "y": "tghu",
    "z": "aes",
}

# Alias rétrocompatible
VOISINES = VOISINES_QWERTY


def _choisir_layout(locale: str | None) -> dict[str, str]:
    """Retourne la map de voisins selon la locale du profil."""
    if locale and locale.lower().startswith(("fr_", "fr-")):
        return VOISINES_AZERTY
    return VOISINES_QWERTY


class SimulateurClavier:
    """Simule une frappe humaine réaliste sur une page Playwright/Patchright."""

    def __init__(
        self,
        page,
        wpm_moyen: float = 62.0,
        proba_erreur: float = 0.02,
        fatigue_par_caractere: float = 0.0003,
        locale: str | None = None,
    ):
        self._page = page
        self._wpm = wpm_moyen
        self._proba_erreur = proba_erreur
        self._fatigue_coeff = fatigue_par_caractere
        self._caracteres_tapes = 0
        self._rng = random.Random()
        self._rythme = humain.RythmeHumain(derive_sigma=0.02)
        self._voisines = _choisir_layout(locale)

    def _delai_caractere(self, c: str, precedent: str | None) -> float:
        """Délai avant de taper ce caractère (ms), modèle digraphe + ex-gaussienne."""
        fatigue = self._fatigue_coeff * self._caracteres_tapes
        delai = humain.delai_inter_touche(c, precedent, self._wpm, fatigue)
        return self._rythme.moduler(delai)

    def _erreur_voisine(self, c: str) -> str | None:
        """Retourne un caractère voisin pour simuler une erreur de frappe."""
        voisins = self._voisines.get(c.lower())
        if not voisins:
            return None
        return self._rng.choice(voisins)

    @staticmethod
    def _duree_pression_ms(c: str) -> float:
        """Durée keydown → keyup (ms). Un humain tient une touche 50-150ms.

        Espace et entrée sont tenus plus longtemps (doigt plus gros, geste ample).
        Les lettres ont une durée plus courte et plus constante.
        """
        if c == " ":
            return humain.ex_gaussienne(95, 20, 25)
        if c in ("\n", "\r"):
            return humain.ex_gaussienne(110, 25, 30)
        if c.isupper():
            return humain.ex_gaussienne(85, 18, 20)
        return humain.ex_gaussienne(72, 15, 18)

    def _presser_touche(self, c: str) -> None:
        """Simule keydown → maintien réaliste → keyup pour un caractère."""
        hold_ms = self._duree_pression_ms(c)
        self._page.keyboard.down(c)
        time.sleep(hold_ms / 1000.0)
        self._page.keyboard.up(c)

    def taper(self, texte: str) -> None:
        """Tape le texte caractère par caractère avec un rythme humain."""
        precedent: str | None = None

        for i, c in enumerate(texte):
            if self._rng.random() < self._proba_erreur and c.isalpha() and i < len(texte) - 1:
                erreur = self._erreur_voisine(c)
                if erreur:
                    delai_ms = self._delai_caractere(erreur, precedent)
                    time.sleep(delai_ms / 1000.0)
                    self._presser_touche(erreur)
                    self._caracteres_tapes += 1
                    time.sleep(humain.ex_gaussienne(120, 40, 60) / 1000.0)
                    self._page.keyboard.press("Backspace")
                    time.sleep(humain.ex_gaussienne(50, 15, 20) / 1000.0)

            delai_ms = self._delai_caractere(c, precedent)
            time.sleep(delai_ms / 1000.0)
            self._presser_touche(c)
            self._caracteres_tapes += 1
            precedent = c

    def taper_dans(self, selector: str, texte: str) -> None:
        """Focus sur un champ, le vide, puis tape le texte."""
        self._page.click(selector)
        time.sleep(humain.pause_avant_action_ms() / 1000.0)
        self._page.keyboard.press("ControlOrMeta+a")
        time.sleep(humain.ex_gaussienne(40, 10, 15) / 1000.0)
        self._page.keyboard.press("Backspace")
        time.sleep(humain.ex_gaussienne(70, 20, 30) / 1000.0)
        self.taper(texte)
