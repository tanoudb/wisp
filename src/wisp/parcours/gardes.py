"""Les refus qui ne demandent aucune requête (recette, autorisation, tranche, verrou, passe non finie), le
périmètre d'exploration, les proxys de robots.txt et son lecteur (`_lecteur_robots`).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from ..etat import Etat
from ..proxy_identite import ProxyInvalide
from ..recettes import (
    SITEMAP_ROBOTS,
    _est_local,
)
from ..robots import Robots, phrase_non_lu
from ..robots_lecteur import NOTE_MEME_IP, SORTIE_DIRECTE, LecteurRobots, controler_proxy, refuser_proxy_d_identite
from ..rythme import rythme_de
from ._base import ATTENTE_APRES_ALERTE_S, PASSES_NON_FINIES, RefusParcours, Verrou
from .essai import lecteur_de_recette
from .options import _JOURNAL, _adresse_du_depart, _chemin_et_requete, _origine
from .socle import Socle


class _Gardes(Socle):
    def _evenement(self, etat: Etat, passe: int, genre: str, detail: Mapping[str, Any]) -> None:
        """Un événement de la passe : dans l'état, et dans le journal du labo (niveau DEBUG, fichier seulement). Dans
        une récolte partagée, il porte le nom de l'identité de la visite."""
        if self._identite_partage is not None and "identite" not in detail:
            detail = {**detail, "identite": self._identite_partage}
        etat.evenement(passe, genre, detail, self._horodatage())
        _JOURNAL.debug(
            "récolte %s passe %s : %s %s", self.recette.nom, passe, genre, json.dumps(detail, ensure_ascii=False)
        )

    # ── Refus qui ne demandent aucune requête ───────────────────────────
    def _refus_lancer(self, etat: Etat) -> dict[str, Any] | None:
        derniere = etat.derniere_passe()
        if (
            derniere
            and derniere["statut"] in PASSES_NON_FINIES
            and not (self.options.tout_refaire or self.options.nouvelle_passe)
        ):
            raise RefusParcours(
                f"la passe {derniere['numero']} n'est pas finie ({derniere['statut']}) : "
                f"`{self._commande_reprendre()}`, ou `lancer … --tout-refaire` pour tout recommencer"
            )
        return derniere

    def _refus_reprendre(self, etat: Etat, maintenant: bool, recette_modifiee: bool) -> dict[str, Any]:
        passe = etat.derniere_passe()
        if passe is None:
            raise RefusParcours(f"aucune passe à reprendre pour « {self.recette.nom} »")
        if passe["statut"] not in PASSES_NON_FINIES:
            raise RefusParcours(f"la passe {passe['numero']} est {passe['statut']} : rien à reprendre")
        if (passe["options"] or {}).get("partagee"):  # la reprendre seule remettrait en file les pages des identités
            raise RefusParcours(
                f"la passe {passe['numero']} est partagée entre identités : elle se reprend avec ses identités "
                f"(`uv run wisp recolte reprendre {self.recette.nom}`), jamais seule"
            )
        if passe["empreinte"] != self.empreinte and not recette_modifiee:
            raise RefusParcours(
                f"la recette a changé depuis le début de la passe {passe['numero']} : "
                f"`{self._commande_reprendre('--recette-modifiee')}` pour continuer avec la nouvelle"
            )
        if passe["statut"] == "arretee" and not maintenant and passe["fin"]:
            ecoule = (datetime.fromisoformat(self._horodatage()) - datetime.fromisoformat(passe["fin"])).total_seconds()
            if ecoule < ATTENTE_APRES_ALERTE_S:
                raise RefusParcours(
                    f"la passe {passe['numero']} s'est arrêtée sur alerte il y a {int(ecoule // 60)} min : "
                    f"attendre {ATTENTE_APRES_ALERTE_S // 3600} h, ou `{self._commande_reprendre('--maintenant')}`"
                )
        return passe

    def _avec_etat(self, controle: Callable[[Etat], object]) -> None:
        verrou = Verrou(self.dossier / "verrou")
        verrou.prendre()
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            controle(etat)
        finally:
            etat.fermer()
            verrou.liberer()

    def verifier_avant_lancer(self) -> None:
        """Tous les refus de `lancer` qui ne demandent aucune requête (recette, autorisation, tranche, verrou, passe
        non finie) : à appeler AVANT de démarrer quoi que ce soit (site du labo). Seul robots.txt, qu'il faut lire,
        est contrôlé plus tard."""
        self._controles()
        self._avec_etat(self._refus_lancer)

    def verifier_avant_reprendre(self, *, maintenant: bool = False, recette_modifiee: bool = False) -> None:
        """Idem pour `reprendre` (rien à reprendre, recette changée, attente après alerte, verrou)."""
        self._controles(reprise=True)
        self._avec_etat(lambda etat: self._refus_reprendre(etat, maintenant, recette_modifiee))

    def _verifier_perimetre_exploration(self) -> None:
        """Une exploration reprise (ou gardée de la passe) ne sort jamais des hôtes d'expérience : un `--hote` ajouté à
        la reprise, ou une recette changée, ne l'étend pas à un site public."""
        if self.options.exploration is None:
            return
        from ..ia.exploration import ExperienceRefusee, charger_sites_autorises, hote_d_experience

        try:
            sites = charger_sites_autorises()
        except ExperienceRefusee as erreur:
            raise RefusParcours(str(erreur)) from None
        interdits = sorted(h for h in self.recette.hotes if not hote_d_experience(h, sites))
        if interdits:
            raise RefusParcours(
                f"exploration reprise refusée : {', '.join(interdits)} n'est pas un hôte d'expérience "
                "(la passe a été lancée avec `--exploration`)"
            )

    # ── Contrôles de départ ─────────────────────────────────────────────
    def _controles(self, reprise: bool = False) -> None:
        recette = self.recette
        if not self.options.godmode and not recette.autorisation and not all(_est_local(h) for h in recette.hotes):
            raise RefusParcours("autorisation obligatoire : la recette vise un site qui n'est pas local")
        for nom in self.options.tranche:
            if nom not in recette.variables:
                raise RefusParcours(
                    f"variable inconnue : « {nom} » (déclarées : {', '.join(recette.variables) or 'aucune'})"
                )
        for type_page in self.options.sans:
            if type_page not in recette.pages:
                raise RefusParcours(
                    f"--sans : type de page inconnu « {type_page} » (connus : {', '.join(recette.pages)})"
                )
        try:
            rythme_de(recette)
        except ValueError as erreur:
            raise RefusParcours(str(erreur)) from erreur
        if self.options.budget is not None and not self.options.sources_ordre:
            raise RefusParcours(
                "budget de volume : l'ordre des sources (`sources_ordre`, sortie de `sources.selectionner`) est attendu"
            )
        self.refuser_proxy_robots()
        if any(d.sitemap is not None for d in recette.depart):
            nom = str(self.moteur.description().get("nom", ""))
            if nom.startswith("navigateur"):  # `auto` lit le fichier par son cran HTTP (`MoteurAuto.lire_borne`)
                raise RefusParcours(
                    f"un départ par sitemap se lit avec le moteur http ou auto (le moteur « {nom} » ne rend pas le "
                    "fichier tel quel : Chrome affiche un fichier XML dans sa propre page) : `--moteur http`"
                )

    def refuser_proxy_robots(self, proxys_identites: Iterable[str | None] = ()) -> None:
        """Le proxy « robots » n'est jamais un proxy déjà donné à une identité (ni `WISP_PROXY`, que le navigateur
        utilise) : refus avant toute requête. `proxys_identites` : leurs adresses, masquées ou non."""
        try:
            controler_proxy(self._proxy_robots())  # l'option de la ligne de commande n'est pas passée par la recette
            refuser_proxy_d_identite(self._proxy_robots(), [*proxys_identites, os.environ.get("WISP_PROXY")])
        except (ProxyInvalide, ValueError) as erreur:
            raise RefusParcours(str(erreur)) from None

    def _refuser_proxy_robots_du_partage(
        self, identites: Iterable[str | None], politique: Mapping[str, Any] | None
    ) -> None:
        """Récolte partagée : les proxys des identités et ceux de la réserve des identités neuves."""
        from ..identite import lire_reserve_proxy

        reserve: list[str | None] = []
        for fichier in (politique or {}).get("proxys") or ():
            try:
                reserve.append(lire_reserve_proxy(fichier)[1].masque())
            except ProxyInvalide:
                pass  # un fichier de réserve inutilisable est refusé ailleurs (gestionnaire), avec son vrai motif
        self.refuser_proxy_robots([*identites, *reserve])

    def _refuser_sitemap_partage(self) -> None:
        if any(d.sitemap is not None for d in self.recette.depart):
            raise RefusParcours(
                "un départ par sitemap ne se partage pas entre identités (ses fichiers sont lus par une seule passe, "
                "sans identité) : `recolte lancer` sans `--identites`"
            )

    def _options_gardees(self) -> dict[str, Any]:
        o = self.options
        return {
            "tranche": o.tranche,
            "pages_max": o.pages_max,
            "sans": list(o.sans),
            "respecter_robots": o.respecter_robots,
            "sans_cache": o.sans_cache,
            "proxy_robots": o.proxy_robots,
            "user_agent_robots": o.user_agent_robots,
            "tout_refaire": o.tout_refaire,
            "defis": self.reglage_defis.en_dict(),
            "hotes_en_plus": list(o.hotes_en_plus),
            "memoire": o.memoire,
            "source": o.source,
            "sensible": o.sensible,
            "cerveau": o.cerveau,
            "exploration": o.exploration,
            "sans_modele": o.sans_modele,
            "godmode": o.godmode,
            "strict": o.strict,
        }

    def _pages_max(self) -> int | None:
        """Le nombre de pages lues (échecs compris) où la passe s'arrête, en comptant depuis le début de la passe.
        Récolte partagée : la limite de la visite seule ; la borne de la recette vaut pour toute la récolte et se compte
        à part (`_borne_partagee_atteinte`), les autres identités lisant en même temps."""
        option = None if self.options.pages_max is None else self._decalage + self.options.pages_max
        recette = None if self._identite_partage is not None else self.recette.bornes.pages_max
        bornes = [b for b in (option, recette) if b is not None]
        return min(bornes) if bornes else None

    def _borne_partagee_atteinte(self) -> bool:
        """Récolte partagée : la borne `pages_max` de la recette est-elle atteinte par les identités ensemble ?"""
        borne = self.recette.bornes.pages_max
        if self._identite_partage is None or borne is None:
            return False
        return self._etat.compteurs(self._passe)["lues"] >= borne

    # ── robots.txt ──────────────────────────────────────────────────────
    def _proxy_robots(self) -> str | None:
        return self.options.proxy_robots or self.recette.robots.proxy

    def _lecteur_robots(self) -> LecteurRobots:
        """LE lecteur de robots.txt de la passe : jamais le moteur de la récolte (navigateur, identité, relais).
        Dans une récolte partagée, la lecture forcée de `--sans-cache` est faite une fois au lancement : les visites
        des identités prennent le cache qu'elle vient d'écrire."""
        if self._lecteur is None:
            self._lecteur = lecteur_de_recette(
                self.recette,
                proxy=self._proxy_robots(),
                user_agent=self.options.user_agent_robots,
                sans_cache=self.options.sans_cache and self._identite_partage is None,
                alerte=lambda message: self._ecran(f"ATTENTION : {message}"),
            )
        return self._lecteur

    def _robots_de(self, adresse: str) -> Robots:
        """robots.txt de l'origine de l'adresse, lu une fois par passe (par le lecteur à part, cache disque compris).
        Inaccessible = rien de permis."""
        origine = _origine(adresse)
        if origine not in self._robots:
            lecture = self._lecteur_robots().lire(origine)  # `DestinationRefusee` : une origine hors périmètre
            robots = lecture.robots(self.recette.robots.agent)
            self._robots_texte[origine] = lecture.texte_permis() if robots.etat == "lu" else ""
            self._robots[origine] = robots
            regler = getattr(self.moteur, "regler_crawl_delay", None)
            if regler is not None and robots.crawl_delay:  # l'horloge de l'hôte vaut pour toutes les étapes
                regler(urlsplit(origine).hostname or "", robots.crawl_delay)
            self._robots_resume[origine] = {**robots.resume(f"{origine}/robots.txt"), **lecture.resume()}
            self._noter_sortie_robots()
        return self._robots[origine]

    def _noter_robots_du_lancement(self, etat: Etat, passe: int) -> None:
        """Récolte partagée : le lancement a lu robots.txt (une seule fois pour toutes les identités) ; l'état de la
        passe garde cette lecture. Les visites des identités ne la remplacent pas par leur lecture du cache."""
        if self._robots_resume:
            etat.enregistrer_robots(passe, {**(etat.passe(passe)["robots"] or {}), **self._robots_resume})
            self._etat, self._passe = etat, passe
            self._noter_sortie_robots()

    def _noter_sortie_robots(self) -> None:
        """Une lecture réseau par accès direct sort par l'adresse IP de la récolte : écrit une fois dans le journal de
        la passe (dès qu'elle est ouverte)."""
        etat = getattr(self, "_etat", None)
        if self._meme_ip_notee or etat is None or getattr(self, "_passe", None) is None:
            return
        directes = [
            r
            for r in self._robots_resume.values()
            if r.get("lecture") == "réseau" and r.get("sortie") == SORTIE_DIRECTE
        ]
        if directes:
            self._meme_ip_notee = True
            self._evenement(etat, self._passe, "robots_sortie", {"sortie": SORTIE_DIRECTE, "note": NOTE_MEME_IP})
            self._ecran(f"robots.txt lu par le lecteur à part, sortie directe : {NOTE_MEME_IP}.")

    def _verifier_le_depart(self, reprise: bool = False) -> None:
        """Refuse avant toute page si robots.txt est inaccessible, ou (nouvelle passe) interdit le départ."""
        if self.options.ignorer_robots:
            return
        for depart in self.recette.depart:
            adresse = _adresse_du_depart(depart)
            robots = self._robots_de(adresse)
            if robots.etat == "inaccessible":
                raise RefusParcours(
                    f"robots.txt inaccessible (statut {robots.statut}) pour {_origine(adresse)} : "
                    "rien n'est permis pour cette passe (sans `--robots`, robots.txt est ignoré)"
                )
            if robots.etat == "non lu":  # une page à la place du fichier : rien n'est lu, donc rien n'est permis
                raise RefusParcours(
                    f"{phrase_non_lu(robots.statut)} pour {_origine(adresse)} : rien n'est permis pour cette passe "
                    "(sans `--robots`, robots.txt est ignoré)"
                )
            interdit = depart.sitemap != SITEMAP_ROBOTS and not robots.permis(_chemin_et_requete(adresse))
            if not reprise and interdit:
                raise RefusParcours(f"robots.txt interdit le départ : {adresse}")
