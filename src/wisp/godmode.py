"""Mode godmode (`--godmode`) : lève les garde-fous CONFIGURABLES de la récolte, jamais les lignes dures.

Levé (famille 1) : robots.txt (ni `Disallow`, ni `Crawl-delay`, même si la recette dit `robots: {respecter: true}`),
périmètre (aucune ligne `autorisation` exigée, verrou d'hôtes ouvert), débit, rythme et volume (délais, plafond par
heure, `bornes` de la recette ; `--pages-max` seulement si l'utilisateur le passe), abandons « mous » de la sentinelle
(pages sans leur sélecteur requis, trop d'échecs : on va au bout).

NON touché (famille 2, lignes dures) :
- aucun solveur de CAPTCHA, aucune forge de jeton : godmode ne change ni `--defis`, ni `resoudre_defis` ;
  un vrai défi, un CAPTCHA, un refus (401, 403, 407, 429, 503), un bannissement ou une sortie du site arrêtent
  la passe comme avant ;
- le ralentissement sur 429, 503 et `Retry-After` reste actif ;
- godmode ne crée aucune autorisation : il enlève les limites techniques, pas le droit (affaire du propriétaire) ;
- le solveur optionnel (`wisp.solveurs`) reste hors de sa portée : il ne s'active que par l'option explicite
  `--solver` et une clé de l'utilisateur, jamais par godmode.

Éteint par défaut. Allumé, il le dit sur l'écran (`AVERTISSEMENT`) et dans `resume.json` (`godmode: true`) ; la passe le
garde dans son état, une reprise reste en godmode. Ce module ne fait aucune requête.
"""

from __future__ import annotations

import dataclasses

from .perimetre import ILLIMITE
from .recettes import Recette
from .reglages import Reglages

AVERTISSEMENT = (
    "AVERTISSEMENT : godmode actif : robots.txt, périmètre, autorisation exigée, rythme, plafonds de débit et de "
    "volume et abandons mous sont LEVÉS. Les lignes dures restent : aucun solveur de CAPTCHA, aucune forge de jeton, "
    "arrêt sur un vrai défi, un refus ou un bannissement. godmode ne donne aucun droit : "
    "la cible doit être la vôtre ou autorisée par son propriétaire."
)


def neutraliser_recette(recette: Recette) -> Recette:
    """La recette sans ses garde-fous configurables (copie ; le fichier n'est jamais touché ; idempotent) : robots.txt
    non respecté, rythme `libre` (aucun délai, aucun plafond par heure, aucun `Crawl-delay`), aucune borne de volume.
    Les défis, les hôtes et le moteur de la recette ne changent pas."""
    return recette.model_copy(
        update={
            "robots": recette.robots.model_copy(update={"respecter": False}),
            "rythme": "libre",
            "bornes": recette.bornes.model_copy(update={"pages_max": None, "par_type": {}}),
        }
    )


def reglages_ouverts(reglages: Reglages) -> Reglages:
    """Les réglages avec le périmètre illimité (`*`), même si `WISP_HOTES_AUTORISES` le restreignait."""
    return dataclasses.replace(reglages, hotes_autorises=(ILLIMITE,))
