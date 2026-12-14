"""Les repassages de la porte en cours de passe (option `repassages_max`) : jugement du retour, refus d'un
repassage, comptage par rafale et bloc `porte_repassages` du résumé, et la lecture de la page.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

from ..etat import Etat, Page
from ..hotes import correspond
from ..identite import IdentiteRefusee
from ..perimetre import DestinationRefusee
from ..recettes import (
    extraire,
)
from ._base import RAFALE_PORTE_MAX, RAFALE_PORTE_S, RefusParcours, Reponse
from .options import _hote, _secondes, _valider
from .socle import Socle


class _Repassages(Socle):
    def _juger_le_retour(self, vu: str) -> tuple[bool, float | None, tuple[str, str] | None]:
        """Le jugement d'un défi revenu à `vu` en cours de passe, SANS rien demander ni attendre (commun à une page,
        `_porte_en_cours`, et à une ressource, `_defi_de_porte_sur_ressource`). Rend (en rafale ; durée depuis le
        dernier passage si le défi revient trop tôt, sinon None ; refus de repassage (borne, raison), sinon None).

        Identité persistante et durée de porte déclarée : c'est la durée depuis le dernier passage (souvent la veille)
        qui juge, pas l'écart depuis le début de la passe. Un cookie de 24 h peut expirer quelques minutes après le
        début d'une visite : il se repasse sans alerte. Revenu bien avant : alerte tout de suite, sans attente."""
        rafale = self._rafale
        if rafale is not None and _secondes(rafale[0], vu) < RAFALE_PORTE_S and rafale[1] < RAFALE_PORTE_MAX:
            return True, None, None
        ecoule = self._ecoule_depuis_la_porte()
        if ecoule is not None and self._trop_tot(ecoule):
            return False, ecoule, None
        return False, None, self._refus_repassage(_secondes(self._dernier_passage, vu), ecart=ecoule is None)

    def _refus_repassage(self, ecart_s: float, *, ecart: bool = True) -> tuple[str, str] | None:
        """(borne, raison) si la porte ne doit pas être repassée : maximum atteint, ou défi revenu trop tôt (`ecart` :
        l'écart minimal s'applique ; faux quand la durée déclarée de la porte a déjà jugé)."""
        porte = self.recette.porte_entree
        assert porte is not None
        faits = self._nombre_repassages()
        if faits >= porte.repassages_max:
            return "repassages_max", f"déjà {faits} repassage(s), le maximum de la recette ({porte.repassages_max})"
        if ecart and ecart_s < porte.ecart_min_s:
            return "ecart_min_s", (
                f"défi revenu {ecart_s:g} s après le passage précédent, moins que les {porte.ecart_min_s:g} s exigées"
            )
        return None

    def _tracer_repassage(self, trace: dict[str, Any]) -> None:
        self._repassages.append(trace)
        self._evenement(self._etat, self._passe, "porte_repassage", trace)

    def _nombre_repassages(self) -> int:
        """Repassages franchis ; un défi d'une rafale ne compte pas (il fait partie du passage en cours)."""
        return sum(1 for p in self._repassages if p["franchie"] and not p["rafale"])

    def _relire_les_passages(self, etat: Etat, passe: int) -> None:
        """Compte et horloge de la porte d'après les événements de la passe (une reprise les retrouve) : les défis déjà
        tracés en cours de passe, et l'heure du dernier passage franchi (entrée comprise), ou du début de la passe s'il
        n'y en a pas eu. Une reprise ouvre une session neuve : aucune rafale ne se prolonge au-delà."""
        self._dernier_passage = etat.passe(passe)["debut"]
        for evenement in etat.evenements(passe):
            if evenement["genre"] == "porte_repassage":
                self._repassages.append(evenement["detail"])
            if evenement["genre"] in ("porte_entree", "porte_repassage") and evenement["detail"].get("franchie"):
                self._dernier_passage = evenement["quand"]

    def _bilan_repassages(self) -> dict[str, Any] | None:
        """Le bloc `porte_repassages` de `resume.json` (None : la recette ne permet pas de repasser la porte)."""
        porte = self.recette.porte_entree
        if not self._repasser or porte is None:
            return None
        return {
            "repassages_max": porte.repassages_max,
            "ecart_min_s": porte.ecart_min_s,
            "nombre": self._nombre_repassages(),
            "passages": list(self._repassages),
        }

    def _lire_la_page(self, page: Page, reponse: Reponse, total_ms: Callable[[], float]) -> str:
        etat = self._etat
        try:
            resultat = extraire(
                self.recette,
                reponse.html,
                reponse.adresse_finale,
                page.type,
                self.options.tranche,
                self._signatures,
                hors_motif_permis=page.donnee,
            )
        except (DestinationRefusee, IdentiteRefusee, RefusParcours):
            raise  # un refus voulu n'est pas un défaut de lecture : la passe s'arrête visiblement
        except Exception as erreur:  # noqa: BLE001 — le HTML est hostile par hypothèse : une page qui casse la lecture est un échec de cette page, pas de la passe
            etat.terminer_page(
                page, etat="echec", statut=reponse.statut, decision="echec", quand=self._horodatage(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
            self._evenement(etat, self._passe, "echec", {"adresse": page.adresse, "erreur": f"extraction : {erreur}"})
            return "echec"
        if resultat.alertes:
            self._evenement(etat, self._passe, "extraction", {"adresse": page.adresse, "alertes": resultat.alertes})
        if not resultat.conforme:
            etat.terminer_page(
                page, etat="faite", statut=reponse.statut, decision="anormale", quand=self._horodatage(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
            return "anormale"
        if resultat.alertes:  # alertes de lecture d'une page conforme (une page anormale a déjà son compteur)
            etat.noter_alertes(self._passe, page.type, reponse.adresse_finale, resultat.alertes)
        liens: list[tuple[str, str]] = []
        donnees: list[str] = []  # les adresses que la liste donne pour ses fiches (`hors_motif`)
        trouves: list[tuple[str, str]] = []  # tous les liens du site, `--sans` compris : gardés pour un 304
        hors_site, exclus = resultat.hors_site, 0  # l'extraction écarte déjà les liens hors de `hotes` et les compte
        par_hote: Counter[str] = Counter(resultat.hors_site_hotes)
        for lien in resultat.liens:
            if not correspond(_hote(lien.adresse), self._hotes):  # défense en profondeur : un lien passé autrement
                hors_site += 1
                par_hote[_hote(lien.adresse)] += 1
                continue
            trouves.append((lien.adresse, lien.type))
            if lien.type in self._sans:
                exclus += 1
            else:
                liens.append((lien.adresse, lien.type))
                if lien.hors_motif:
                    donnees.append(lien.adresse)
        etag, modifiee = _valider(reponse.entetes, "etag"), _valider(reponse.entetes, "last-modified")
        with etat.transaction():
            etat.terminer_page(
                page,
                etat="faite",
                statut=reponse.statut,
                decision="ok",
                quand=self._horodatage(),
                duree_chargement_ms=reponse.duree_ms,
                duree_totale_ms=total_ms(),
                enregistrements=resultat.enregistrements,
                liens=liens,
                ignores=self._ignores,
                plafonds=self._plafonds,
                hors_site=hors_site,
                exclus=exclus,
                etag=etag,
                last_modified=modifiee,
                octets=len(reponse.html.encode("utf-8")),
                profondeur_max=self.recette.bornes.profondeur,
            )
            etat.noter_hors_site_hotes(self._passe, par_hote)
            etat.marquer_donnees(self._passe, donnees, self._ignores)
            if etag or modifiee:  # sans validateur, la page ne sera jamais demandée conditionnellement
                etat.garder_liens(page.canon, trouves)
        self._deviner_la_suite(page, liens, resultat.suites_max)
        return "ok"
