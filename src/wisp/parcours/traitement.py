"""`_traiter` (lit une page, juge, note la requête) et les défis : défi non résolu, humain attendu, escalade
du moteur `auto`, `lastmod` du sitemap, page à revisiter.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from ..blocage import contenu_attendu_present, juger
from ..etat import Page
from ..hotes import correspond
from ..identite import IdentiteRefusee
from ..perimetre import DestinationRefusee
from ..recettes import (
    chemin_et_parametres,
    contenu_json,
)
from ..reglage_defis import MOTIF_OPTION_DESACTIVEE
from ..sentinelle import Alerte, detecter_defi
from ._base import PAS_ATTENTE_HUMAIN_S, RefusParcours, Reponse, _SautRefuse
from .options import _alerte_refus_explicite, _chemin_et_requete, _hote, _page_ordinaire
from .socle import Socle


class _Traitement(Socle):
    def _traiter(self, page: Page) -> tuple[Alerte | None, int]:
        """Lit une page. Rend (alerte éventuelle, 1 si une requête a été faite et la page notée)."""
        etat, recette = self._etat, self.recette
        quand = self._horodatage
        self._alerte_en_premiere = False
        if not correspond(_hote(page.adresse), self._hotes):  # défense en profondeur : jamais d'hôte hors recette
            etat.terminer_page(page, etat="interdite", decision="hors_hotes", quand=quand())
            return None, 0
        changement = self._changement_lastmod(page) if self._incrementale else None
        if changement is False:  # son sitemap donne la même date de modification qu'à sa dernière lecture
            etat.terminer_page(page, etat="evitee", decision="inchangee", quand=quand())
            return None, 0
        if self._incrementale and changement is None and not self._a_revisiter(page):
            etat.terminer_page(page, etat="evitee", decision="deja_lue", quand=quand())
            return None, 0
        if not self.options.ignorer_robots:
            robots = self._robots_de(page.adresse)
            if not robots.permis(_chemin_et_requete(page.adresse)):
                etat.terminer_page(page, etat="interdite", decision="interdite", quand=quand())
                return None, 0
            crawl_delay = robots.crawl_delay
        else:
            crawl_delay = None
        # La durée de lecture se tire ici, pour une page vraiment demandée : une fiche évitée (passe incrémentale) ne
        # prend rien au plan, sinon les blocs de trois de la lecture humaine ne valent plus pour les pages lues.
        self._regler_lecture()
        conditionnel, anciens = self._conditionnel_de(page, changement)
        corps_post, adresse_lue = self._corps_post_de(page.type, page.adresse)
        if corps_post is not None:
            conditionnel = anciens = None  # un POST n'est jamais conditionnel
        # Une lecture déjà lancée (concurrence) a passé la cadence à son départ ; une page déjà en mémoire (lue par le
        # profil ou l'essai) ne part pas vers le site : rien à ménager, donc aucune attente de Crawl-delay.
        entetes = self._entetes_de(
            page.type
        )  # les en-têtes de recette (relevés une fois par passe) ; vide sans `entetes`
        en_memoire = getattr(self.moteur, "en_memoire", None)
        deja_lue = bool(
            en_memoire is not None and not conditionnel and en_memoire(adresse_lue, corps_post, entetes or None)
        )
        if page.adresse not in self._prelues and not deja_lue:
            self._ralentir_selon_les_faits(page.adresse)
            self._cadence.attendre(crawl_delay, hote=_hote(page.adresse))
        self._compter_la_page(adresse_lue)  # une page demandée : comptée dans le budget de volume par hôte
        debut = self._horloge()
        try:
            reponse = self._lire(adresse_lue, conditionnel=conditionnel, corps_post=corps_post, entetes=entetes or None)
            if adresse_lue != page.adresse and reponse.statut is not None and 200 <= reponse.statut < 300:
                reponse.adresse_finale = page.adresse  # la suite (`suivre: suite`) repart de l'adresse virtuelle
        except DestinationRefusee as erreur:
            etat.rendre(page)
            return Alerte("hors_site", f"hors périmètre : {erreur}", page.adresse), 0
        except _SautRefuse as refus:
            if refus.alerte is not None:
                etat.rendre(page)  # rien n'a été lu : la page reste à faire
                return refus.alerte, 0
            etat.terminer_page(page, etat="interdite", decision="interdite", quand=quand())
            return None, 0
        except (IdentiteRefusee, RefusParcours):
            etat.rendre(page)  # rien n'a été lu : la page reste à faire pour la reprise
            raise
        except Exception as erreur:  # noqa: BLE001 — panne réseau qui dure : échec noté, la passe continue
            tombee = self._identite_tombee()
            if (
                tombee is not None
            ):  # l'identité tombe : la panne est la sienne, pas celle de la page ; une autre la lira
                etat.rendre(page)
                return Alerte("identite_tombee", tombee, page.adresse), 0
            etat.terminer_page(page, etat="echec", decision="echec", quand=quand())
            self._evenement(etat, self._passe, "echec", {"adresse": page.adresse, "erreur": str(erreur)})
            return self._sentinelle.noter(page.type, "echec", page.adresse), 1

        self._noter_montees()
        reponse, alerte = self._garder_la_porte(page, reponse)
        if alerte is not None:
            etat.rendre(page)
            return alerte, 0
        if reponse.statut == 304 and conditionnel is not None and anciens is not None:
            gardes = etat.liens_gardes(page.canon)
            if gardes is not None:
                return self._page_non_modifiee(page, reponse, gardes, anciens, debut), 1
            reponse = self._lire(page.adresse, entetes=entetes or None)  # liens perdus : la page est relue en entier

        fins = recette.pages[page.type].statuts_de_fin

        def juger_la_reponse(rep: Reponse) -> Alerte | None:
            refus = _alerte_refus_explicite(page.adresse, rep)  # avant tout : jamais contourné (`gardes`)
            if refus is not None:
                return refus
            if rep.statut in fins:
                return None  # `statuts_de_fin` : le site dit « plus de page » ; la page est faite, sans alerte
            dans_le_motif = True
            if rep.statut is not None and 200 <= rep.statut < 300:
                cible = chemin_et_parametres(rep.adresse_finale, self._ignores)
                dans_le_motif = (
                    page.donnee or re.search(recette.pages[page.type].url, cible) is not None
                )  # regex-recette
            return self._sentinelle.examiner(
                type_page=page.type,
                adresse=page.adresse,
                statut=rep.statut,
                adresse_finale=rep.adresse_finale,
                dans_le_motif=dans_le_motif,
                html=rep.html,
                entetes=rep.entetes,
                contenu_attendu=contenu_attendu_present(
                    rep.statut, rep.html, recette.pages[page.type].requis, contenu_json(recette.pages[page.type])
                ),
            ) or self._alerte_escalade(page, rep)

        alerte = juger_la_reponse(reponse)
        if not self.reglage_defis.resoudre and reponse.statut not in fins:
            if alerte is None:  # un défi que la sentinelle ne reconnaît pas, mais le détecteur de blocage si
                alerte = self._defi_du_detecteur(page, reponse)
            if alerte is not None and self._est_un_defi(reponse, alerte):
                reponse, alerte = self._defi_non_resolu(page, reponse, alerte, juger_la_reponse)
        if alerte is not None:
            etat.rendre(page)  # la page n'a pas été lue : elle reste à faire
            return alerte, 0
        reussie = reponse.statut is not None and 200 <= reponse.statut < 300

        total_ms = lambda: (self._horloge() - debut) * 1000  # noqa: E731
        if reponse.statut in fins:
            # `statuts_de_fin` : la recette a déclaré que ce statut veut dire « plus de page » : une fin attendue,
            # pas un échec de lecture (elle reste « faite »).
            decision = "fin"
            etat.terminer_page(
                page, etat="faite", statut=reponse.statut, decision=decision, quand=quand(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
        elif reponse.statut in (404, 410):
            # La page attendue n'existe pas : un échec de lecture (compté, tracé dans `echecs.jsonl`).
            decision = "introuvable"
            etat.terminer_page(
                page, etat="faite", statut=reponse.statut, decision=decision, quand=quand(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
        elif not reussie:
            decision = "echec"
            etat.terminer_page(
                page, etat="echec", statut=reponse.statut, decision=decision, quand=quand(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
        else:
            decision = self._lire_la_page(page, reponse, total_ms)
        return self._sentinelle.noter(page.type, decision, page.adresse), 1

    # ── Défi non résolu (option `resoudre_defis` fausse) ────────────────
    @staticmethod
    def _est_un_defi(reponse: Reponse, alerte: Alerte) -> bool:
        """La réponse refusée est-elle un défi (et pas un refus franc) ? L'alerte `defi` de la sentinelle, ou un statut
        d'alerte dont la page est un défi (un 403 de Cloudflare en est un), par la sentinelle ou par le détecteur de
        blocage."""
        if alerte.signe == "defi":
            return True
        if alerte.signe != "statut":
            return False
        if detecter_defi(reponse.html, reponse.entetes) is not None:
            return True
        return juger(reponse.statut, reponse.entetes, reponse.html, integrite=False).etat == "defi"

    def _defi_du_detecteur(self, page: Page, reponse: Reponse) -> Alerte | None:
        """Option `resoudre_defis` fausse : une page servie sans alerte (2xx) que `blocage.juger` reconnaît comme un
        défi (AWS WAF, widget de CAPTCHA seul sur la page…) est un défi, pas une page à extraire. Le contenu attendu du
        type de page (`requis`) distingue le widget d'un formulaire d'une page de défi."""
        requis = self.recette.pages[page.type].requis
        verdict = juger(
            reponse.statut,
            reponse.entetes,
            reponse.html,
            attendu=[requis] if requis else None,
            integrite=False,
            contenu_json=contenu_json(self.recette.pages[page.type]),
        )
        if verdict.etat != "defi":
            return None
        nature = verdict.fournisseur or verdict.motif
        return Alerte("defi", f"page de défi ({nature})", page.adresse, reponse.statut)

    def _defi_non_resolu(
        self, page: Page, reponse: Reponse, alerte: Alerte, juger_la_reponse: Callable[[Reponse], Alerte | None]
    ) -> tuple[Reponse, Alerte | None]:
        """Un défi, alors que le moteur ne clique rien. Fenêtre visible et `intervention_humaine` : pause, une personne
        le résout, la récolte reprend sur la page qui apparaît (jugée comme toute page). Sinon, ou si l'attente est
        épuisée : arrêt propre, alerte `defi` au motif « défi non résolu (option désactivée) »."""
        reglage = self.reglage_defis
        if reglage.attend_l_humain and getattr(self.moteur, "fenetre_visible", False):
            levee, arret = self._attendre_l_humain(page, reponse, alerte)
            if levee is not None:
                return levee, juger_la_reponse(levee)
            return reponse, arret
        return reponse, Alerte(
            "defi", f"{MOTIF_OPTION_DESACTIVEE} : {alerte.detail}", alerte.adresse, alerte.statut, defi=alerte.defi
        )

    def _attendre_l_humain(self, page: Page, reponse: Reponse, alerte: Alerte) -> tuple[Reponse | None, Alerte | None]:
        """Pause : regarde la page sur place, puis après chaque seconde, `attente_humain_s` au plus, SANS AUCUNE action
        (ni clic, ni rechargement). Rend la page apparue une fois le défi levé (et l'alerte None), ou None et l'alerte
        d'arrêt (le défi est toujours là, ou le moteur ne sait pas relire la page)."""
        attente = self.reglage_defis.attente_humain_s
        sans_regard = Alerte(
            "defi", f"{MOTIF_OPTION_DESACTIVEE} : {alerte.detail}", alerte.adresse, alerte.statut, defi=alerte.defi
        )
        courante = self.moteur.relire()
        if courante is None:  # un moteur qui ne sait pas regarder la page ne saura pas quand la personne a fini
            return None, sans_regard
        trace: dict[str, Any] = {
            "adresse": page.adresse,
            "defi": alerte.detail,
            "attente_max_s": attente,
            "attente_s": 0.0,
            "levee": False,
        }
        self._pauses_humaines.append(trace)
        self._evenement(self._etat, self._passe, "defi_attente_humaine", {**trace, "phase": "debut"})
        self._ecran(
            f"PAUSE : défi sur {page.adresse} ({alerte.detail}). Résolvez-le vous-même dans la fenêtre du navigateur : "
            f"Wisp ne clique rien. Attente de {attente:g} s au plus, puis arrêt."
        )
        ecoule = 0.0
        while courante is not None:
            if self._page_sans_defi(courante):
                break
            if ecoule >= attente:
                courante = None
                break
            pas = min(PAS_ATTENTE_HUMAIN_S, attente - ecoule)
            self._dormir(pas)
            ecoule += pas
            courante = self.moteur.relire()
        trace["attente_s"] = ecoule
        trace["levee"] = courante is not None
        self._evenement(self._etat, self._passe, "defi_attente_humaine", {**trace, "phase": "fin"})
        if courante is None:
            self._ecran(f"ARRÊT : le défi sur {page.adresse} n'a pas été résolu en {ecoule:g} s.")
            detail = (
                f"{MOTIF_OPTION_DESACTIVEE} après {ecoule:g} s d'attente d'une intervention humaine ({alerte.detail})"
            )
            return None, Alerte("defi", detail, alerte.adresse, alerte.statut, defi=alerte.defi)
        self._ecran(f"Défi levé après {ecoule:g} s : la récolte reprend.")
        courante.duree_ms = reponse.duree_ms
        return courante, None

    @staticmethod
    def _page_sans_defi(reponse: Reponse) -> bool:
        """La vraie page est-elle apparue ? En 2xx, sans défi reconnu (sentinelle ou détecteur de blocage)."""
        return (
            _page_ordinaire(reponse)
            and juger(reponse.statut, reponse.entetes, reponse.html, integrite=False).etat != "defi"
        )

    def _noter_montees(self) -> None:
        """Moteur `auto` : chaque montée de cran est écrite dans l'état de la passe (événement `escalade`)."""
        for montee in getattr(self.moteur, "montees_a_noter", lambda: [])():
            self._evenement(self._etat, self._passe, "escalade", montee)

    def _alerte_escalade(self, page: Page, reponse: Reponse) -> Alerte | None:
        """Moteur `auto` : un défi ou un refus encore là au DERNIER cran arrête la passe, avec une alerte (jamais un
        clic, jamais un nouvel essai). Seulement si la réponse est celle que le moteur vient de juger (la porte
        d'entrée a pu la remplacer par la page validée)."""
        verdict = getattr(self.moteur, "dernier_verdict", None)
        if (
            verdict is None
            or verdict.etat not in ("defi", "bloque")
            or not getattr(self.moteur, "au_dernier_cran", False)
            or reponse is not getattr(self.moteur, "derniere_reponse", None)
        ):
            return None
        dernier = self.moteur.description()["niveau"]
        nom = f"{verdict.motif}" + (f" [{verdict.fournisseur}]" if verdict.fournisseur else "")
        detail = f"{nom} : dernier cran de l'escalade ({dernier}), rien de plus à tenter"
        return Alerte("defi" if verdict.etat == "defi" else "blocage", detail, page.adresse, reponse.statut)

    def _changement_lastmod(self, page: Page) -> bool | None:
        """Ce que dit la date de modification du sitemap (départ `depuis_lastmod`, adresse déjà lue) :
        `True` elle a changé (ou n'existait pas à la dernière lecture) : relire, même si `revisiter` dirait non ;
        `False` elle n'a pas changé : ne pas relire, même si `revisiter` dirait oui ;
        `None` rien à comparer : la règle `revisiter` décide."""
        if not page.depuis_lastmod or not page.lastmod:
            return None
        lue, avant = self._etat.lastmod_de_la_derniere_lecture(page.canon, self._base, self._passe)
        return None if not lue else avant != page.lastmod

    def _a_revisiter(self, page: Page) -> bool:
        """Vrai si la page doit être demandée dans cette passe : jamais lue (réussie) avant, ou `revisiter` de son
        type la rend due (`toujours`, ou `<n>j` : dernière lecture plus vieille que n jours)."""
        derniere = self._etat.derniere_lecture(page.canon, self._base, self._passe)
        if derniere is None:
            return True
        regle = self.recette.pages[page.type].revisiter
        if regle is None:  # ce type ne demande pas de revenir sur ses pages
            return False
        if regle == "toujours":
            return True
        if regle == "jamais":
            return False
        age = datetime.fromisoformat(self._horodatage()) - datetime.fromisoformat(derniere)
        return age.total_seconds() >= int(regle[:-1]) * 86400
