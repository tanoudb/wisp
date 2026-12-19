"""La boucle de la passe : préparation et annonce de l'état, boucle des pages et prise de la page suivante
(file ou lot), Ctrl-C rendu à la file.
"""

from __future__ import annotations

from typing import Any

from ..etat import Etat, Page
from ..extraction import Signatures
from ..godmode import AVERTISSEMENT
from ..lecture import LECTURE_REDUITE, PlanDeLecture
from ..recettes import _est_local
from ..reglages import origine_seuils, seuils
from ..rythme import Cadence, rythme_de
from ..sentinelle import FENETRE, Sentinelle
from ._base import PAS_AFFICHAGE
from .options import SANS_ROBOTS, _adresse_du_depart, _origine
from .socle import Socle


class _Boucle(Socle):
    def _boucle_gardee(self) -> tuple[str, dict[str, Any] | None]:
        """La boucle ; un Ctrl-C rend la page en route à la file (« interrompue »)."""
        try:
            return self._boucle()
        except KeyboardInterrupt:
            if self._courante is not None:
                self._etat.rendre(self._courante)
                self._noter_rendue(self._courante, None)
            self._ecran("INTERROMPU : état gardé, la passe peut être reprise.")
            return "interrompue", None

    def _preparer(self, etat: Etat, passe: int, reprise: bool) -> None:
        """L'état de la boucle pour une passe, ou pour une visite d'une passe partagée. Aucune requête."""
        recette = self.recette
        partage = self._identite_partage
        self._debut = self._horloge()
        self._etat = etat
        self._passe = passe
        self._sentinelle = Sentinelle(recette.hotes, abandons_mous=not self.options.godmode)
        # Récolte partagée : la sentinelle d'une identité ne rejoue que ses propres pages (pas les échecs des autres).
        self._sentinelle.rejouer(etat.dernieres_lues(passe, FENETRE, identite=partage))
        self._cadence = Cadence(rythme_de(recette), self._alea, self._horloge, self._dormir, self._murale)
        self._signatures = Signatures(self.dossier / "signatures.json")
        self._plafonds = recette.bornes.par_type
        self._ignores = recette.parametres_ignores
        self._sans = set(self.options.sans)
        self._hotes = tuple(recette.hotes)
        # Multi-source : le budget de volume par hôte (partagé par les sources) et les sources candidates de la
        # commande multi-source (`Options.budget` / `sources_ordre` / `source_courante`). Sans budget : rien ne change.
        self._budget = self.options.budget
        self._sources_ordre = self.options.sources_ordre
        self._source_courante = self.options.source_courante
        # Récolte incrémentale : les pages lues par les passes d'avant (depuis le dernier --tout-refaire) ne sont
        # redemandées que si la recette le dit (`revisiter`). Aucune passe d'avant, ou --tout-refaire : tout est lu.
        self._base = etat.passe_de_base()
        self._incrementale = not self.options.tout_refaire and passe > self._base
        depart = etat.compteurs(passe)
        # La limite de pages compte depuis le début de CE lancement (reprise, visite d'une passe partagée).
        self._decalage = depart["lues"] if reprise or partage is not None else 0
        self._lues_debut, self._echecs_debut = (
            depart["lues"],
            depart["echecs"],
        )  # ce que CE lancement a lu (`lancement`)
        if partage is not None:
            a_moi = etat.pages_par_identite(passe).get(partage, {"lues": 0, "echecs": 0})
            self._lues_identite_debut = (a_moi["lues"], a_moi["echecs"])
        # La porte d'entrée : première page de la passe, ou de chaque lancement (`entree_a_chaque_lancement`), ou de
        # chaque visite d'une passe partagée (un navigateur relancé).
        self._premiere_page = (
            partage is not None
            or (not reprise and depart["lues"] == 0)
            or (reprise and self.options.entree_a_chaque_lancement)
        )
        self._porte: dict[str, Any] | None = None
        self._alerte_en_premiere = False  # la réponse examinée est celle de la première page de la passe
        # Repasser la porte en cours de passe (option `porte_entree.repassages_max`) : passages tracés, heure du
        # dernier passage franchi, rafale en cours (heure de son premier passage, nombre de défis).
        porte = recette.porte_entree
        self._repasser = porte is not None and porte.repassages_max > 0
        self._repassages: list[dict[str, Any]] = []
        self._dernier_passage = ""
        self._rafale: tuple[str, int] | None = None
        brancher = getattr(self.moteur, "brancher_debit", None)
        if brancher is not None:  # moteur `auto` : ses montées passent par le même état de débit par hôte
            brancher(self._cadence.debit, self._dormir)
        self._brancher_memoire()
        lecture = self.options.lecture
        if lecture is not None and self.recette.flanerie == "reduite":
            lecture = LECTURE_REDUITE  # demandé par la recette (défaut 11) ; sans lecture humaine, rien à réduire
        self._plan = PlanDeLecture(lecture, self._alea) if lecture is not None else None
        # Un site local (`127.0.0.1`, `localhost`, `*.localhost`, `*.test`) n'a personne pour le défendre : comme
        # `verifier_tls` faux et le rythme `libre` par défaut pour un hôte local, le moteur n'y joue aucun geste de
        # visiteur (`regler_sans_geste` : ni souris, ni défilement, ni pause) — il attend seulement le calme du
        # réseau (`_attendre_le_calme`), pour que les appels de la page arrivent. Mesuré le 16/12 : l'interaction
        # du moteur (`_interaction_post_chargement` 7,2 s, `_interaction_post_clic_navigation` 2,8 s, jusqu'à 15,6 s
        # sous 3 Chrome) faisait tout le temps du test des 15 pages / 3 Chrome. Sur un hôte qui n'est pas local,
        # elle reste entière.
        if all(_est_local(h) for h in recette.hotes):
            regler_sans_geste = getattr(self.moteur, "regler_sans_geste", None)
            if regler_sans_geste is not None:
                regler_sans_geste(True)
        self._largeur = self._largeur_voulue()
        self._liste, self._feuilles, self._relectures, self._pause_totale = None, [], [], 0.0
        # Une visite qui reprend la passe entre par la dernière liste lue, puis y revient.
        self._entree_par_la_liste = self._plan is not None and reprise
        if self._entree_par_la_liste:
            self._liste = self._derniere_liste(etat, passe)
        if self._repasser and partage is None:
            self._relire_les_passages(etat, passe)
        elif self._repasser:
            # Récolte partagée : chaque identité a son propre laissez-passer ; les repassages se comptent par visite,
            # depuis son début (les événements de la passe sont ceux de toutes les identités).
            self._dernier_passage = self._horodatage()

    def _annoncer(self, etat: Etat, passe: int, reprise: bool) -> None:
        recette = self.recette
        moteur = self.moteur.description()["nom"]
        autorisation = recette.autorisation or (
            "aucune (godmode : limites techniques levées, pas le droit)"
            if self.options.godmode
            else "aucune (hôtes locaux)"
        )
        self._ecran(f"Recette {recette.nom} · moteur {moteur} · autorisation : {autorisation}")
        self._ecran(f"Seuils : {seuils()} ({origine_seuils()})")
        if self.options.godmode:
            self._ecran(AVERTISSEMENT)
        if self.options.ignorer_robots:
            agent = recette.robots.agent
            for depart in recette.depart:
                self._robots_resume[_origine(_adresse_du_depart(depart))] = {
                    "respecte": False,
                    "agent": agent,
                    "ignore_par": SANS_ROBOTS,
                }
            self._ecran("robots.txt ignoré (sans `--robots`) : ni pages interdites ni Crawl-delay.")
        else:
            for depart in recette.depart:
                self._robots_de(_adresse_du_depart(depart))
            for resume in self._robots_resume.values():
                regles = {
                    "absent": "aucune règle (tout est permis)",
                    "lu": f"lu, groupe {resume['groupe'] or 'aucun'} (le reste est permis)",
                    "inaccessible": "inaccessible (rien n'est permis)",
                    "non lu": "non lu, page de vérification (rien n'est permis)",
                }[resume["etat"]]
                lu = (
                    f"lu le {resume['lu_le']}"
                    if resume["lecture"] == "réseau"
                    else f"cache de {resume['age_s'] // 60} min"
                )
                self._ecran(
                    f"robots.txt : {resume['adresse']} → {resume['statut']}, {regles} ({lu}, {resume['sortie']})"
                )
        self._noter_sortie_robots()
        if self._identite_partage is None:
            etat.enregistrer_robots(passe, self._robots_resume)
        else:  # récolte partagée : la lecture du lancement (réseau) reste ; la visite n'ajoute que ce qui manque
            etat.enregistrer_robots(passe, {**self._robots_resume, **(etat.passe(passe)["robots"] or {})})
        self._ecran(f"{'Reprise de la passe' if reprise else 'Passe'} {passe} · état : {etat.chemin}")

    def _boucle(self) -> tuple[str, dict[str, Any] | None]:
        try:
            return self._boucle_pages()
        finally:
            self._rendre_le_lot()  # quelle que soit la sortie (arrêt, limite, Ctrl-C) : rien ne reste « en cours »

    def _boucle_pages(self) -> tuple[str, dict[str, Any] | None]:
        etat = self._etat
        limite = self._pages_max()
        lues = self._lues_debut
        while True:
            alerte = self._controler_ressources()  # un refus reçu pendant la page, avant toute nouvelle navigation
            if alerte is not None:
                self._noter_alerte_identite(alerte)
                return "arretee", self._arret(alerte)
            if (limite is not None and lues >= limite) or self._borne_partagee_atteinte():
                return self._limite_atteinte(), None
            page = self._prendre(None if limite is None else limite - lues)
            if page is None:
                return self._file_vide(), None
            if not self._budget_permis():
                # Budget de volume par hôte : la source de cette passe est à son seuil (`choisir_source` avant la
                # page suivante) — la page revient en file, la passe s'arrête (« budget ») au lieu d'insister.
                etat.rendre(page)
                return "budget", self._arret_du_budget()
            self._restant = None if limite is None else limite - lues
            self._courante = page
            if self._entree_due(page, limite, lues):
                alerte, ajout = self._entrer_par_la_liste()
                lues += ajout
                if alerte is not None:
                    etat.rendre(page)  # rien n'a été demandé pour elle : elle reste à faire
                    self._noter_rendue(page, alerte)
                    self._courante = None
                    self._noter_alerte_identite(alerte)
                    return "arretee", self._arret(alerte)
            debut = self._horloge()
            alerte, lue = self._traiter(page)
            self._courante = None
            lues += lue
            if alerte is not None:
                if not lue:  # `_traiter` a rendu la page à la file : rien n'en a été lu
                    self._noter_rendue(page, alerte)
                self._noter_alerte_identite(alerte)
                return "arretee", self._arret(alerte)
            if lue and self._plan is not None:
                alerte, ajout = self._apres_la_page(page, debut, lues, limite)
                lues += ajout
                if alerte is not None:
                    self._noter_alerte_identite(alerte)
                    return "arretee", self._arret(alerte)
            if lue and lues % PAS_AFFICHAGE == 0:
                self._progression(lues)

    # ── Récolte partagée entre identités (étape 4.2) ────────────────────
    def _prendre(self, restant: int | None = None) -> Page | None:
        """La page suivante : celle prise avant d'ouvrir le navigateur (récolte partagée), sinon la file. Dans une
        récolte partagée, la page est prise au nom de l'identité : aucune autre ne peut la prendre. `restant` : pages
        encore permises par la limite (None : sans limite), pour ne pas en prendre plus que la visite n'en lira."""
        if self._reservee is not None:
            page, self._reservee = self._reservee, None
            return page
        if self._largeur > 1:
            self._remplir_lot(
                restant
            )  # fenêtre glissante : complétée à chaque page prise, pas seulement quand elle est vide
        if self._lot:
            return self._prochaine_du_lot()
        if self._largeur > 1:
            return None  # la file est vide
        return self._etat.prochaine(self._passe, identite=self._identite_partage)
