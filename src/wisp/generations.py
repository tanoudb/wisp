"""Les générations de Wisp, chacune choisie par **un seul** réglage : `wisp recolte lancer --generation <nom>`.

Rien de nouveau ici : chaque nom est un raccourci pour une combinaison d'options qui existe déjà (moteur, mémoire,
règles de mémoire, modèle appris, exploration). La table `GENERATIONS` est la seule source ; `docs/decision.md` la
recopie et un test vérifie que les deux disent la même chose. Un banc extérieur lance donc chaque génération sans
rien deviner, et peut aussi écrire les options à la main (la colonne « options » du guide).
"""

from __future__ import annotations

from dataclasses import dataclass

from .ia.exploration import EPSILON_HASARD


@dataclass(frozen=True)
class Generation:
    moteur: str
    memoire: bool  # la mémoire des sites est lue et écrite
    cerveau: bool  # les règles de mémoire (cran de départ et ralentissement tirés des faits)
    modele: bool  # le modèle appris actif (bandit) ; refusé s'il n'y en a pas
    exploration: float | None
    sens: str

    def options(self) -> str:
        """Les options équivalentes, telles qu'on les écrirait à la main."""
        morceaux = [f"--moteur {self.moteur}"]
        morceaux.append("--cerveau" if self.cerveau else ("--sans-cerveau" if self.memoire else "--sans-memoire"))
        if not self.modele:
            morceaux.append("--sans-modele")
        if self.exploration is not None:
            morceaux.append(f"--exploration {self.exploration:g}")
        return " ".join(morceaux)


GENERATIONS: dict[str, Generation] = {
    "http": Generation("http", False, False, False, None, "Wisp HTTP : aucune montée, aucune mémoire"),
    "navigateur": Generation("navigateur", False, False, False, None, "Wisp navigateur : Chrome seul"),
    "auto-regles": Generation("auto", False, False, False, None, "Auto, règles fixes : monte d'un cran sur blocage"),
    "auto-memoire": Generation("auto", True, True, False, None, "Auto, règles de mémoire : sans modèle appris"),
    "auto-bandit": Generation("auto", True, True, True, None, "Auto, bandit : règles de mémoire et modèle actif"),
    "hasard": Generation("auto", True, False, False, EPSILON_HASARD, "Auto, tirage uniforme sur les crans permis"),
}
# L'oracle est théorique (il connaît la vérité du simulateur) : il n'est pas un réglage de Wisp.

OPTIONS_EN_CONFLIT = ("moteur", "sans_memoire", "sans_modele", "cerveau", "exploration")


def conflits(args) -> list[str]:
    """Les options que `--generation` remplace : si l'une est donnée aussi, rien n'est ignoré en silence."""
    pris = []
    for nom in OPTIONS_EN_CONFLIT:
        if getattr(args, nom, None) not in (None, False):
            pris.append("--" + nom.replace("_", "-"))
    return pris
