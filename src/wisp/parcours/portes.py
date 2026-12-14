"""La porte d'entrée de l'Arena : première page de la passe, porte revenue trop tôt, porte déjà franchie
pendant la lecture, attente sans action et porte en cours de passe.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..etat import Page
from ..sentinelle import STATUTS_ALERTE, Alerte, detecter_defi
from ._base import PAS_ATTENTE_PORTE_S, TOLERANCE_PORTE_S, Reponse
from .options import _page_ordinaire, _secondes
from .socle import Socle


class _Portes(Socle):
    def _porte_d_entree(self, page: Page, reponse: Reponse) -> tuple[Reponse, Alerte | None]:
        """Première page de la passe, `porte_entree` déclarée : un défi qui se valide seul est attendu SANS AUCUNE
        action (ni clic, ni rechargement, ni résolution), `attendre_s` secondes au plus. Il passe : la page lue est
        celle qui est apparue, la porte est comptée à part dans `resume.json`. Il ne passe pas : alerte, arrêt.
        Un défi qui arrive plus tard dans la passe : `_porte_en_cours` si la recette permet de repasser la porte
        (`repassages_max`), sinon `Sentinelle.examiner` l'arrête sans attendre."""
        porte = self.recette.porte_entree
        defi = detecter_defi(reponse.html, reponse.entetes)
        if porte is not None and defi is None and reponse.statut in STATUTS_ALERTE:
            franchie = self._porte_deja_franchie(reponse)
            if self._porte is not None and self._porte["franchie"]:
                self._noter_porte_identite()
            return franchie, None
        if porte is None or defi is None:
            return reponse, None
        revenue = self._porte_revenue_trop_tot(page, reponse, defi, porte)
        if revenue is not None:
            return reponse, revenue
        courante, attendu = self._attendre_sans_action()
        if courante is not None:
            courante.duree_ms = reponse.duree_ms
            self._porte = {"defi": defi, "franchie": True, "attente_s": attendu}
            self._noter_porte_identite()
            self._evenement(self._etat, self._passe, "porte_entree", self._porte)
            self._ecran(f"Porte d'entrée : défi ({defi}) validé seul après {attendu:g} s, sans action.")
            return courante, None
        self._porte = {"defi": defi, "franchie": False, "attente_s": attendu}
        self._evenement(self._etat, self._passe, "porte_entree", self._porte)
        detail = f"page de défi ({defi}) toujours là après {attendu:g} s d'attente sans action"
        return reponse, Alerte("defi", detail, page.adresse, reponse.statut)

    def _porte_revenue_trop_tot(self, page: Page, reponse: Reponse, defi: str, porte: Any) -> Alerte | None:
        """Identité persistante et `porte_entree.duree_s` déclarée : le défi revenu avant la fin de sa durée veut
        dire que le site ne reconnaît plus le visiteur (§ 5.5). Alerte tout de suite,
        SANS attendre ni agir sur le défi."""
        ecoule = self._ecoule_depuis_la_porte()
        if ecoule is None or not self._trop_tot(ecoule):
            return None
        self._porte = {"defi": defi, "franchie": False, "attente_s": 0.0, "revenue_apres_s": ecoule}
        self._evenement(self._etat, self._passe, "porte_entree", self._porte)
        return Alerte(
            "porte_revenue", self._detail_porte_revenue("porte d'entrée", defi, ecoule), page.adresse, reponse.statut
        )

    def _ecoule_depuis_la_porte(self) -> float | None:
        """Secondes depuis le dernier passage de la porte, lu dans l'identité persistante ; None sans identité, sans
        durée déclarée (`porte_entree.duree_s`) ou sans passage connu : la règle de durée ne s'applique pas."""
        identite = getattr(self.moteur, "identite", None)
        porte = self.recette.porte_entree
        if identite is None or porte is None or porte.duree_s is None:
            return None
        dernier = identite.porte_franchie_le()
        if dernier is None:
            return None
        return (datetime.fromisoformat(self._horodatage()) - dernier).total_seconds()

    def _trop_tot(self, ecoule: float) -> bool:
        """La porte revient-elle avant sa durée déclarée, marge de `TOLERANCE_PORTE_S` comprise ?"""
        porte = self.recette.porte_entree
        assert porte is not None and porte.duree_s is not None
        return ecoule < porte.duree_s - TOLERANCE_PORTE_S

    def _detail_porte_revenue(self, quoi: str, defi: str, ecoule: float) -> str:
        porte = self.recette.porte_entree
        assert porte is not None and porte.duree_s is not None
        return (
            f"{quoi} revenue (défi {defi}) {ecoule / 3600:.1f} h ({ecoule:g} s) après le dernier passage, avant les "
            f"{porte.duree_s / 3600:g} h déclarées ({porte.duree_s:g} s, marge {TOLERANCE_PORTE_S} s) : le site ne "
            "reconnaît plus l'identité"
        )

    def _porte_deja_franchie(self, reponse: Reponse) -> Reponse:
        """Statut d'alerte à la première page, aucun défi dans le DOM lu : le défi a pu se valider PENDANT la lecture
        (le statut est alors celui de la page de défi, périmé). On regarde la page sur place, sans requête ni attente.
        État actuel en 2xx et sans défi : la porte est franchie, la page lue est l'état actuel. Sinon la réponse
        reste telle quelle et la sentinelle arrête sur le statut. La nature du défi n'est plus connue : `defi` porte
        le statut périmé (« statut 403 »)."""
        courante = self.moteur.relire()  # None : un moteur sans JavaScript, rien n'a pu changer
        if courante is None or not _page_ordinaire(courante):
            return reponse
        courante.duree_ms = reponse.duree_ms
        self._porte = {"defi": f"statut {reponse.statut}", "franchie": True, "attente_s": 0.0}
        self._evenement(self._etat, self._passe, "porte_entree", self._porte)
        self._ecran(
            f"Porte d'entrée : déjà franchie pendant la lecture (premier statut {reponse.statut}), sans action."
        )
        return courante

    def _attendre_sans_action(self, premiere: Reponse | None = None) -> tuple[Reponse | None, float]:
        """Regarde la page sur place (`premiere`, sinon une relecture), puis après chaque seconde, `attendre_s` au plus,
        SANS AUCUNE action (ni clic, ni rechargement, ni résolution). Rend la page apparue sans défi (None : le défi
        est toujours là, ou le moteur ne sait pas relire) et le temps attendu."""
        porte = self.recette.porte_entree
        assert porte is not None
        attendu = 0.0
        courante = premiere if premiere is not None else self.moteur.relire()
        while courante is not None:  # None : un moteur sans JavaScript, rien ne changera tout seul
            if detecter_defi(courante.html, courante.entetes) is None:
                return courante, attendu
            if attendu >= porte.attendre_s:
                break
            pas = min(PAS_ATTENTE_PORTE_S, porte.attendre_s - attendu)
            self._dormir(pas)
            attendu += pas
            courante = self.moteur.relire()
        return None, attendu

    # ── Repasser la porte en cours de passe (option `repassages_max`) ───
    def _porte_en_cours(
        self, page: Page, reponse: Reponse, *, relecture: bool = False
    ) -> tuple[Reponse, Alerte | None]:
        """En cours de passe, la recette permettant de repasser la porte : un défi qui revient (le laissez-passer a
        expiré) est traité comme à l'entrée, SANS AUCUNE action : attente sur place (`attendre_s`), ou statut d'alerte
        périmé d'un défi franchi pendant la lecture (aucun défi dans la page, page actuelle en 2xx et sans défi).
        Borné : au plus `repassages_max` repassages, jamais moins de `ecart_min_s` après le passage précédent
        (entrée comprise) ; les défis d'une même rafale (`RAFALE_PORTE_S`, `RAFALE_PORTE_MAX`) font un seul passage.
        Hors des bornes, ou avec un moteur sans JavaScript, la réponse est rendue telle quelle : la sentinelle arrête
        avec la même alerte que sans l'option. Un défi qui ne se lève pas : alerte, arrêt. Chaque défi vu ici est tracé
        (événement `porte_repassage`, `resume.json`). `relecture` : la page est une relecture de la lecture humaine
        (`_relire`) ; la trace le dit (`relecture: true`), son `rang` est celui de la prochaine page lue."""
        defi = detecter_defi(reponse.html, reponse.entetes)
        if defi is None and reponse.statut not in STATUTS_ALERTE:
            return reponse, None  # une page ordinaire
        courante = self.moteur.relire()
        if courante is None:
            return reponse, None  # un moteur sans JavaScript : rien ne changera tout seul
        if defi is None and not _page_ordinaire(courante):
            return reponse, None  # un vrai refus, pas une porte : la sentinelle arrête sur le statut
        porte = self.recette.porte_entree
        assert porte is not None
        vu = self._horodatage()
        rafale = self._rafale
        en_rafale, trop_tot, refus = self._juger_le_retour(vu)
        trace: dict[str, Any] = {
            "adresse": page.adresse,
            "rang": self._etat.compteurs(self._passe)["lues"] + 1,  # le rang de lecture qu'aura la page
            "defi": defi or f"statut {reponse.statut}",
            "franchie": False,
            "attente_s": 0.0,
            "ecart_s": _secondes(self._dernier_passage, vu),  # depuis le passage précédent, ou le début de la passe
            "rafale": en_rafale,
        }
        if relecture:
            trace["relecture"] = True
        ou = f"en relecture ({page.adresse})" if relecture else f"en page {trace['rang']}"
        if trop_tot is not None:
            trace.update(refus="duree_s", revenue_apres_s=trop_tot)
            self._tracer_repassage(trace)
            detail = self._detail_porte_revenue("porte", trace["defi"], trop_tot)
            return reponse, Alerte("porte_revenue", detail, page.adresse, reponse.statut)
        if refus is not None:
            trace["refus"], raison = refus
            self._tracer_repassage(trace)
            self._ecran(f"Porte : défi ({trace['defi']}) {ou}, pas de nouveau passage : {raison}.")
            return reponse, None
        if defi is not None:
            apparue, attendu = self._attendre_sans_action(courante)
            trace["attente_s"] = attendu
            if apparue is None:
                self._tracer_repassage(trace)
                detail = f"page de défi ({defi}) toujours là après {attendu:g} s d'attente sans action"
                return reponse, Alerte("defi", detail, page.adresse, reponse.statut)
            if not _page_ordinaire(apparue):  # le défi a disparu sur un statut d'alerte : la sentinelle en juge
                self._tracer_repassage(trace)
                return reponse, None
            courante = apparue
        courante.duree_ms = reponse.duree_ms
        trace["franchie"] = True
        self._tracer_repassage(trace)
        self._dernier_passage = self._horodatage()
        self._noter_porte_identite()
        self._rafale = (rafale[0], rafale[1] + 1) if en_rafale and rafale else (self._dernier_passage, 1)
        quel = (
            "même passage que le précédent"
            if en_rafale
            else f"repassage {self._nombre_repassages()} sur {porte.repassages_max} au plus"
        )
        self._ecran(
            f"Porte repassée {ou} ({quel}) : défi ({trace['defi']}) levé seul après "
            f"{trace['attente_s']:g} s, sans action, {trace['ecart_s']:g} s après le passage précédent."
        )
        return courante, None
