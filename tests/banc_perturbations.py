"""Banc de perturbations (étape 6) : à partir des faux sites du banc des méthodes, des variantes qui cassent la recette
comme un vrai site le ferait un jour : classes renommées, champ déplacé, clé JSON changée, liste JSON déplacée, API
déplacée, pagination changée. Aucun réseau extérieur : le même serveur local change de visage entre deux récoltes.

Déroulé d'un scénario : la commande entière fabrique la recette et récolte le site tel quel (la vérité : ses lignes) ;
le site est perturbé ; la commande est relancée avec `reparer` ; ses lignes sont comparées à la vérité.
Les valeurs des perturbations sont cosmétiques : la vérité ne change pas.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from banc_methodes import FABRIQUES, Reseau, Serveur
from banc_recettes import DEMANDE, lignes_du_fichier

from wisp import cli
from wisp.boucle import Options, Services, lancer
from wisp.robots_lecteur import LecteurRobots

CHAMPS = ("titre", "prix", "ville", "lien")
METHODES = ("M1", "M2", "M4", "M5", "M6", "M9")

# Des noms de classe sans le moindre indice de sens (comme un CSS généré) : le repérage par le nom ne peut pas aider.
CLASSES = {"annonce": "bl-a1", "titre": "x1", "prix": "x2", "ville": "x3", "lien": "x4"}
CLES_JSON = {"titre": "intitule", "prix": "montant_eur", "ville": "localite", "lien": "url_fiche"}


def _cas_html(cas) -> bool:
    return cas.attendue in ("M5", "M6", "M9")


def _cas_json(cas) -> bool:
    return cas.attendue in ("M1", "M2", "M4")


def _transformer(cas, fonction: Callable[[str], str], *, types=("text/html",)):
    """Le cas dont chaque page (ou réponse) de type `types` est passée par `fonction`."""
    routes = {}
    for cle, route in cas.routes.items():
        if callable(route) or route[1] not in types:
            routes[cle] = route
        else:
            routes[cle] = (route[0], route[1], fonction(route[2]))
    return replace(cas, routes=routes)


# ── Les perturbations ───────────────────────────────────────────────────────────────────────────────


def _renommer_classes(cas, racine: str):
    def f(corps: str) -> str:
        def jeton(m: re.Match) -> str:
            return 'class="' + " ".join(CLASSES.get(c, c) for c in m.group(1).split()) + '"'

        return re.sub(r'class="([^"]*)"', jeton, corps)

    return _transformer(cas, f)


def _deplacer_ville(cas, racine: str):
    def f(corps: str) -> str:
        # Une carte : la ville quitte la fin de la carte pour un bloc d'en-tête, sous une autre balise.
        corps = re.sub(
            r'(<article class="annonce">)(.*?)<span class="ville">([^<]*)</span></article>',
            r'\1<div class="meta"><small class="loc">\3</small></div>\2</article>',
            corps,
            flags=re.S,
        )
        # Une fiche : le paragraphe « Ville : … » disparaît, la ville passe en pied de page.
        return re.sub(
            r'<p>Ville : <span class="ville">([^<]*)</span></p>(.*)</body>',
            r'\2<div class="infos"><em class="loc">\1</em></div></body>',
            corps,
            flags=re.S,
        )

    return _transformer(cas, f)


def _renommer_cles(cas, racine: str):
    def f(corps: str) -> str:
        for ancien, nouveau in CLES_JSON.items():
            corps = corps.replace(f'"{ancien}":', f'"{nouveau}":')
        return corps

    nouveau = _transformer(cas, f, types=("text/html", "application/json"))
    appels = [{**a, "corps_reponse": f(a.get("corps_reponse", "[]"))} for a in cas.appels_json]
    return replace(nouveau, appels_json=appels)


def _deplacer_liste_json(cas, racine: str):
    def f(corps: str) -> str:
        corps = corps.replace('{"props": {"annonces": ', '{"props": {"pageProps": {"items": ')
        corps = corps.replace("]}}</script>", "]}}}</script>") if "pageProps" in corps else corps
        return corps.replace('"itemListElement":', '"liste":')

    return _transformer(cas, f)


def _deplacer_api(cas, racine: str):
    routes = {}
    for (methode, chemin), route in cas.routes.items():
        if chemin in ("/api/annonces", "/v2/annonces"):
            routes[(methode, "/v3/catalogue")] = route
        else:
            routes[(methode, chemin)] = route
    appels = [
        {**a, "adresse": re.sub(r"/(?:api|v2)/annonces$", "/v3/catalogue", a["adresse"])} for a in cas.appels_json
    ]
    return replace(cas, routes=routes, appels_json=appels)


def _changer_pagination(cas, racine: str):
    def f(corps: str) -> str:
        corps = re.sub(
            r'<a rel="next" href="/annonces/(\d+)">Page suivante</a>',
            r'<a class="pg-n" href="/p/\1">Suivant ›</a>',
            corps,
        )
        return corps

    nouveau = _transformer(cas, f)
    routes = {}
    for (methode, chemin), route in nouveau.routes.items():
        routes[(methode, re.sub(r"^/annonces/(\d+)$", r"/p/\1", chemin))] = route
    return replace(nouveau, routes=routes)


# Des valeurs que le site n'a jamais montrées : la signature ne peut plus compter sur les valeurs d'avant.
VILLES_NEUVES = {"Lyon": "Annecy", "Nantes": "Brest", "Lille": "Tours", "Rennes": "Nîmes", "Dijon": "Metz"}


def _valeurs_neuves(corps: str) -> str:
    for ancienne, neuve in VILLES_NEUVES.items():
        corps = corps.replace(ancienne, neuve)
    return corps.replace("Maison ", "Villa ")


PRIX_EN_PLUS = 17_000


def _verite_neuve(lignes: list[dict]) -> list[dict]:
    return [
        {**ligne, "titre": ligne["titre"].replace("Maison ", "Villa "), "ville": VILLES_NEUVES[ligne["ville"]]}
        for ligne in lignes
    ]


def _et_valeurs_neuves(perturbation):
    def appliquer(cas, racine: str):
        nouveau = perturbation(cas, racine)
        nouveau = _transformer(nouveau, _valeurs_neuves, types=("text/html", "application/json"))
        appels = [{**a, "corps_reponse": _valeurs_neuves(a.get("corps_reponse", "[]"))} for a in nouveau.appels_json]
        return replace(nouveau, appels_json=appels)

    return appliquer


def _milliers(valeur: int) -> str:
    return f"{valeur:,}".replace(",", " ")


def _leurre_et_prix_neufs(cas, racine: str):
    """Le cas difficile : les prix changent, et un ancien prix barré, de même forme, passe juste avant le vrai."""

    def f(corps: str) -> str:
        def prix(m: re.Match) -> str:
            neuf = int(m.group(1).replace(" ", "")) + PRIX_EN_PLUS
            return f'<s class="x8">{_milliers(neuf + 30_000)} €</s><span class="prix">{_milliers(neuf)} €</span>'

        return re.sub(r'<span class="prix">([\d ]+) €</span>', prix, corps)

    return _et_valeurs_neuves(_renommer_classes)(_transformer(cas, f), racine)


def _verite_leurre(lignes: list[dict]) -> list[dict]:
    return [{**ligne, "prix": ligne["prix"] + PRIX_EN_PLUS} for ligne in _verite_neuve(lignes)]


def _supprimer_ville(cas, racine: str):
    def f(corps: str) -> str:
        # La fiche garde assez de texte pour ne pas passer pour une page vide (le moteur monterait alors au navigateur).
        corps = re.sub(
            r'<p>Ville : <span class="ville">[^<]*</span></p>',
            "<p>Cette annonce ne précise plus l'emplacement du bien : contactez l'agence pour le connaître.</p>",
            corps,
        )
        corps = re.sub(r'<span class="ville">[^<]*</span>', "", corps)
        return re.sub(r'"ville": "[^"]*", ', "", corps)

    nouveau = _transformer(cas, f, types=("text/html", "application/json"))
    appels = [{**a, "corps_reponse": f(a.get("corps_reponse", "[]"))} for a in cas.appels_json]
    return replace(nouveau, appels_json=appels)


@dataclass(frozen=True)
class Perturbation:
    nom: str
    touches: tuple[str, ...]  # les champs que la perturbation prive de leur lecture (déclarés, pas mesurés)
    applicable: Callable
    appliquer: Callable
    verite: Callable = lambda lignes: lignes  # la vérité attendue après la perturbation (ses valeurs peuvent changer)
    absents: tuple[str, ...] = ()  # les champs que le site ne porte plus : rien ne doit y être écrit


PERTURBATIONS = [
    Perturbation("classes_renommees", CHAMPS, _cas_html, _renommer_classes),
    Perturbation("champ_deplace", ("ville",), _cas_html, _deplacer_ville),
    Perturbation("cle_json_changee", CHAMPS, _cas_json, _renommer_cles),
    Perturbation("liste_json_deplacee", CHAMPS, lambda c: c.attendue == "M4", _deplacer_liste_json),
    Perturbation("api_deplacee", CHAMPS, lambda c: c.attendue in ("M1", "M2"), _deplacer_api),
    Perturbation(
        "pagination_changee",
        CHAMPS,
        lambda c: c.nom in ("html_ssr_3p", "liste_fiches_paginee"),
        _changer_pagination,
    ),
    Perturbation("classes_et_valeurs_neuves", CHAMPS, _cas_html, _et_valeurs_neuves(_renommer_classes), _verite_neuve),
    Perturbation("cles_et_valeurs_neuves", CHAMPS, _cas_json, _et_valeurs_neuves(_renommer_cles), _verite_neuve),
    Perturbation("leurre_et_prix_neufs", CHAMPS, _cas_html, _leurre_et_prix_neufs, _verite_leurre),
    Perturbation(
        "champ_supprime",
        (),
        lambda c: c.attendue in ("M1", "M2", "M4", "M5", "M6", "M9"),
        _supprimer_ville,
        absents=("ville",),
    ),
]


# ── Le banc ─────────────────────────────────────────────────────────────────────────────────────────


def cas_du_banc() -> list:
    """Les fabriques dont la méthode attendue est fabriquée en HTTP, sans les pièges (comme le banc de l'étape 3)."""
    sortie = []
    for fabrique in FABRIQUES:
        cas = fabrique("http://127.0.0.1:1")
        if cas.attendue in METHODES and not cas.nom.startswith("piege_"):
            sortie.append(fabrique)
    return sortie


def _services(serveur: Serveur, reseau: Reseau, cas):
    @contextlib.contextmanager
    def ouvrir():
        yield Services(
            http=reseau.http,
            acces=reseau.acces(),
            rendu=reseau.rendu if cas.avec_navigateur else None,
            observateur=reseau.observateur() if cas.avec_navigateur else None,
            lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
        )

    return ouvrir


def _recolter(recette: Path, sortie: Path, pages_max, tout_refaire: bool = False) -> int:
    ligne = ["recolte", "lancer", str(recette), "--sortie", str(sortie)]
    if pages_max:
        ligne += ["--pages-max", str(pages_max)]
    if tout_refaire:
        ligne += ["--tout-refaire"]
    return cli.executer(cli.construire_parser().parse_args(ligne), cli.charger())


def lancer_commande(serveur: Serveur, sortie: Path, *, reparer: bool) -> int:
    cas = serveur.cas
    reseau = Reseau(serveur)
    try:
        return lancer(
            DEMANDE,
            f"{serveur.racine}{cas.depart}",
            options=Options(sortie=sortie, nom="commande", reparer=reparer),
            permis=lambda _: True,
            ouvrir=_services(serveur, reseau, cas),
            recolter=_recolter,
        )
    finally:
        reseau.fermer()


def lignes_de(sortie: Path) -> list[dict]:
    passes = sorted(sortie.glob("passe-*/annonces.jsonl"))
    if not passes:
        return []
    # `_passe` (le numéro de la passe) change d'une récolte à l'autre ; seules les valeurs lues se comparent.
    return [{k: v for k, v in ligne.items() if k != "_passe"} for ligne in lignes_du_fichier(passes[-1])]


def jouer_site(fabrique, dossier: Path) -> dict:
    """Un site : la vérité (récolte normale), le témoin (rien ne change), puis chaque perturbation."""
    resultats: dict = {}
    with Serveur(fabrique) as serveur:
        cas = serveur.cas
        base = dossier / "base"
        code = lancer_commande(serveur, base, reparer=False)
        verite = lignes_de(base)
        resultats["site"] = cas
        resultats["verite"] = verite
        resultats["code_base"] = code
        resultats["scenarios"] = {}
        scenarios = [("temoin", None)] + [(p.nom, p) for p in PERTURBATIONS if p.applicable(cas)]
        for nom, perturbation in scenarios:
            copie = dossier / nom
            shutil.copytree(base, copie)
            passes_avant = len(list(copie.glob("passe-*")))
            serveur.cas = perturbation.appliquer(cas, serveur.racine) if perturbation else cas
            try:
                code = lancer_commande(serveur, copie, reparer=True)
            finally:
                serveur.cas = cas
            journal = copie / "reparations.json"
            resultats["scenarios"][nom] = {
                "perturbation": perturbation,
                "code": code,
                # Une commande arrêtée n'écrit aucune passe : rien n'est récolté, jamais les lignes de la vérité.
                "lignes": lignes_de(copie) if len(list(copie.glob("passe-*"))) > passes_avant else [],
                "reparations": json.loads(journal.read_text(encoding="utf-8")) if journal.is_file() else [],
                "versions": sorted(p.name for p in copie.glob("recette*.yaml")),
            }
    return resultats


def comparer(verite: list[dict], lignes: list[dict], champs=CHAMPS) -> dict:
    """Par champ : combien de valeurs écrites, combien sont justes (même lien, même valeur que la vérité)."""
    par_lien = {ligne["lien"]: ligne for ligne in verite}
    ecrites = dict.fromkeys(champs, 0)
    justes = dict.fromkeys(champs, 0)
    for ligne in lignes:
        lien = ligne.get("lien")
        attendu = par_lien.get(lien)
        for champ in champs:
            valeur = ligne.get(champ)
            if valeur in (None, "", []):
                continue
            ecrites[champ] += 1
            if attendu is not None and attendu.get(champ) == valeur:
                justes[champ] += 1
    return {"ecrites": ecrites, "justes": justes, "lignes": len(lignes), "attendues": len(verite)}
