"""État d'une récolte : une base SQLite par recette (`outputs/recoltes/<nom>/etat.sqlite3`).

C'est la vérité de la récolte : passes, file de pages, enregistrements, événements. Une page lue = une
transaction (page faite, enregistrements et liens neufs écrits ensemble, ou rien). La file est la table `pages` :
profondeur d'abord (la dernière page empilée sort la première ; les enfants d'une page sont empilés dans l'ordre
inverse pour que le premier sorte en premier). Base à part : aucune migration de la base du labo.

Plusieurs identités (étape 4.2, `gestionnaire.py`) : la file est partagée. `prochaine(passe, identite=…)` prend la page
et note son porteur (colonne `pages.identite`) dans la même transaction : une adresse n'est prise que par une identité
à la fois, même entre processus (`BEGIN IMMEDIATE`, délai d'attente explicite). Une identité qui tombe rend ses seules
pages (`rendre_de`) ; une identité morte (processus tué) laisse les siennes en cours, rendues dès que son verrou de
travail est libre (`liberer_orphelines`). Une page faite garde le nom de l'identité qui l'a lue. Une passe partagée
n'est finie que sans page à faire ni en cours (`terminer_si_finie`). Tables `identites` et `visites_identites` : les
identités de la récolte et leurs visites.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from .recettes import Enregistrement

_PORTS_PAR_DEFAUT = {"http": 80, "https": 443}


def canonique(adresse: str, ignores: Iterable[str] = ()) -> str:
    """Adresse canonique : schéma et hôte en minuscules, port par défaut et fragment retirés, paramètres
    ignorés retirés, autres paramètres triés. La casse du chemin est gardée."""
    morceaux = urlsplit(adresse.strip())
    schema = morceaux.scheme.lower()
    hote = (morceaux.hostname or "").lower()
    if ":" in hote:
        hote = f"[{hote}]"
    port = morceaux.port
    if port is not None and port != _PORTS_PAR_DEFAUT.get(schema):
        hote = f"{hote}:{port}"
    ignores = set(ignores)
    parametres = sorted((n, v) for n, v in parse_qsl(morceaux.query, keep_blank_values=True) if n not in ignores)
    requete = f"?{urlencode(parametres)}" if parametres else ""
    return f"{schema}://{hote}{morceaux.path or '/'}{requete}"


@dataclass(frozen=True)
class Page:
    id: int
    passe: int
    adresse: str  # celle qu'on demande : la première forme rencontrée
    type: str
    canon: str
    lastmod: str | None = None  # la date de modification que le sitemap donnait pour cette adresse
    depuis_lastmod: bool = False  # vrai : inchangée depuis la dernière lecture, cette adresse n'est pas relue
    donnee: bool = False  # donnée par le lien propre d'un élément de la liste : lue même hors du motif de son type
    profondeur: int = 0  # sauts depuis une page de `depart` (0) : borne `bornes.profondeur`


@dataclass(frozen=True)
class Empilement:
    neufs: int
    deja_vus: int
    exclus: int  # refusés par un plafond de type


_SCHEMA = """
CREATE TABLE IF NOT EXISTS passes (
    numero INTEGER PRIMARY KEY,
    debut TEXT NOT NULL, fin TEXT,
    statut TEXT NOT NULL,
    recette TEXT NOT NULL, empreinte TEXT NOT NULL, texte_recette TEXT NOT NULL, chemin_recette TEXT NOT NULL,
    moteur TEXT NOT NULL, options TEXT NOT NULL, arret TEXT, robots TEXT
);
CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY,
    passe INTEGER NOT NULL REFERENCES passes(numero),
    adresse TEXT NOT NULL, canon TEXT NOT NULL, type TEXT NOT NULL,
    etat TEXT NOT NULL, seq INTEGER NOT NULL,
    statut INTEGER, decision TEXT,
    duree_chargement_ms REAL, duree_totale_ms REAL,
    lu_le TEXT, rang_lecture INTEGER,
    enregistrements INTEGER NOT NULL DEFAULT 0, liens_neufs INTEGER NOT NULL DEFAULT 0,
    liens_hors_site INTEGER NOT NULL DEFAULT 0, liens_exclus INTEGER NOT NULL DEFAULT 0,
    relocalisations INTEGER NOT NULL DEFAULT 0,
    lastmod TEXT, depuis_lastmod INTEGER NOT NULL DEFAULT 0, donnee INTEGER NOT NULL DEFAULT 0,
    profondeur INTEGER NOT NULL DEFAULT 0,
    etag TEXT, last_modified TEXT, octets INTEGER,
    UNIQUE (passe, canon)
);
CREATE INDEX IF NOT EXISTS pages_file ON pages (passe, etat, seq);
CREATE TABLE IF NOT EXISTS enregistrements (
    id INTEGER PRIMARY KEY,
    collection TEXT NOT NULL, cle TEXT NOT NULL,
    donnees TEXT NOT NULL, empreinte TEXT NOT NULL, page TEXT NOT NULL, relocalises TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'dom', types TEXT, vides TEXT,
    premiere_passe INTEGER NOT NULL, derniere_passe INTEGER NOT NULL, vu_le TEXT NOT NULL,
    UNIQUE (collection, cle)
);
CREATE TABLE IF NOT EXISTS liens_pages (
    canon TEXT PRIMARY KEY, liens TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS changements (
    passe INTEGER NOT NULL, collection TEXT NOT NULL, cle TEXT NOT NULL,
    avant TEXT NOT NULL, empreinte_avant TEXT NOT NULL,
    PRIMARY KEY (passe, collection, cle)
);
CREATE TABLE IF NOT EXISTS evenements (
    id INTEGER PRIMARY KEY, passe INTEGER NOT NULL, quand TEXT NOT NULL, genre TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alertes_lecture (
    passe INTEGER NOT NULL, type_page TEXT NOT NULL, champ TEXT NOT NULL, gabarit TEXT NOT NULL,
    nb INTEGER NOT NULL, exemple_adresse TEXT NOT NULL, exemple_message TEXT NOT NULL,
    PRIMARY KEY (passe, type_page, champ, gabarit)
);
CREATE TABLE IF NOT EXISTS hors_site_hotes (
    passe INTEGER NOT NULL, hote TEXT NOT NULL, nb INTEGER NOT NULL,
    PRIMARY KEY (passe, hote)
);
CREATE TABLE IF NOT EXISTS identites (
    passe INTEGER NOT NULL, nom TEXT NOT NULL, ajoutee_le TEXT NOT NULL, proxy TEXT,
    PRIMARY KEY (passe, nom)
);
CREATE TABLE IF NOT EXISTS visites_identites (
    id INTEGER PRIMARY KEY, passe INTEGER NOT NULL, identite TEXT NOT NULL,
    debut TEXT NOT NULL, fin TEXT NOT NULL, pages INTEGER NOT NULL, statut TEXT NOT NULL, arret TEXT
);
"""
# Délai d'attente d'un verrou de la base (ms) : plusieurs identités, donc plusieurs processus, écrivent la même base ;
# chacun attend son tour (les transactions durent quelques millisecondes) au lieu d'échouer après 5 s.
DELAI_VERROU_MS = 30_000

_JSON = ("moteur", "options", "arret", "robots")


_RE_CHAMP = re.compile(r"(?:champ|colonne) « ([^»]+) »")
_RE_VALEUR = re.compile(r"« [^»]* »")
AUTRES = "(autres)"


def _json(valeur: Any) -> str:
    return json.dumps(valeur, ensure_ascii=False)


class Etat:
    # Une passe garde au plus ce nombre de sortes d'alertes de lecture (plus une ligne « autres ») : la base ne
    # grossit pas avec le nombre de pages, ni avec les valeurs qui changent d'une page à l'autre.
    MAX_GROUPES_ALERTES = 200
    MAX_HOTES_ECARTES = 200  # idem pour les hôtes écartés (une page peut citer des milliers de sites)

    def __init__(self, chemin: Path) -> None:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        self.chemin = chemin
        # transactions écrites à la main ; délai d'attente explicite (plusieurs processus, étape 4.2)
        self._cx = sqlite3.connect(chemin, isolation_level=None, timeout=DELAI_VERROU_MS / 1000)
        self._cx.row_factory = sqlite3.Row
        self._profondeur = 0
        self._cx.execute(f"PRAGMA busy_timeout = {DELAI_VERROU_MS}")
        tables = {r[0] for r in self._cx.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if tables and "passes" not in tables:
            self._cx.close()
            raise ValueError(f"{chemin} n'est pas un état de récolte (table des passes absente)")
        self._passer_en_wal()
        self._cx.execute("PRAGMA synchronous = NORMAL")
        self._cx.executescript(_SCHEMA)
        self._migrer()

    def _passer_en_wal(self) -> None:
        """Journal WAL (gardé dans le fichier). Changer de journal n'attend pas le délai de SQLite : deux identités qui
        ouvrent ensemble une base neuve se gênent (« database is locked » tout de suite) ; on réessaie dans le délai."""
        limite = time.monotonic() + DELAI_VERROU_MS / 1000
        while True:
            try:
                if self._cx.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                    self._cx.execute("PRAGMA journal_mode = WAL")
                return
            except sqlite3.OperationalError as erreur:
                if "locked" not in str(erreur) or time.monotonic() >= limite:
                    raise
                time.sleep(0.02)

    def _migrer(self) -> None:
        """Une base écrite avant l'étape 4.2 n'a pas la colonne du porteur d'une page : elle la reçoit (vide)."""
        colonnes = {r["name"] for r in self._cx.execute("PRAGMA table_info(pages)")}
        if "identite" not in colonnes:
            with self.transaction():
                colonnes = {r["name"] for r in self._cx.execute("PRAGMA table_info(pages)")}  # un autre a pu le faire
                if "identite" not in colonnes:
                    self._cx.execute("ALTER TABLE pages ADD COLUMN identite TEXT")
        for colonne, definition in (
            ("lastmod", "TEXT"),
            ("depuis_lastmod", "INTEGER NOT NULL DEFAULT 0"),
            ("donnee", "INTEGER NOT NULL DEFAULT 0"),
            ("profondeur", "INTEGER NOT NULL DEFAULT 0"),  # écrite avant la borne de profondeur : toutes à 0
            ("etag", "TEXT"),
            ("last_modified", "TEXT"),
            ("octets", "INTEGER"),
        ):
            colonnes = {r["name"] for r in self._cx.execute("PRAGMA table_info(pages)")}
            if colonne not in colonnes:  # écrite avant le sitemap ou le cache : ni date de modification ni validateur
                with self.transaction():
                    colonnes = {r["name"] for r in self._cx.execute("PRAGMA table_info(pages)")}
                    if colonne not in colonnes:
                        self._cx.execute(f"ALTER TABLE pages ADD COLUMN {colonne} {definition}")
        colonnes = {r["name"] for r in self._cx.execute("PRAGMA table_info(enregistrements)")}
        if "source" not in colonnes:  # écrite avant `_source` : ces enregistrements ont été lus dans le DOM
            with self.transaction():
                colonnes = {r["name"] for r in self._cx.execute("PRAGMA table_info(enregistrements)")}
                if "source" not in colonnes:
                    self._cx.execute("ALTER TABLE enregistrements ADD COLUMN source TEXT NOT NULL DEFAULT 'dom'")
        if "types" not in colonnes:  # écrite avant les lignes à deux niveaux : types de page inconnus (ligne complète)
            with self.transaction():
                colonnes = {r["name"] for r in self._cx.execute("PRAGMA table_info(enregistrements)")}
                if "types" not in colonnes:
                    self._cx.execute("ALTER TABLE enregistrements ADD COLUMN types TEXT")
        if "vides" not in colonnes:  # écrite avant `_vide_dans_la_source` : aucun champ marqué vide dans la source
            with self.transaction():
                colonnes = {r["name"] for r in self._cx.execute("PRAGMA table_info(enregistrements)")}
                if "vides" not in colonnes:
                    self._cx.execute("ALTER TABLE enregistrements ADD COLUMN vides TEXT")

    def fermer(self) -> None:
        self._cx.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Une transaction ; imbriquée, elle se joint à celle qui est ouverte."""
        if self._profondeur == 0:
            self._cx.execute("BEGIN IMMEDIATE")
        self._profondeur += 1
        try:
            yield
        except BaseException:
            self._profondeur -= 1
            if self._profondeur == 0:
                self._cx.execute("ROLLBACK")
            raise
        self._profondeur -= 1
        if self._profondeur == 0:
            self._cx.execute("COMMIT")

    # ── Passes ──────────────────────────────────────────────────────────
    def ouvrir_passe(
        self,
        recette: str,
        empreinte: str,
        texte_recette: str,
        chemin_recette: str,
        moteur: Mapping[str, Any],
        options: Mapping[str, Any],
        quand: str,
    ) -> int:
        with self.transaction():
            numero = self._cx.execute("SELECT COALESCE(MAX(numero), 0) + 1 FROM passes").fetchone()[0]
            self._cx.execute(
                "INSERT INTO passes (numero, debut, statut, recette, empreinte, texte_recette, chemin_recette,"
                " moteur, options) VALUES (?, ?, 'en_cours', ?, ?, ?, ?, ?, ?)",
                (numero, quand, recette, empreinte, texte_recette, chemin_recette, _json(moteur), _json(options)),
            )
        return numero

    @staticmethod
    def _passe(ligne: sqlite3.Row | None) -> dict[str, Any] | None:
        if ligne is None:
            return None
        donnees = dict(ligne)
        for cle in _JSON:
            if donnees[cle] is not None:
                donnees[cle] = json.loads(donnees[cle])
        return donnees

    def passe(self, numero: int) -> dict[str, Any]:
        ligne = self._passe(self._cx.execute("SELECT * FROM passes WHERE numero = ?", (numero,)).fetchone())
        if ligne is None:
            raise KeyError(f"passe {numero} inconnue")
        return ligne

    def derniere_passe(self) -> dict[str, Any] | None:
        return self._passe(self._cx.execute("SELECT * FROM passes ORDER BY numero DESC LIMIT 1").fetchone())

    def terminer_passe(self, numero: int, statut: str, arret: Mapping[str, Any] | None, quand: str) -> None:
        with self.transaction():
            self._cx.execute(
                "UPDATE passes SET statut = ?, arret = ?, fin = ? WHERE numero = ?",
                (statut, None if arret is None else _json(arret), quand, numero),
            )

    def reprendre_passe(self, numero: int) -> int:
        """Remet la passe « en cours » et ses pages « en cours » (coupure) à faire. Rend leur nombre."""
        with self.transaction():
            remises = self._cx.execute(
                "UPDATE pages SET etat = 'a_faire' WHERE passe = ? AND etat = 'en_cours'", (numero,)
            ).rowcount
            self._cx.execute(
                "UPDATE passes SET statut = 'en_cours', arret = NULL, fin = NULL WHERE numero = ?", (numero,)
            )
        return remises

    def noter_options(self, numero: int, options: Mapping[str, Any]) -> None:
        """Remplace les options gardées d'une passe (une reprise qui élargit le périmètre : `--hote`)."""
        with self.transaction():
            self._cx.execute("UPDATE passes SET options = ? WHERE numero = ?", (_json(options), numero))

    def enregistrer_robots(self, numero: int, robots: Mapping[str, Any]) -> None:
        with self.transaction():
            self._cx.execute("UPDATE passes SET robots = ? WHERE numero = ?", (_json(robots), numero))

    def changer_recette(self, numero: int, empreinte: str, texte_recette: str) -> None:
        with self.transaction():
            self._cx.execute(
                "UPDATE passes SET empreinte = ?, texte_recette = ? WHERE numero = ?",
                (empreinte, texte_recette, numero),
            )

    def effacer_enregistrements(self) -> None:
        with self.transaction():
            self._cx.execute("DELETE FROM enregistrements")

    # ── File ────────────────────────────────────────────────────────────
    def empiler(
        self,
        passe: int,
        liens: Sequence[tuple[str, str]],
        ignores: Iterable[str] = (),
        plafonds: Mapping[str, int] | None = None,
        lastmods: Mapping[str, str | None] | None = None,
        depuis_lastmod: bool = False,
        profondeur: int = 0,
    ) -> Empilement:
        """Met en file les liens neufs (adresse, type), dans l'ordre : le premier sortira en premier.

        Un lien dont l'adresse canonique existe déjà dans la passe garde sa place. `plafonds` : nombre maximal
        de pages d'un type dans la passe ; au-delà, le lien est exclu. `lastmods` : adresse -> date de modification
        donnée par un sitemap, gardée avec la page ; `depuis_lastmod` : ces pages ne sont pas relues si leur date n'a
        pas changé (`lastmod_de_la_derniere_lecture`). `profondeur` : celle des pages mises en file (0 pour les départs,
        celle de la page lue + 1 pour ses liens).
        """
        ignores = list(ignores)
        neufs: list[tuple[str, str, str]] = []
        deja_vus = exclus = 0
        with self.transaction():
            par_type = dict(
                self._cx.execute("SELECT type, COUNT(*) FROM pages WHERE passe = ? GROUP BY type", (passe,))
            )
            vus: set[str] = set()
            for adresse, type_page in liens:
                canon = canonique(adresse, ignores)
                existe = (
                    canon in vus
                    or self._cx.execute("SELECT 1 FROM pages WHERE passe = ? AND canon = ?", (passe, canon)).fetchone()
                )
                if existe:
                    deja_vus += 1
                    continue
                if plafonds and type_page in plafonds and par_type.get(type_page, 0) >= plafonds[type_page]:
                    exclus += 1
                    continue
                vus.add(canon)
                par_type[type_page] = par_type.get(type_page, 0) + 1
                neufs.append((adresse.strip(), type_page, canon))
            seq = self._cx.execute("SELECT COALESCE(MAX(seq), 0) FROM pages WHERE passe = ?", (passe,)).fetchone()[0]
            for adresse, type_page, canon in reversed(neufs):  # le premier lien reçoit le plus grand rang
                seq += 1
                lastmod = lastmods.get(adresse) if lastmods else None
                self._cx.execute(
                    "INSERT INTO pages (passe, adresse, canon, type, etat, seq, lastmod, depuis_lastmod, profondeur)"
                    " VALUES (?, ?, ?, ?, 'a_faire', ?, ?, ?, ?)",
                    (
                        passe,
                        adresse,
                        canon,
                        type_page,
                        seq,
                        lastmod,
                        int(bool(depuis_lastmod and lastmods)),
                        profondeur,
                    ),
                )
        return Empilement(len(neufs), deja_vus, exclus)

    def marquer_donnees(self, passe: int, adresses: Iterable[str], ignores: Iterable[str] = ()) -> None:
        """Marque « donnée par la liste » les pages de ces adresses (mises en file par un lien propre à un élément)."""
        ignores = list(ignores)
        with self.transaction():
            for adresse in adresses:
                self._cx.execute(
                    "UPDATE pages SET donnee = 1 WHERE passe = ? AND canon = ?", (passe, canonique(adresse, ignores))
                )

    @staticmethod
    def _page(ligne: sqlite3.Row) -> Page:
        return Page(
            ligne["id"],
            ligne["passe"],
            ligne["adresse"],
            ligne["type"],
            ligne["canon"],
            ligne["lastmod"],
            bool(ligne["depuis_lastmod"]),
            bool(ligne["donnee"]),
            int(ligne["profondeur"]),
        )

    def prochaine(self, passe: int, identite: str | None = None) -> Page | None:
        """Dépile la page suivante (profondeur d'abord) et la marque « en cours ». `identite` : le porteur, noté dans la
        même transaction (file partagée, étape 4.2) ; aucune autre identité ne peut prendre cette page."""
        with self.transaction():
            ligne = self._cx.execute(
                "SELECT * FROM pages WHERE passe = ? AND etat = 'a_faire' ORDER BY seq DESC LIMIT 1", (passe,)
            ).fetchone()
            if ligne is None:
                return None
            self._cx.execute("UPDATE pages SET etat = 'en_cours', identite = ? WHERE id = ?", (identite, ligne["id"]))
        return self._page(ligne)

    def rendre(self, page: Page) -> None:
        """Remet une page « en cours » en file, à sa place, sans porteur."""
        with self.transaction():
            self._cx.execute(
                "UPDATE pages SET etat = 'a_faire', identite = NULL WHERE id = ? AND etat = 'en_cours'", (page.id,)
            )

    def rendre_de(self, passe: int, identite: str) -> int:
        """Remet en file les pages « en cours » que tient `identite` (elle tombe, ou reprend après une coupure), et
        seulement elles. Rend leur nombre."""
        with self.transaction():
            return self._cx.execute(
                "UPDATE pages SET etat = 'a_faire', identite = NULL"
                " WHERE passe = ? AND etat = 'en_cours' AND identite = ?",
                (passe, identite),
            ).rowcount

    def en_cours_par_identite(self, passe: int) -> dict[str, int]:
        """Pages « en cours » par porteur (les pages prises sans identité n'y sont pas)."""
        lignes = self._cx.execute(
            "SELECT identite, COUNT(*) FROM pages WHERE passe = ? AND etat = 'en_cours' AND identite IS NOT NULL"
            " GROUP BY identite ORDER BY identite",
            (passe,),
        )
        return dict(lignes)

    def liberer_orphelines(self, passe: int, vivante: Callable[[str], bool]) -> dict[str, int]:
        """Rend les pages « en cours » des identités qui ne travaillent plus (`vivante(nom)` faux : processus mort, son
        verrou de travail est libre). Les pages d'une identité vivante ne sont jamais touchées. Rend {nom: pages}."""
        rendues: dict[str, int] = {}
        for nom in self.en_cours_par_identite(passe):
            if not vivante(nom):
                n = self.rendre_de(passe, nom)
                if n:
                    rendues[nom] = n
        return rendues

    def pages_restantes(self, passe: int) -> tuple[int, int]:
        """(pages à faire, pages en cours) de la passe."""
        ligne = self._cx.execute(
            "SELECT COALESCE(SUM(etat = 'a_faire'), 0), COALESCE(SUM(etat = 'en_cours'), 0) FROM pages WHERE passe = ?",
            (passe,),
        ).fetchone()
        return int(ligne[0]), int(ligne[1])

    def terminer_si_finie(self, passe: int, quand: str) -> bool:
        """Passe partagée : la marque « terminee » si plus aucune page n'est à faire ni en cours (une page en cours peut
        encore échouer, revenir en file, ou mettre des liens neufs en file). Vrai pour la seule identité qui la
        termine ; faux si elle ne l'est pas, ou l'était déjà."""
        with self.transaction():
            if self.pages_restantes(passe) != (0, 0):
                return False
            return (
                self._cx.execute(
                    "UPDATE passes SET statut = 'terminee', arret = NULL, fin = ?"
                    " WHERE numero = ? AND statut != 'terminee'",
                    (quand, passe),
                ).rowcount
                == 1
            )

    def passe_partagee(
        self,
        *,
        recette: str,
        empreinte: str,
        texte_recette: str,
        chemin_recette: str,
        moteur: Mapping[str, Any],
        options: Mapping[str, Any],
        quand: str,
        departs: Sequence[tuple[str, str]],
        ignores: Iterable[str] = (),
        plafonds: Mapping[str, int] | None = None,
    ) -> tuple[int, str]:
        """La passe d'une récolte partagée par plusieurs identités, en une transaction : aucune passe → elle est ouverte
        et ses départs empilés (« ouverte ») ; la dernière n'est pas finie → elle est rejointe (« rejointe ») ; la
        dernière est terminée → « finie » : le travail est fait, aucune identité n'en rouvre une (une nouvelle passe,
        incrémentale, se lance explicitement). Deux identités qui démarrent ensemble n'ouvrent jamais deux passes."""
        with self.transaction():
            derniere = self.derniere_passe()
            if derniere is not None:
                return derniere["numero"], "finie" if derniere["statut"] == "terminee" else "rejointe"
            numero = self.ouvrir_passe(recette, empreinte, texte_recette, chemin_recette, moteur, options, quand)
            self.empiler(numero, departs, ignores, plafonds)
        return numero, "ouverte"

    def pages_par_identite(self, passe: int) -> dict[str, dict[str, int]]:
        """Pages lues (faites ou en échec) par chaque identité dans la passe, et leurs échecs."""
        lignes = self._cx.execute(
            "SELECT identite, COUNT(*) AS lues, COALESCE(SUM(etat = 'echec'), 0) AS echecs FROM pages"
            " WHERE passe = ? AND etat IN ('faite', 'echec') AND identite IS NOT NULL"
            " GROUP BY identite ORDER BY identite",
            (passe,),
        )
        return {r["identite"]: {"lues": r["lues"], "echecs": r["echecs"]} for r in lignes}

    # ── Identités de la récolte (étape 4.2) ─────────────────────────────
    def enregistrer_identites(self, passe: int, identites: Mapping[str, str | None], quand: str) -> None:
        """Note les identités qui travaillent sur la passe, avec leur proxy MASQUÉ (`ProxyIdentite.masque`) ou None.
        Une identité déjà notée garde sa date d'arrivée."""
        with self.transaction():
            for nom, proxy in identites.items():
                self._cx.execute(
                    "INSERT INTO identites (passe, nom, ajoutee_le, proxy) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT (passe, nom) DO UPDATE SET proxy = excluded.proxy",
                    (passe, nom, quand, proxy),
                )

    def noter_identite(self, passe: int, nom: str, quand: str) -> None:
        """Note une identité qui arrive sur la passe (sa première visite), sans toucher à ce qui est déjà noté (le
        proxy masqué écrit par le lancement)."""
        with self.transaction():
            self._cx.execute(
                "INSERT OR IGNORE INTO identites (passe, nom, ajoutee_le, proxy) VALUES (?, ?, ?, NULL)",
                (passe, nom, quand),
            )

    def noter_politique(self, passe: int, politique: Mapping[str, Any]) -> None:
        """Garde la politique de renouvellement (`gestionnaire.Politique.donnees`) dans les options de la passe : une
        reprise sans `--renouveler` retrouve le budget et le seuil du lancement ; avec, la nouvelle les remplace."""
        with self.transaction():
            ligne = self._cx.execute("SELECT options FROM passes WHERE numero = ?", (passe,)).fetchone()
            options = {**json.loads(ligne["options"]), "renouvellement": dict(politique)}
            self._cx.execute("UPDATE passes SET options = ? WHERE numero = ?", (_json(options), passe))

    def noter_renouvellement(
        self, passe: int, ancienne: str, fin: str, neuve: str, proxy: str | None, quand: str
    ) -> None:
        """Une identité neuve prend la place d'une tombée (bannie ou retirée) : la neuve entre dans la passe (avec son
        proxy masqué) ET l'événement `renouvellement` est écrit, dans une seule transaction. Le budget du renouvellement
        est le nombre de ces événements : coupé avant, rien n'est compté ; coupé après, la reprise trouve la neuve."""
        with self.transaction():
            self.enregistrer_identites(passe, {neuve: proxy}, quand)
            self.evenement(
                passe, "renouvellement", {"ancienne": ancienne, "fin": fin, "neuve": neuve, "proxy": proxy}, quand
            )

    def noter_visite(
        self,
        passe: int,
        identite: str,
        *,
        debut: str,
        fin: str,
        pages: int,
        statut: str,
        arret: Mapping[str, Any] | None,
    ) -> None:
        """Une visite d'une identité sur la passe partagée : début, fin, pages lues, statut, arrêt éventuel."""
        with self.transaction():
            self._cx.execute(
                "INSERT INTO visites_identites (passe, identite, debut, fin, pages, statut, arret)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (passe, identite, debut, fin, pages, statut, None if arret is None else _json(arret)),
            )

    def identites(self, passe: int) -> list[dict[str, Any]]:
        """Les identités de la passe (ordre d'arrivée) : nom, arrivée, proxy masqué, visites, dernière visite."""
        rendues = []
        for ligne in self._cx.execute("SELECT * FROM identites WHERE passe = ? ORDER BY ajoutee_le, nom", (passe,)):
            visites = self.visites_identite(passe, ligne["nom"])
            rendues.append(
                {
                    "nom": ligne["nom"],
                    "ajoutee_le": ligne["ajoutee_le"],
                    "proxy": ligne["proxy"],
                    "visites": len(visites),
                    "derniere_visite": visites[-1] if visites else None,
                }
            )
        return rendues

    def visites_identite(self, passe: int, identite: str) -> list[dict[str, Any]]:
        lignes = self._cx.execute(
            "SELECT * FROM visites_identites WHERE passe = ? AND identite = ? ORDER BY id", (passe, identite)
        )
        return [
            {
                "debut": r["debut"],
                "fin": r["fin"],
                "pages": r["pages"],
                "statut": r["statut"],
                "arret": None if r["arret"] is None else json.loads(r["arret"]),
            }
            for r in lignes
        ]

    def terminer_page(
        self,
        page: Page,
        *,
        etat: str,
        decision: str,
        quand: str,
        statut: int | None = None,
        duree_chargement_ms: float | None = None,
        duree_totale_ms: float | None = None,
        enregistrements: Sequence[Enregistrement] = (),
        liens: Sequence[tuple[str, str]] = (),
        ignores: Iterable[str] = (),
        plafonds: Mapping[str, int] | None = None,
        hors_site: int = 0,
        exclus: int = 0,
        etag: str | None = None,
        last_modified: str | None = None,
        octets: int | None = None,
        profondeur_max: int | None = None,
    ) -> Empilement:
        """Écrit en une transaction : l'état de la page, ses enregistrements et ses liens neufs. `etag`,
        `last_modified`, `octets` : les validateurs reçus et la taille de la lecture (cache, `validateurs`).
        `profondeur_max` (`bornes.profondeur`) : une page de cette profondeur ou plus est lue, mais ses liens ne
        sont pas mis en file."""
        with self.transaction():
            for e in enregistrements:
                self._ecrire_enregistrement(page, e, quand)
            if profondeur_max is not None and page.profondeur >= profondeur_max:
                empilement = Empilement(0, 0, 0)
            else:
                empilement = self.empiler(page.passe, liens, ignores, plafonds, profondeur=page.profondeur + 1)
            lue = etat in ("faite", "echec")
            rang = None
            if lue:
                rang = self._cx.execute(
                    "SELECT COALESCE(MAX(rang_lecture), 0) + 1 FROM pages WHERE passe = ?", (page.passe,)
                ).fetchone()[0]
            self._cx.execute(
                "UPDATE pages SET etat = ?, statut = ?, decision = ?, duree_chargement_ms = ?, duree_totale_ms = ?,"
                " lu_le = ?, rang_lecture = ?, enregistrements = ?, liens_neufs = ?, liens_hors_site = ?,"
                " liens_exclus = ?, relocalisations = ?, etag = ?, last_modified = ?, octets = ? WHERE id = ?",
                (
                    etat,
                    statut,
                    decision,
                    duree_chargement_ms,
                    duree_totale_ms,
                    quand if lue else None,
                    rang,
                    len(enregistrements),
                    empilement.neufs,
                    hors_site,
                    exclus + empilement.exclus,
                    sum(len(e.relocalises) for e in enregistrements),
                    etag,
                    last_modified,
                    octets,
                    page.id,
                ),
            )
        return empilement

    def _ecrire_enregistrement(self, page: Page, e: Enregistrement, quand: str) -> None:
        cle = _json(list(e.cle))
        ancien = self._cx.execute(
            "SELECT donnees, empreinte, types, vides FROM enregistrements WHERE collection = ? AND cle = ?",
            (e.collection, cle),
        ).fetchone()
        types = json.loads(ancien["types"] or "[]") if ancien is not None else []
        if page.type not in types:
            types.append(page.type)
        valeurs = e.donnees
        if e.fusion and ancien is not None:  # la fiche complète la liste (et inversement) : le vide n'efface rien
            lues = {k: v for k, v in e.donnees.items() if v not in (None, "", [])}
            valeurs = {**json.loads(ancien["donnees"]), **lues}
        vides = list(e.vides_source)
        if e.fusion and ancien is not None:  # les marques des deux lectures, moins les champs qu'une lecture a remplis
            avant = json.loads(ancien["vides"] or "[]")
            vides = [v for v in dict.fromkeys([*avant, *vides]) if valeurs.get(v) in (None, "", [])]
        else:
            vides = [v for v in vides if valeurs.get(v) in (None, "", [])]
        donnees = _json(valeurs)
        empreinte = hashlib.sha256(json.dumps(valeurs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if ancien is not None and ancien["empreinte"] != empreinte:  # le contenu a changé : on garde l'ancien
            self._cx.execute(
                "INSERT OR IGNORE INTO changements (passe, collection, cle, avant, empreinte_avant)"
                " VALUES (?, ?, ?, ?, ?)",
                (page.passe, e.collection, cle, ancien["donnees"], ancien["empreinte"]),
            )
        self._cx.execute(
            "INSERT INTO enregistrements (collection, cle, donnees, empreinte, page, relocalises, source, types, vides,"
            " premiere_passe, derniere_passe, vu_le) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (collection, cle) DO UPDATE SET donnees = excluded.donnees, empreinte = excluded.empreinte,"
            " page = excluded.page, relocalises = excluded.relocalises, source = excluded.source,"
            " types = excluded.types, vides = excluded.vides, derniere_passe = excluded.derniere_passe,"
            " vu_le = excluded.vu_le",
            (
                e.collection,
                cle,
                donnees,
                empreinte,
                page.adresse,
                _json(list(e.relocalises)),
                e.source,
                _json(types),
                _json(vides) if vides else None,
                page.passe,
                page.passe,
                quand,
            ),
        )

    # ── Lecture ─────────────────────────────────────────────────────────
    def pages(self, passe: int, etat: str) -> int:
        return self._cx.execute("SELECT COUNT(*) FROM pages WHERE passe = ? AND etat = ?", (passe, etat)).fetchone()[0]

    def lignes_pages(self, passe: int) -> list[dict[str, Any]]:
        """Le journal : une ligne par page lue, dans l'ordre de lecture."""
        lignes = self._cx.execute(
            "SELECT * FROM pages WHERE passe = ? AND rang_lecture IS NOT NULL ORDER BY rang_lecture", (passe,)
        )
        return [dict(ligne) for ligne in lignes]

    def dernieres_lues(self, passe: int, n: int, identite: str | None = None) -> list[dict[str, Any]]:
        """Les `n` dernières pages lues de la passe ; avec `identite`, celles de cette identité seulement (la sentinelle
        d'une identité ne compte pas les échecs des autres)."""
        filtre = " AND identite = ?" if identite is not None else ""
        lignes = self._cx.execute(
            "SELECT type, decision, statut, adresse FROM pages WHERE passe = ? AND rang_lecture IS NOT NULL"
            f"{filtre} ORDER BY rang_lecture DESC LIMIT ?",
            (passe, identite, n) if identite is not None else (passe, n),
        ).fetchall()
        return [dict(ligne) for ligne in reversed(lignes)]

    def compteurs(self, passe: int) -> dict[str, int]:
        """Les compteurs de la passe. `faites` : pages terminées qui ne sont pas un échec de lecture (contenu lu, ou
        fin déclarée par la recette dans `statuts_de_fin`) ; `echecs` : pages terminées sans contenu (statut >= 400 hors
        fin déclarée, `requis` absent, page vide, extraction cassée) ; `fins` : dont les fins déclarées, comptées dans
        `faites`. `lues` = `faites` + `echecs` : toute page terminée. `anormales` et `introuvables` détaillent les
        échecs par décision."""
        par_etat = dict(self._cx.execute("SELECT etat, COUNT(*) FROM pages WHERE passe = ? GROUP BY etat", (passe,)))
        par_decision = dict(
            self._cx.execute("SELECT decision, COUNT(*) FROM pages WHERE passe = ? GROUP BY decision", (passe,))
        )
        somme = self._cx.execute(
            "SELECT COALESCE(SUM(liens_hors_site), 0), COALESCE(SUM(liens_exclus), 0),"
            " COALESCE(SUM(relocalisations), 0) FROM pages WHERE passe = ?",
            (passe,),
        ).fetchone()
        # Une page terminée qui n'a rien rendu : elle n'est ni « faite » ni invisible, elle est un échec de lecture.
        sans_contenu = par_decision.get("introuvable", 0) + par_decision.get("anormale", 0)
        return {
            "faites": par_etat.get("faite", 0) - sans_contenu,
            "echecs": par_etat.get("echec", 0) + sans_contenu,
            "fins": par_decision.get("fin", 0),
            "interdites_robots": par_decision.get("interdite", 0),
            "anormales": par_decision.get("anormale", 0),
            "introuvables": par_decision.get("introuvable", 0),
            "hors_site": somme[0] + par_decision.get("hors_hotes", 0),
            "liens_exclus": somme[1],
            "relocalisations": somme[2],
            "evitees": par_etat.get("evitee", 0),
            "inchangees": par_decision.get("inchangee", 0),
            "a_faire": par_etat.get("a_faire", 0),
            "en_cours": par_etat.get("en_cours", 0),
            "lues": par_etat.get("faite", 0) + par_etat.get("echec", 0),
        }

    def echecs_lecture(self, passe: int) -> list[dict[str, Any]]:
        """Les pages de la passe qui n'ont rien rendu (une par ligne : adresse, type, statut, décision), dans l'ordre de
        lecture : celles que `compteurs` compte dans `echecs`. Une fin déclarée par la recette (`statuts_de_fin`,
        décision `fin`) n'en est pas une."""
        lignes = self._cx.execute(
            "SELECT adresse, type, statut, decision FROM pages WHERE passe = ?"
            " AND (etat = 'echec' OR COALESCE(decision, '') IN ('introuvable', 'anormale'))"
            " ORDER BY rang_lecture, id",
            (passe,),
        ).fetchall()
        return [dict(ligne) for ligne in lignes]

    def passe_de_base(self, jusqu_a: int | None = None) -> int:
        """La plus récente passe (au plus `jusqu_a`) lancée avec `--tout-refaire` (elle a effacé les
        enregistrements : les pages lues avant elle ne comptent plus), sinon la première."""
        for ligne in self._cx.execute(
            "SELECT numero, options FROM passes WHERE numero <= COALESCE(?, numero) ORDER BY numero DESC", (jusqu_a,)
        ):
            if json.loads(ligne["options"]).get("tout_refaire"):
                return ligne["numero"]
        return 1

    def derniere_lecture(self, canon: str, base: int, avant: int) -> str | None:
        """Heure de la dernière lecture réussie (page « faite », décision « ok ») de cette adresse dans les passes
        `base` à `avant - 1`, ou `None` si elle n'a jamais été lue ainsi."""
        return self._cx.execute(
            "SELECT MAX(lu_le) FROM pages WHERE canon = ? AND passe >= ? AND passe < ?"
            " AND etat = 'faite' AND decision = 'ok'",
            (canon, base, avant),
        ).fetchone()[0]

    def lastmod_de_la_derniere_lecture(self, canon: str, base: int, avant: int) -> tuple[bool, str | None]:
        """(lue, date) : l'adresse a-t-elle été lue avec succès dans les passes `base` à `avant - 1`, et la date de
        modification (sitemap) qu'elle avait à sa dernière lecture (`None` : sans date)."""
        ligne = self._cx.execute(
            "SELECT lastmod FROM pages WHERE canon = ? AND passe >= ? AND passe < ? AND etat = 'faite'"
            " AND decision = 'ok' ORDER BY passe DESC, rang_lecture DESC LIMIT 1",
            (canon, base, avant),
        ).fetchone()
        return (False, None) if ligne is None else (True, ligne["lastmod"])

    # ── Cache conditionnel (ETag, Last-Modified) ────────────────────────
    def garder_liens(self, canon: str, liens: Sequence[tuple[str, str]]) -> None:
        """Les liens (adresse, type) que la dernière lecture de cette page a trouvés : sans corps stocké, c'est ce qui
        permet de les suivre quand le serveur répond « inchangée » (304). Remplace ceux de la lecture d'avant."""
        with self.transaction():
            self._cx.execute(
                "INSERT INTO liens_pages (canon, liens) VALUES (?, ?)"
                " ON CONFLICT (canon) DO UPDATE SET liens = excluded.liens",
                (canon, _json([list(lien) for lien in liens])),
            )

    def liens_gardes(self, canon: str) -> list[tuple[str, str]] | None:
        """Les liens gardés de cette page, ou `None` si aucune lecture ne les a gardés."""
        ligne = self._cx.execute("SELECT liens FROM liens_pages WHERE canon = ?", (canon,)).fetchone()
        return None if ligne is None else [(a, t) for a, t in json.loads(ligne["liens"])]

    def validateurs(self, canon: str, base: int, avant: int) -> tuple[str | None, str | None, int | None] | None:
        """(ETag, Last-Modified, octets) de la dernière lecture réussie de cette adresse dans les passes `base` à
        `avant - 1` ; `None` si elle n'a jamais été lue, si le serveur n'a donné aucun validateur ce jour-là, ou si
        ses liens n'ont pas été gardés (il faut alors relire la page, pas la demander conditionnellement)."""
        ligne = self._cx.execute(
            "SELECT etag, last_modified, octets FROM pages WHERE canon = ? AND passe >= ? AND passe < ?"
            " AND etat = 'faite' AND decision = 'ok' ORDER BY passe DESC, rang_lecture DESC LIMIT 1",
            (canon, base, avant),
        ).fetchone()
        if ligne is None or (ligne["etag"] is None and ligne["last_modified"] is None):
            return None
        if self._cx.execute("SELECT 1 FROM liens_pages WHERE canon = ?", (canon,)).fetchone() is None:
            return None
        return ligne["etag"], ligne["last_modified"], ligne["octets"]

    def pages_non_modifiees(self, passe: int) -> tuple[int, int]:
        """(pages que le serveur a dites inchangées (304), octets évités : taille de leur dernière lecture)."""
        ligne = self._cx.execute(
            "SELECT COUNT(*), COALESCE(SUM(octets), 0) FROM pages WHERE passe = ? AND etat = 'faite' AND statut = 304",
            (passe,),
        ).fetchone()
        return int(ligne[0]), int(ligne[1])

    def pages_relues(self, passe: int, base: int) -> int:
        """Pages lues dans cette passe qui l'avaient déjà été (réussies) dans une passe de `base` à `passe - 1`."""
        return self._cx.execute(
            "SELECT COUNT(*) FROM pages p WHERE p.passe = ? AND p.etat IN ('faite', 'echec') AND EXISTS ("
            " SELECT 1 FROM pages q WHERE q.canon = p.canon AND q.passe >= ? AND q.passe < p.passe"
            " AND q.etat = 'faite' AND q.decision = 'ok')",
            (passe, base),
        ).fetchone()[0]

    def faites_par_type(self, passe: int) -> dict[str, int]:
        """Pages terminées avec leur contenu, par type (même compte que `compteurs()['faites']` : une page qui n'a rien
        rendu, décision `introuvable` ou `anormale`, n'y est pas)."""
        lignes = self._cx.execute(
            "SELECT type, COUNT(*) FROM pages WHERE passe = ? AND etat = 'faite'"
            " AND COALESCE(decision, '') NOT IN ('introuvable', 'anormale') GROUP BY type ORDER BY type",
            (passe,),
        )
        return dict(lignes)

    def adresses_lues(self, passe: int) -> list[str]:
        """Adresses des pages faites : ce que `noter_pages` compare aux pages attendues."""
        lignes = self._cx.execute(
            "SELECT adresse FROM pages WHERE passe = ? AND etat = 'faite' AND statut IN (200, 304)"
            " ORDER BY rang_lecture",
            (passe,),
        )
        return [r[0] for r in lignes]

    def adresses_couvertes(self, passe: int) -> list[str]:
        """Pages qu'on peut dire lues avec succès pour cette passe : celles qu'elle a lues (comme `adresses_lues`)
        et celles qu'elle a évitées parce qu'une passe précédente (depuis le dernier `--tout-refaire`) les avait
        déjà lues avec succès. Une page en échec, anormale, introuvable ou interdite n'y est jamais : elle n'est
        pas évitée, elle est redemandée. C'est ce que la notation compare aux pages attendues."""
        evitees = self._cx.execute(
            "SELECT adresse FROM pages WHERE passe = ? AND etat = 'evitee' ORDER BY id", (passe,)
        )
        return self.adresses_lues(passe) + [r[0] for r in evitees]

    def collections(self) -> list[str]:
        return [r[0] for r in self._cx.execute("SELECT DISTINCT collection FROM enregistrements ORDER BY collection")]

    def nb_enregistrements(self) -> dict[str, int]:
        lignes = self._cx.execute(
            "SELECT collection, COUNT(*) FROM enregistrements GROUP BY collection ORDER BY collection"
        )
        return dict(lignes)

    def enregistrements(self, collection: str | None = None) -> list[dict[str, Any]]:
        """Les enregistrements connus, dans l'ordre de première lecture, avec les clés `_page`, `_vu_le`, `_passe`,
        `_source` (`dom` ou `json` : où la page a été lue), `_relocalises` et `_vide_dans_la_source` s'il y en a eu."""
        requete = "SELECT * FROM enregistrements" + (" WHERE collection = ?" if collection else "") + " ORDER BY id"
        return [self._forme(ligne) for ligne in self._cx.execute(requete, (collection,) if collection else ())]

    def separer_en_attente(
        self, collection: str, requis: Sequence[str], passe: int, ignores: Iterable[str] = ()
    ) -> tuple[list[dict[str, Any]], set[str]]:
        """(lignes complètes, clés des lignes en attente) d'une collection lue à deux niveaux. Une ligne est en attente
        quand un type de page de `requis` ne l'a pas encore lue ET que sa page est encore à faire (ou en cours) : la
        borne est tombée avant elle, `reprendre` la finira. Une ligne dont la page a échoué, ou est interdite, n'attend
        plus rien : elle reste telle quelle (un défaut que le contrôle de qualité compte). La page d'une ligne est
        celle de sa clé quand celle-ci est une adresse ; sinon une page à faire d'un type manquant suffit."""
        en_file: dict[str, set[str]] = {}
        for ligne in self._cx.execute(
            "SELECT type, canon FROM pages WHERE passe = ? AND etat IN ('a_faire', 'en_cours')", (passe,)
        ):
            en_file.setdefault(ligne["type"], set()).add(ligne["canon"])
        complets: list[dict[str, Any]] = []
        attente: set[str] = set()
        for ligne in self._cx.execute("SELECT * FROM enregistrements WHERE collection = ? ORDER BY id", (collection,)):
            lus = json.loads(ligne["types"]) if ligne["types"] else None
            manquants = [] if lus is None else [t for t in requis if t not in lus]
            cle = json.loads(ligne["cle"])
            adresse = cle[0] if cle and isinstance(cle[0], str) and cle[0].startswith(("http://", "https://")) else None
            if adresse is not None:
                canon = canonique(adresse, ignores)
                en_attente = any(canon in en_file.get(t, ()) for t in manquants)
            else:
                en_attente = any(en_file.get(t) for t in manquants)
            if en_attente:
                attente.add(ligne["cle"])
            else:
                complets.append(self._forme(ligne))
        return complets, attente

    @staticmethod
    def _forme(ligne: sqlite3.Row) -> dict[str, Any]:
        donnees = json.loads(ligne["donnees"])
        donnees["_page"] = ligne["page"]
        donnees["_vu_le"] = ligne["vu_le"]
        donnees["_passe"] = ligne["derniere_passe"]
        donnees["_source"] = ligne["source"]
        relocalises = json.loads(ligne["relocalises"])
        if relocalises:
            donnees["_relocalises"] = relocalises
        vides = json.loads(ligne["vides"] or "[]")
        if vides:  # la source laisse ces champs vides (clé présente, valeur vide) : rien n'a été rempli
            donnees["_vide_dans_la_source"] = vides
        return donnees

    def nouveautes(self, passe: int, sauf: Collection[tuple[str, str]] = ()) -> list[dict[str, Any]]:
        """Les enregistrements apparus dans cette passe (`_changement` = « nouveau ») et ceux dont le contenu a
        changé depuis qu'on les connaît (« modifie », avec `_champs_modifies` : champ → ancienne valeur), dans
        l'ordre de première lecture. Chacun porte `_collection`. Un enregistrement n'est vu modifié que si sa page
        a été relue dans la passe. `sauf` : des (collection, clé) à ne pas rendre (les lignes en attente)."""
        lignes = self._cx.execute(
            "SELECT e.*, c.avant AS avant FROM enregistrements e"
            " LEFT JOIN changements c ON c.passe = ? AND c.collection = e.collection AND c.cle = e.cle"
            " WHERE e.premiere_passe = ? OR (e.premiere_passe < ? AND c.empreinte_avant IS NOT NULL"
            " AND c.empreinte_avant != e.empreinte) ORDER BY e.id",
            (passe, passe, passe),
        )
        rendues = []
        for ligne in lignes:
            if (ligne["collection"], ligne["cle"]) in sauf:
                continue
            rendu = {
                "_collection": ligne["collection"],
                "_changement": "nouveau" if ligne["premiere_passe"] == passe else "modifie",
            }
            donnees = self._forme(ligne)
            if ligne["avant"] is not None and rendu["_changement"] == "modifie":
                avant = json.loads(ligne["avant"])
                rendu["_champs_modifies"] = {
                    champ: avant.get(champ)
                    for champ in sorted(set(avant) | set(donnees))
                    if not champ.startswith("_") and avant.get(champ) != donnees.get(champ)
                }
            rendues.append({**rendu, **donnees})
        return rendues

    # ── Événements ──────────────────────────────────────────────────────
    def evenement(self, passe: int, genre: str, detail: Mapping[str, Any], quand: str) -> None:
        with self.transaction():
            self._cx.execute(
                "INSERT INTO evenements (passe, quand, genre, detail) VALUES (?, ?, ?, ?)",
                (passe, quand, genre, _json(detail)),
            )

    def evenements(self, passe: int) -> list[dict[str, Any]]:
        lignes = self._cx.execute("SELECT * FROM evenements WHERE passe = ? ORDER BY id", (passe,))
        return [{"quand": r["quand"], "genre": r["genre"], "detail": json.loads(r["detail"])} for r in lignes]

    # ── Alertes de lecture ──────────────────────────────────────────────
    def noter_alertes(self, passe: int, type_page: str, adresse: str, alertes: Iterable[str]) -> None:
        """Compte les alertes de lecture d'une page, regroupées par (type de page, champ, message sans valeurs)."""
        with self.transaction():
            for message in alertes:
                trouve = _RE_CHAMP.search(message)
                champ = trouve.group(1) if trouve else ""
                gabarit = _RE_VALEUR.sub("« … »", message)
                cle = (passe, type_page, champ, gabarit)
                existe = self._cx.execute(
                    "SELECT 1 FROM alertes_lecture WHERE passe = ? AND type_page = ? AND champ = ? AND gabarit = ?", cle
                ).fetchone()
                if not existe:
                    nb = self._cx.execute("SELECT COUNT(*) FROM alertes_lecture WHERE passe = ?", (passe,)).fetchone()[
                        0
                    ]
                    if nb >= self.MAX_GROUPES_ALERTES:  # trop de sortes : le reste va dans « autres »
                        cle = (passe, "", "", AUTRES)
                    self._cx.execute(
                        "INSERT OR IGNORE INTO alertes_lecture VALUES (?, ?, ?, ?, 0, ?, ?)", (*cle, adresse, message)
                    )
                self._cx.execute(
                    "UPDATE alertes_lecture SET nb = nb + 1 "
                    "WHERE passe = ? AND type_page = ? AND champ = ? AND gabarit = ?",
                    cle,
                )

    def noter_hors_site_hotes(self, passe: int, comptes: Mapping[str, int]) -> None:
        """Ajoute les liens (ou adresses de sitemap) écartés parce que leur hôte est hors périmètre, comptés par hôte.
        Au plus `MAX_HOTES_ECARTES` hôtes distincts par passe ; les suivants vont dans « (autres) »."""
        if not comptes:
            return
        with self.transaction():
            for hote, nb in comptes.items():
                existe = self._cx.execute(
                    "SELECT 1 FROM hors_site_hotes WHERE passe = ? AND hote = ?", (passe, hote)
                ).fetchone()
                if not existe:
                    distincts = self._cx.execute(
                        "SELECT COUNT(*) FROM hors_site_hotes WHERE passe = ?", (passe,)
                    ).fetchone()[0]
                    if distincts >= self.MAX_HOTES_ECARTES:
                        hote = AUTRES
                    self._cx.execute("INSERT OR IGNORE INTO hors_site_hotes VALUES (?, ?, 0)", (passe, hote))
                self._cx.execute(
                    "UPDATE hors_site_hotes SET nb = nb + ? WHERE passe = ? AND hote = ?", (nb, passe, hote)
                )

    def hors_site_par_hote(self, passe: int, combien: int = 5) -> dict[str, Any]:
        """Les liens écartés de la passe, par hôte : `{"total", "hotes": [{"hote", "nb"}] (les `combien` premiers),
        "autres"}` (`autres` : ce qui n'est pas dans les premiers)."""
        lignes = self._cx.execute(
            "SELECT hote, nb FROM hors_site_hotes WHERE passe = ? ORDER BY nb DESC, hote", (passe,)
        ).fetchall()
        premiers = [{"hote": h, "nb": n} for h, n in lignes if h != AUTRES][:combien]
        total = sum(n for _, n in lignes)
        return {"total": total, "hotes": premiers, "autres": total - sum(p["nb"] for p in premiers)}

    def alertes_lecture(self, passe: int, combien: int = 5) -> dict[str, Any]:
        """Total des alertes de lecture de la passe et les `combien` sortes les plus fréquentes."""
        total = self._cx.execute("SELECT COALESCE(SUM(nb), 0) FROM alertes_lecture WHERE passe = ?", (passe,))
        lignes = self._cx.execute(
            "SELECT * FROM alertes_lecture WHERE passe = ? AND gabarit != ? ORDER BY nb DESC, type_page, champ LIMIT ?",
            (passe, AUTRES, combien),
        )
        return {
            "total": total.fetchone()[0],
            "groupes": [
                {
                    "type": r["type_page"],
                    "champ": r["champ"],
                    "message": r["gabarit"],
                    "nb": r["nb"],
                    "exemple_adresse": r["exemple_adresse"],
                    "exemple_message": r["exemple_message"],
                }
                for r in lignes
            ],
        }
