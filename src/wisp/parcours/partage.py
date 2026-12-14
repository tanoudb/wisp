"""La récolte partagée entre identités (étape 4.2) : visite d'une identité, ouverture et reprise de la passe,
renouvellement des identités tombées et clôture.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..etat import Etat
from ._base import PASSES_NON_FINIES, RefusParcours, Verrou
from .options import Bilan, _refus_explicite_de, proxy_masque_de
from .socle import Socle


class _Partage(Socle):
    def visiter_partage(self, identite: str, pages_max: int) -> Bilan:
        """Une visite de l'identité `identite` sur une récolte partagée par plusieurs identités (étape 4.2) : au plus
        `pages_max` pages de la file commune, chacune prise par une seule identité à la fois.

        La passe est ouverte par la première visite, rejointe par les suivantes, jamais rouverte une fois finie
        (`Etat.passe_partagee`). Avant toute requête : les pages que l'identité tenait encore (coupure) et celles des
        identités qui ne travaillent plus (verrou de travail libre) reviennent en file ; puis la première page est
        prise. Rien à prendre : aucun navigateur n'est ouvert (`attente` si d'autres identités tiennent encore des
        pages, `terminee` si la récolte est finie). Chaque visite est un navigateur relancé : sa première page passe la
        porte d'entrée, un refus y vaut bannissement.

        Au premier signe de la sentinelle (`alerte` ou `banni`), l'identité s'arrête tout de suite : aucun nouvel
        essai, aucune page de plus ; la page qu'elle tenait revient en file (événement `rendue`) et la passe continue
        pour les autres identités (elle n'est jamais notée `arretee` par une identité). La visite qui finit la passe
        écrit les exports et `resume.json` ; les autres ne les touchent pas (une seule écriture).
        `resume.travail_fini` : plus rien à faire pour personne (passe finie, ou borne `pages_max` de la recette
        atteinte pour la récolte entière)."""
        from ..gestionnaire import travailleur_vivant, verrou_travailleur  # le gestionnaire importe ce module

        self._controles()
        self._refuser_sitemap_partage()
        self._refuser_proxy_robots_du_partage([proxy_masque_de(identite)], None)
        self._identite_partage = identite
        self.options.pages_max = pages_max
        self._debut_visite = self._horodatage()
        travail = verrou_travailleur(self.dossier, identite)
        etat = Etat(self.dossier / "etat.sqlite3")
        passe: int | None = None
        ouvert = False
        try:
            passe, sorte = etat.passe_partagee(
                recette=self.recette.nom,
                empreinte=self.empreinte,
                texte_recette=self.texte_recette,
                chemin_recette=self.chemin_recette,
                moteur=self.moteur.description(),
                options={**self._options_gardees(), "pages_max": None, "partagee": True},
                quand=self._horodatage(),
                departs=[(d.url, d.type) for d in self.recette.depart if d.url is not None],
                ignores=self.recette.parametres_ignores,
                plafonds=self.recette.bornes.par_type,
            )
            if not (etat.passe(passe)["options"] or {}).get("partagee"):
                raise RefusParcours(
                    f"la passe {passe} de ce dossier a été lancée sans identités (`recolte lancer`) : une récolte "
                    "partagée ne la rejoint jamais (sa reprise remettrait en file les pages des identités) ; autre "
                    "dossier, ou la finir d'abord"
                )
            if etat.passe(passe)["empreinte"] != self.empreinte:
                raise RefusParcours(
                    f"la recette a changé depuis le début de la passe partagée {passe} : une récolte partagée garde "
                    "la même recette jusqu'au bout"
                )
            etat.noter_identite(passe, identite, self._horodatage())
            etat.rendre_de(passe, identite)
            rendues = etat.liberer_orphelines(
                passe, lambda nom: nom == identite or travailleur_vivant(self.dossier, nom)
            )
            if rendues:
                etat.evenement(passe, "orphelines", {"identite": identite, "rendues": rendues}, self._horodatage())
            reprise = sorte != "ouverte"
            self._preparer(etat, passe, reprise)
            if sorte == "finie":
                return self._finir_visite_partagee(etat, passe, "finie", None)
            refus = _refus_explicite_de(etat, passe)
            if refus is not None:  # une autre identité a reçu un refus explicite d'accès : plus aucune page
                self._ecran(f"Hôte arrêté pour la passe : {refus['detail']}. Aucune page de plus.")
                return self._finir_visite_partagee(etat, passe, "arretee", None, travail_fini=True)
            self._reservee = None if self._borne_partagee_atteinte() else etat.prochaine(passe, identite=identite)
            if self._reservee is None:
                statut = "limitee" if self._borne_partagee_atteinte() else self._file_vide()
                return self._finir_visite_partagee(etat, passe, statut, None)
            self._verifier_le_depart(reprise=reprise)  # robots.txt (cache du disque) avant que le navigateur ne s'ouvre
            self._ouvrir_memoire()  # chaque visite, dans son processus, a son écrivain et sa passe de la mémoire
            self._brancher_memoire()
            ouvert = True
            self._ouvrir_le_moteur()
            self._annoncer(etat, passe, reprise)
            statut, arret = self._boucle_gardee()
            return self._finir_visite_partagee(etat, passe, statut, arret)
        finally:
            try:
                if passe is not None:
                    etat.rendre_de(passe, identite)  # rien ne reste tenu par une visite finie (ou coupée)
                self._reservee = None
                self._fermer_memoire()
                if ouvert:
                    self.moteur.fermer()
            finally:
                etat.fermer()
                travail.close()

    def ouvrir_passe_partagee(
        self, identites: Mapping[str, str | None], politique: Mapping[str, Any] | None = None
    ) -> Verrou:
        """Lancement d'une récolte partagée (`recolte lancer --identites`), sans aucune requête : les refus de `lancer`,
        puis une passe neuve (ses départs en file, ses identités notées avec leur proxy masqué). Rend le verrou de la
        récolte, PRIS : aucun autre lancement, seul ou partagé, tant que les identités travaillent. Chaque visite lit
        robots.txt et passe la porte d'entrée elle-même."""
        self._controles()
        self._refuser_sitemap_partage()
        self._refuser_proxy_robots_du_partage(identites.values(), politique)
        self._verifier_le_depart()  # robots.txt lu UNE fois ici (cache disque) : les visites le reprennent
        verrou = Verrou(self.dossier / "verrou")
        verrou.prendre()
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            derniere = self._refus_lancer(etat)
            if self.options.tout_refaire and derniere:
                if derniere["statut"] in PASSES_NON_FINIES:
                    etat.terminer_passe(derniere["numero"], "abandonnee", derniere["arret"], self._horodatage())
                etat.effacer_enregistrements()
            passe = etat.ouvrir_passe(
                self.recette.nom,
                self.empreinte,
                self.texte_recette,
                self.chemin_recette,
                self.moteur.description(),
                {**self._options_gardees(), "pages_max": None, "partagee": True},
                self._horodatage(),
            )
            etat.empiler(
                passe,
                [(d.url, d.type) for d in self.recette.depart if d.url is not None],
                self.recette.parametres_ignores,
                self.recette.bornes.par_type,
            )
            etat.enregistrer_identites(passe, identites, self._horodatage())
            if politique is not None:
                etat.noter_politique(passe, politique)  # budget et seuil du renouvellement : la reprise les retrouve
            self._evenement(etat, passe, "debut", {"moteur": "navigateur", "identites": list(identites)})
            self._noter_robots_du_lancement(etat, passe)
        except BaseException:
            verrou.liberer()
            raise
        finally:
            etat.fermer()
        return verrou

    def reprendre_passe_partagee(
        self, identites: Mapping[str, str | None], politique: Mapping[str, Any] | None = None
    ) -> Verrou:
        """Reprise d'une récolte partagée (`recolte reprendre`) : verrou de la récolte pris ; refus si une identité de
        la passe travaille encore (son verrou de travail est tenu : un processus resté en vie après une coupure) ; sinon
        les pages « en cours » d'une coupure reviennent toutes en file, la passe est remise en cours et les nouvelles
        identités sont notées. Rend le verrou, PRIS."""
        from ..gestionnaire import travailleur_vivant  # le gestionnaire importe ce module

        self._refuser_proxy_robots_du_partage(identites.values(), politique)
        self._verifier_le_depart(reprise=True)  # robots.txt lu une fois ici (cache) : les visites le reprennent
        verrou = Verrou(self.dossier / "verrou")
        verrou.prendre()
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            passe = etat.derniere_passe()
            if passe is None or not (passe["options"] or {}).get("partagee"):
                raise RefusParcours("la dernière passe de cette récolte n'est pas partagée entre identités")
            if passe["statut"] not in PASSES_NON_FINIES:
                raise RefusParcours(f"la passe {passe['numero']} est {passe['statut']} : rien à reprendre")
            if passe["empreinte"] != self.empreinte:
                raise RefusParcours(
                    f"la recette a changé depuis le début de la passe partagée {passe['numero']} : une récolte "
                    "partagée garde la même recette jusqu'au bout"
                )
            noms = {i["nom"] for i in etat.identites(passe["numero"])} | set(
                etat.en_cours_par_identite(passe["numero"])
            )
            vivantes = sorted(nom for nom in noms if travailleur_vivant(self.dossier, nom))
            if vivantes:
                raise RefusParcours(
                    f"l'identité {', '.join(vivantes)} travaille encore sur cette récolte (verrou de travail tenu) : "
                    "attendre la fin de son processus avant de reprendre"
                )
            remises = etat.reprendre_passe(passe["numero"])
            if list(self.options.hotes_en_plus) != list((passe["options"] or {}).get("hotes_en_plus", ())):
                etat.noter_options(
                    passe["numero"], {**passe["options"], "hotes_en_plus": list(self.options.hotes_en_plus)}
                )  # `--hote` de cette reprise : le périmètre de la passe s'élargit, et le reste
            etat.enregistrer_identites(passe["numero"], identites, self._horodatage())
            if politique is not None:
                etat.noter_politique(passe["numero"], politique)
            detail = {"pages_remises_en_file": remises, "identites": list(identites)}
            self._evenement(etat, passe["numero"], "reprise", detail)
            self._noter_robots_du_lancement(etat, passe["numero"])
        except BaseException:
            verrou.liberer()
            raise
        finally:
            etat.fermer()
        return verrou

    # ── Renouvellement des identités tombées (`gestionnaire.Renouveleur`) ─
    def _passe_partagee(self, etat: Etat) -> int:
        passe = etat.derniere_passe()
        assert passe is not None
        return passe["numero"]

    def passe_finie(self) -> bool:
        """La récolte partagée est-elle déjà finie (terminée, ou limite de la recette atteinte) ? Une identité qui tombe
        alors n'a pas à être remplacée."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            passe = etat.derniere_passe()
            return passe is not None and passe["statut"] in ("terminee", "limitee")
        finally:
            etat.fermer()

    def refus_explicite(self) -> dict[str, Any] | None:
        """Le refus explicite d'accès (`gardes`) reçu dans la dernière passe, tel que noté à l'arrêt, ou None. Après
        lui, aucune identité neuve pour cet hôte dans la passe (`gestionnaire.Renouveleur`) et plus aucune visite."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            passe = etat.derniere_passe()
            return None if passe is None else _refus_explicite_de(etat, passe["numero"])
        finally:
            etat.fermer()

    def noms_identites(self) -> list[str]:
        """Toutes les identités de la récolte, tombées comprises : leurs noms et leurs proxys ne resservent pas."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            return [i["nom"] for i in etat.identites(self._passe_partagee(etat))]
        finally:
            etat.fermer()

    def nb_renouvellements(self) -> int:
        """Le budget déjà consommé : les identités neuves créées dans cette récolte, avant et après une reprise."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            return sum(1 for e in etat.evenements(self._passe_partagee(etat)) if e["genre"] == "renouvellement")
        finally:
            etat.fermer()

    def identites_remplacees(self) -> set[str]:
        """Les identités tombées qui ont déjà leur remplaçante (événements `renouvellement` de la passe)."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            evenements = etat.evenements(self._passe_partagee(etat))
            return {e["detail"]["ancienne"] for e in evenements if e["genre"] == "renouvellement"}
        finally:
            etat.fermer()

    def noter_renouvellement(self, ancienne: str, fin: str, neuve: str, proxy: str | None) -> None:
        """Note dans l'état de la passe l'identité neuve et le remplacement, en un seul geste."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            etat.noter_renouvellement(self._passe_partagee(etat), ancienne, fin, neuve, proxy, self._horodatage())
        finally:
            etat.fermer()

    def noter_renouvellement_refuse(self, ancienne: str, fin: str, motif: str) -> None:
        """Une identité tombée n'est pas remplacée : l'événement garde le motif (budget épuisé, plus de proxy…)."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            detail = {"ancienne": ancienne, "fin": fin, "motif": motif}
            etat.evenement(self._passe_partagee(etat), "renouvellement_refuse", detail, self._horodatage())
        finally:
            etat.fermer()

    def cloturer_partage(self, fins: Mapping[str, str], motif_renouvellement: str | None = None) -> Bilan:
        """Après la dernière identité (`recolte lancer --identites`, `reprendre`) : les pages encore tenues reviennent
        en file, la passe est notée (terminée ; `arretee` si toutes les identités sont tombées, bannies ou retirées,
        avec le motif du renouvellement qui n'a pas eu lieu ; `interrompue` sinon), puis les exports et `resume.json`
        sont écrits, comme à la fin d'une passe seule. Aucune requête."""
        from ..gestionnaire import travailleur_vivant  # le gestionnaire importe ce module

        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            passe = etat.derniere_passe()
            assert passe is not None
            numero = passe["numero"]
            etat.liberer_orphelines(numero, lambda nom: travailleur_vivant(self.dossier, nom))
            self._identite_partage = None
            self._cloture_partagee = True
            self._preparer(etat, numero, reprise=True)
            statut, arret = passe["statut"], passe["arret"]
            refus = _refus_explicite_de(etat, numero)
            if statut not in ("terminee", "limitee"):
                if etat.terminer_si_finie(numero, self._horodatage()):
                    statut, arret = "terminee", None
                elif refus is not None:  # l'hôte a refusé l'accès : la passe s'est arrêtée là, pour tous
                    statut, arret = "arretee", refus
                    etat.terminer_passe(numero, statut, arret, self._horodatage())
                else:
                    tombees = bool(fins) and all(f in ("bannie", "retiree") for f in fins.values())
                    statut = "arretee" if tombees else "interrompue"
                    if statut == "arretee":
                        sorte = "bannies" if all(f == "bannie" for f in fins.values()) else "bannies ou retirées"
                        arret = {
                            "signe": "identites",
                            "detail": f"toutes les identités sont {sorte} ({', '.join(fins)})"
                            + (f" ; aucune identité neuve : {motif_renouvellement}" if motif_renouvellement else ""),
                            "adresse": "",
                            "statut": None,
                            "quand": self._horodatage(),
                        }
                    etat.terminer_passe(numero, statut, arret, self._horodatage())
                    if arret:
                        self._evenement(etat, numero, "arret", arret)
            for nom, fin in fins.items():
                self._ecran(f"Identité {nom} : {fin}")
            return self._conclure(etat, numero, statut, arret)
        finally:
            etat.fermer()
