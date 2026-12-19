"""Ce qui entoure la lecture d'une page : 403 des ressources (photo, appel de données), lecture humaine,
dernière liste, retour à la liste, entrée par la liste et porte de la page.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ..blocage import contenu_attendu_present
from ..etat import Etat, Page
from ..hotes import correspond
from ..identite import IdentiteRefusee
from ..perimetre import DestinationRefusee
from ..recettes import (
    chemin_et_parametres,
    contenu_json,
)
from ..sentinelle import Alerte, verdict_identite
from ..sources import choisir_source
from ._base import RefusParcours, Reponse, _SautRefuse
from .options import _chemin_et_requete, _hote, _secondes
from .socle import Socle


class _Pages(Socle):
    # ── Sentinelle : ressources de la page ──────────────────────────────
    def _controler_ressources(self) -> Alerte | None:
        """Un 403 reçu pour une photo ou un appel de données du même hôte est un refus (au même titre que celui de la
        page) : la passe s'arrête avant toute nouvelle navigation. Sur la première page de la passe, c'est un
        bannissement (`verdict_identite`). Sauf si son corps est un défi : alerte `defi`, jamais un bannissement, et
        rien du tout si c'est le défi de la porte qui peut être repassée (`_defi_de_porte_sur_ressource`)."""
        relever = getattr(self.moteur, "refus_ressources", None)
        if relever is None:
            return None
        alerte = self._sentinelle.examiner_ressources(relever())
        if alerte is not None and alerte.defi is None:
            self._refus_ressource_vu = alerte  # un refus franc : `_noter_alerte_identite` le compte à part
        if alerte is not None and alerte.defi == "arena":  # le moins grave en dernier : il n'y a que des défis de porte
            return self._defi_de_porte_sur_ressource(alerte)
        return alerte

    def _defi_de_porte_sur_ressource(self, alerte: Alerte) -> Alerte | None:
        """Le défi de la porte de l'Arena servi à la place d'une ressource (photo, appel de données) : le laissez-passer
        a expiré pendant la page (répétition 2 de la course I9). Il est jugé comme le même défi servi en page à ce
        moment (`_juger_le_retour`), SANS RIEN demander ni attendre : un humain ne recharge pas la page pour une photo
        manquante. Acceptable : aucune alerte, la visite continue ; la prochaine page rencontre le défi et repasse la
        porte par `_porte_en_cours` (comptée, tracée) ; si la visite finit avant, la suivante passe la porte d'entrée.
        Sinon (porte non repassable, défi revenu trop tôt, repassages épuisés, écart trop court) : l'alerte (`defi`, ou
        `porte_revenue`), jamais un bannissement. Tracé (événement `porte_ressource`) ; pas un passage de la porte."""
        if not self._repasser:
            return alerte
        vu = self._horodatage()
        en_rafale, trop_tot, refus = self._juger_le_retour(vu)
        trace: dict[str, Any] = {
            "adresse": alerte.adresse,
            "defi": alerte.defi,
            "ecart_s": _secondes(self._dernier_passage, vu),
            "rafale": en_rafale,
        }
        if trop_tot is not None:
            trace.update(refus="duree_s", revenue_apres_s=trop_tot)
            self._evenement(self._etat, self._passe, "porte_ressource", trace)
            detail = self._detail_porte_revenue("porte (sur une ressource de la page)", "arena", trop_tot)
            return Alerte("porte_revenue", detail, alerte.adresse, alerte.statut)
        if refus is not None:
            trace["refus"], raison = refus
            self._evenement(self._etat, self._passe, "porte_ressource", trace)
            self._ecran(f"Porte : défi (arena) sur une ressource ({alerte.adresse}), pas de passage : {raison}.")
            return alerte
        self._evenement(self._etat, self._passe, "porte_ressource", trace)
        self._ecran(
            f"Porte : défi (arena) servi à la place d'une ressource ({alerte.adresse}), {trace['ecart_s']:g} s après "
            "le passage précédent : la visite continue, la porte sera repassée à la page suivante, sans action."
        )
        return None

    # ── Budget de volume par hôte (multi-source) ────────────────────────
    def _compter_la_page(self, adresse: str) -> None:
        """Une page demandée au site : comptée dans le budget de volume par hôte (`Options.budget`), quand il est
        donné (une requête pour son hôte, `sources.BudgetVolume.enregistrer`). Sans budget : rien ne change."""
        if self._budget is not None:
            self._budget.enregistrer(_hote(adresse))

    def _budget_permis(self) -> bool:
        """Le budget de volume laisse-t-il la source de cette passe continuer ? `sources.choisir_source` avant la
        page suivante, sur les sources depuis celle de la passe (`Options.sources_ordre`) : vrai si c'est encore
        elle qui a du budget ; faux si aucune n'en a (toutes à leur seuil) ou si c'est la suivante (bascule sur
        la source suivante). Toujours vrai sans budget."""
        if self._budget is None:
            return True
        choix = choisir_source(self._sources_ordre, self._budget)
        if choix.source is None:
            return False
        return self._source_courante is None or choix.source.nom == self._source_courante

    def _arret_du_budget(self) -> dict[str, Any]:
        """L'arrêt d'une passe sur le seuil de volume de sa source : la raison de `choisir_source` (toutes les
        sources à leur seuil, ou la bascule vers la source suivante), l'heure, et la source qui prend la suite."""
        assert self._budget is not None
        choix = choisir_source(self._sources_ordre, self._budget)
        return {
            "signe": "budget",
            "detail": choix.raison,
            "quand": self._horodatage(),
            "bascule": choix.bascule,
            "source": choix.source.nom if choix.source is not None else None,
        }

    # ── Lecture humaine (`lecture.py`) ──────────────────────────────────
    def _regler_lecture(self) -> None:
        """Choisit la durée de la page qui va être lue et dit au moteur de la parcourir vite ou en entier."""
        if self._plan is None:
            return
        self._duree_voulue = self._plan.duree_suivante()
        regler = getattr(self.moteur, "regler_lecture", None)
        if regler is not None:
            regler(self._plan.legere(self._duree_voulue))

    def _attendre_la_lecture(self, debut: float) -> None:
        """Reste sur la page jusqu'à la durée choisie (le moteur en a déjà passé une partie à lire et à bouger)."""
        reste = self._duree_voulue - (self._horloge() - debut)
        if reste > 0:
            self._pause_totale += reste
            self._dormir(reste)

    def _derniere_liste(self, etat: Etat, passe: int) -> Page | None:
        """La dernière page du type de départ (la liste) lue avec succès dans la passe, ou None."""
        type_liste = self.recette.depart[0].type
        for ligne in reversed(etat.lignes_pages(passe)):
            if ligne["type"] == type_liste and ligne["etat"] == "faite" and ligne["decision"] == "ok":
                return Page(
                    ligne["id"], ligne["passe"], ligne["adresse"], ligne["type"], ligne["canon"],
                    profondeur=ligne["profondeur"],
                )  # fmt: skip
        return None

    def _apres_la_page(self, page: Page, debut: float, lues: int, limite: int | None) -> tuple[Alerte | None, int]:
        """Attend la fin de la lecture, puis, parfois, revient à la liste ou revoit une fiche : une vraie requête, prise
        sur le budget de pages. Rend (alerte éventuelle, nombre de pages demandées en plus : 0 ou 1).

        Dans une passe incrémentale, les fiches déjà lues sont évitées : une visite ne lit presque que des listes.
        Une page de liste (sauf la première) s'y lit alors comme une fiche, et le retour se fait à la page de liste
        d'avant : sans cela, une suite de pages de liste toutes distinctes serait une navigation linéaire."""
        assert self._plan is not None
        self._attendre_la_lecture(debut)
        retour = self._liste
        if page.type == self.recette.depart[0].type:
            precedente, self._liste = self._liste, page
            if not self._incrementale or precedente is None or precedente.canon == page.canon:
                return None, 0
            retour = precedente
        self._feuilles.append(page)
        action = self._plan.action(len(self._feuilles), None if limite is None else limite - lues)
        if action == "liste":
            cible = retour
        elif action == "revoir" and len(self._feuilles) >= 2:
            cible = self._plan.feuille_a_revoir(self._feuilles)
        else:
            cible = None
        if cible is None:
            return None, 0
        alerte = self._controler_ressources()
        if alerte is not None:
            return alerte, 0
        alerte, debut, demandee = self._relire(cible)
        if not demandee:
            return None, 0  # interdite par robots.txt ou hors des hôtes : rien n'a été demandé, rien n'est compté
        if alerte is None:
            self._attendre_la_lecture(debut)
        return alerte, 1

    def _relire(self, cible: Page) -> tuple[Alerte | None, float, bool]:
        """Demande une page déjà lue (retour à la liste, fiche revue). Même garde que `_traiter` (périmètre, sauts,
        porte, sentinelle) ; rien n'est écrit dans l'état de la passe (une page n'y est qu'une fois). Comme `_traiter` :
        jamais un hôte hors recette, robots.txt revérifié, son `Crawl-delay` respecté, et un défi revenu en cours de
        passe traité par `_porte_en_cours` (répétition de la course I9 : la porte de 600 s expirait sur un retour à la
        liste, l'Arena servait son défi en 403 et la sentinelle s'arrêtait sur le statut). Rend (alerte, début, page
        demandée)."""
        if not correspond(_hote(cible.adresse), self._hotes):
            return None, self._horloge(), False
        if not self._budget_permis():
            return None, self._horloge(), False  # budget de volume : la source de la passe est à son seuil
        crawl_delay = None
        if not self.options.ignorer_robots:
            robots = self._robots_de(cible.adresse)
            if not robots.permis(_chemin_et_requete(cible.adresse)):
                return None, self._horloge(), False
            crawl_delay = robots.crawl_delay
        self._alerte_en_premiere = False
        self._regler_lecture()
        self._cadence.attendre(crawl_delay, hote=_hote(cible.adresse))
        self._compter_la_page(cible.adresse)
        debut = self._horloge()
        try:
            reponse = self._lire(cible.adresse)
        except DestinationRefusee as erreur:
            return Alerte("hors_site", f"hors périmètre : {erreur}", cible.adresse), debut, True
        except _SautRefuse as refus:
            return refus.alerte, debut, True
        except (IdentiteRefusee, RefusParcours):
            raise  # refus du moteur : la passe s'arrête visiblement, ce n'est pas un échec de page
        except Exception as erreur:  # noqa: BLE001 — panne réseau qui dure : échec noté, la passe continue
            self._evenement(self._etat, self._passe, "echec", {"adresse": cible.adresse, "erreur": str(erreur)})
            return self._sentinelle.noter(cible.type, "echec", cible.adresse), debut, True
        # Une relecture n'est la première page que pour l'entrée par la liste d'une visite qui reprend la passe (porte
        # d'entrée) ; sinon seule la porte en cours de passe s'applique.
        reponse, alerte = self._garder_la_porte(cible, reponse, relecture=True)
        if alerte is not None:
            return alerte, debut, True
        reussie = reponse.statut is not None and 200 <= reponse.statut < 300
        dans_le_motif = True
        if reussie:
            cible_finale = chemin_et_parametres(reponse.adresse_finale, self._ignores)
            dans_le_motif = re.search(self.recette.pages[cible.type].url, cible_finale) is not None  # regex-recette
        alerte = self._sentinelle.examiner(
            type_page=cible.type,
            adresse=cible.adresse,
            statut=reponse.statut,
            adresse_finale=reponse.adresse_finale,
            dans_le_motif=dans_le_motif,
            html=reponse.html,
            entetes=reponse.entetes,
            contenu_attendu=contenu_attendu_present(
                reponse.statut,
                reponse.html,
                self.recette.pages[cible.type].requis,
                contenu_json(self.recette.pages[cible.type]),
            ),
        )
        if alerte is not None:
            return alerte, debut, True
        self._relectures.append({"adresse": cible.adresse, "type": cible.type, "statut": reponse.statut})
        return self._sentinelle.noter(cible.type, "ok" if reussie else "echec", cible.adresse), debut, True

    def _entree_due(self, page: Page, limite: int | None, lues: int) -> bool:
        """Faut-il entrer par la liste avant `page` ? Seulement au début d'une visite qui reprend la passe avec la
        lecture humaine, quand la première page de la file n'est pas une liste, qu'elle sera vraiment demandée (pas
        évitée par une passe incrémentale) et que le budget laisse la liste ET elle."""
        if not self._entree_par_la_liste:
            return False
        self._entree_par_la_liste = False  # une fois par visite, au plus
        return (
            self._liste is not None
            and page.type != self.recette.depart[0].type
            and (limite is None or limite - lues >= 2)
            and (not self._incrementale or self._a_revisiter(page))
        )

    def _entrer_par_la_liste(self) -> tuple[Alerte | None, int]:
        """Une visite qui reprend la passe commence par la dernière liste lue, comme un visiteur qui revient sur la
        liste qu'il parcourait, puis lit la fiche suivante de la file. Sans cela, elle commençait sur cette
        fiche, et la liste revue juste après était un chemin neuf pour la session : dès la deuxième fiche, quatre
        pages distinctes (`navigation_lineaire`). La liste est une relecture (rien n'est écrit dans l'état de la
        passe), prise sur le budget ; c'est la première page de la visite : la porte d'entrée s'y applique, et un refus
        y vaut bannissement, comme à la première page d'une passe. Rend (alerte éventuelle, pages demandées : 0 ou
        1)."""
        assert self._liste is not None
        alerte, debut, demandee = self._relire(self._liste)
        if not demandee:
            return None, 0
        if alerte is None:
            self._attendre_la_lecture(debut)
            alerte = self._controler_ressources()  # un refus reçu pendant la liste, avant la page suivante
        return alerte, 1

    def _garder_la_porte(
        self, page: Page, reponse: Reponse, *, relecture: bool = False
    ) -> tuple[Reponse, Alerte | None]:
        """La porte, pour toute page demandée (lue ou relue) : à la première page de la passe ou du lancement, la porte
        d'entrée (un refus y vaut bannissement : `_alerte_en_premiere`) ; ensuite, si la recette le permet, la porte en
        cours de passe."""
        self._alerte_en_premiere = self._premiere_page
        if self._premiere_page:
            self._premiere_page = False
            reponse, alerte = self._porte_d_entree(page, reponse)
            if alerte is None and self._repasser and self._porte is not None and self._porte["franchie"]:
                self._dernier_passage = self._horodatage()  # l'entrée compte comme un passage de la porte
                self._rafale = (self._dernier_passage, 1)
            return reponse, alerte
        if self._repasser:
            return self._porte_en_cours(page, reponse, relecture=relecture)
        return reponse, None

    def _noter_alerte_identite(self, alerte: Alerte) -> None:
        """Moteur en mode identité : l'alerte (ou le bannissement) est écrit dans l'état de l'identité. Rien d'autre :
        aucune requête, aucune action, aucun nouvel essai."""
        identite = getattr(self.moteur, "identite", None)
        if identite is not None:
            verdict = verdict_identite(alerte, self._alerte_en_premiere)
            identite.marquer(verdict, f"{alerte.signe} : {alerte.detail}", datetime.fromisoformat(self._horodatage()))
            # Usure (`usure.py`) : l'alerte est comptée par `marquer` ; ici, sa nature (défi, refus de ressource).
            if alerte.signe in ("defi", "porte_revenue"):
                identite.compter("defis")
            elif alerte is self._refus_ressource_vu:
                identite.compter("refus_ressources")

    def _noter_porte_identite(self) -> None:
        identite = getattr(self.moteur, "identite", None)
        if identite is not None:
            identite.noter_porte(datetime.fromisoformat(self._horodatage()))
            identite.compter("defis")  # un défi franchi use l'identité comme un défi qui l'arrête (`usure.py`)

    def _arret(self, alerte: Alerte) -> dict[str, Any]:
        return {
            "signe": alerte.signe,
            "detail": alerte.detail,
            "adresse": alerte.adresse,
            "statut": alerte.statut,
            "quand": self._horodatage(),
        }
