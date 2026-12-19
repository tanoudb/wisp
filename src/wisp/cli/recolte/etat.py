"""`wisp recolte etat <nom>` : pages, enregistrements, alertes, arrêt, escalade et récolte partagée.

`donnees_etat` rend tout ce que la commande dit d'une récolte, en données (JSON avec `--json`, journal des pages
avec `--pages`) : compteurs, pages par type, incrémentale, cache, robots.txt (`_robots_de_la_passe`,
`_dire_robots`), arrêt, escalade (pages et lectures par cran), pauses humaines, identités et file
(`_etat_partage`). `--sante [FICHIER.json]` relit la santé de la veille (`veille.SanteVeille`, `sante.json` à côté
du journal, ou le fichier donné) et la dit sans la modifier (`_dire_sante`, clé `sante` avec `--json`) ; fichier
absent ou illisible : refus (`RefusParcours`, code 2). Sources : `wisp.etat`, `wisp.export`,
`wisp.gestionnaire`, `wisp.veille`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ... import gestionnaire
from ...etat import Etat
from ...hotes import lignes_hors_site
from ...identite import lire_etat
from ...parcours import (
    RefusParcours,
    Verrou,
    lignes_alertes,
    nettoyer,
    pages_faites,
)
from ...reglages import Reglages
from ...veille import FICHIER_SANTE, SanteIllisible, SanteVeille, charger_sante
from ..commun import OK
from ..options import (
    EPILOGUE,
    _ajouter_sortie,
    _formatter,
)
from .etat_de_passe import _passe_de


def _robots_de_la_passe(passe: dict[str, Any]) -> list[dict[str, Any]]:
    """Par origine : lu (date), pris dans le cache (âge) ou absent, et par quelle sortie (proxy robots ou direct)."""
    lignes = []
    for origine, r in (passe["robots"] or {}).items():
        if not r.get("respecte", True):
            lignes.append({"origine": origine, "etat": "ignoré (sans --robots)", **_lecture_robots(r)})
            continue
        lignes.append({"origine": origine, "etat": r.get("etat"), "statut": r.get("statut"), **_lecture_robots(r)})
    return lignes


def _lecture_robots(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r.get(k) for k in ("lecture", "lu_le", "age_s", "sortie")}


def donnees_etat(dossier: Path, passe: dict[str, Any], *, avec_pages: bool = False) -> dict[str, Any]:
    """Tout ce que `wisp recolte etat` dit d'une récolte, en données (`--json` l'écrit tel quel)."""
    etat = Etat(dossier / "etat.sqlite3")
    try:
        numero = passe["numero"]
        base = etat.passe_de_base(numero)
        donnees: dict[str, Any] = {
            "recette": passe["recette"],
            "dossier": str(dossier),
            "passe": numero,
            "statut": passe["statut"],
            "debut": passe["debut"],
            "fin": passe["fin"],
            "tourne": Verrou(dossier / "verrou").pris(),
            "moteur": (passe["moteur"] or {}).get("nom"),
            "defis": (passe["options"] or {}).get("defis"),
            "pages": etat.compteurs(numero),
            "pages_par_type": etat.faites_par_type(numero),
            "enregistrements": etat.nb_enregistrements(),
            "alertes_lecture": etat.alertes_lecture(numero),
            "hotes_en_plus": list((passe["options"] or {}).get("hotes_en_plus", ())),
            "hors_site_hotes": etat.hors_site_par_hote(numero),
            "robots": _robots_de_la_passe(passe),
            "arret": passe["arret"],
            "escalade": [e["detail"] for e in etat.evenements(numero) if e["genre"] == "escalade"],
            "pauses_humaines": [
                e["detail"]
                for e in etat.evenements(numero)
                if e["genre"] == "defi_attente_humaine" and e["detail"].get("phase") == "fin"
            ],
            "passe_de_base": base,
            "incrementale": None,
            "pages_par_niveau": None,
            "lectures_par_niveau": None,
        }
        # Moteur `auto` : les comptes par cran sont au compte rendu `resume.json` de la passe (écrit à sa fin).
        fichier_resume = dossier / f"passe-{numero:03d}" / "resume.json"
        if fichier_resume.is_file():
            escalade = json.loads(fichier_resume.read_text(encoding="utf-8")).get("escalade") or {}
            donnees["pages_par_niveau"] = escalade.get("pages_par_niveau")
            donnees["lectures_par_niveau"] = escalade.get("lectures_par_niveau")
        if numero > base and not (passe["options"] or {}).get("tout_refaire"):
            relues = etat.pages_relues(numero, base)
            lues = donnees["pages"]["lues"]
            donnees["incrementale"] = {
                "lues": lues,
                "relues": relues,
                "neuves": lues - relues,
                "evitees": donnees["pages"]["evitees"],
                "non_modifiees": etat.pages_non_modifiees(numero)[0],
                "octets_evites": etat.pages_non_modifiees(numero)[1],
            }
        if (passe["options"] or {}).get("partagee"):
            pages = etat.pages_par_identite(numero)
            tenues = etat.en_cours_par_identite(numero)
            a_faire, en_cours = etat.pages_restantes(numero)
            decrites = gestionnaire.decrire_identites(etat, numero, passe["options"])
            donnees["partage"] = {
                "file": {"a_faire": a_faire, "en_cours": en_cours},
                "identites": [
                    {
                        "nom": i["nom"],
                        "etat": (lire_etat(i["nom"]) or {}).get("etat", "inconnue"),
                        "lues": pages.get(i["nom"], {}).get("lues", 0),
                        "echecs": pages.get(i["nom"], {}).get("echecs", 0),
                        "en_cours": tenues.get(i["nom"], 0),
                        "visites": i["visites"],
                        "derniere_visite": i["derniere_visite"],
                        "proxy": i["proxy"],
                        "travaille": gestionnaire.travailleur_vivant(dossier, i["nom"]),
                        **{
                            cle: decrites["identites"][i["nom"]][cle]
                            for cle in ("usure", "origine", "remplace", "remplacee_par")
                        },
                    }
                    for i in etat.identites(numero)
                ],
                "renouvellement": decrites["renouvellement"],
            }
        if avec_pages:
            donnees["journal_pages"] = etat.lignes_pages(numero)
    finally:
        etat.fermer()
    return donnees


def _dire_robots(r: dict[str, Any]) -> str:
    """Une ligne : `lu le … (sortie)`, `cache de N min (sortie)`, `absent` ou `non lu` ; `ignoré` sans `--robots`."""
    if r["lecture"] is None:
        return str(r["etat"])  # passe d'avant le lecteur à part, ou robots ignoré sans lecture
    quand = f"lu le {r['lu_le']}" if r["lecture"] == "réseau" else f"cache de {(r['age_s'] or 0) // 60} min"
    etat = {
        "absent": "absent (tout est permis), ",
        "inaccessible": "inaccessible, ",
        "non lu": "non lu (page de vérification), ",
    }.get(str(r["etat"]), "")
    return f"{etat}{quand} · sortie : {r['sortie']}"


def _dire_sante(sante: SanteVeille) -> None:
    """Santé de la veille : dernier cycle, dernier succès, dernier arrêt, compteurs et `depuis`."""

    def entree(quand: dict[str, Any] | None) -> str:
        if quand is None:
            return "aucun"
        return (
            f"cycle {quand['cycle']} ({quand['horodatage']}, {quand['recette']}, "
            f"code {quand['code']}, {quand['statut']})"
        )

    print(nettoyer(f"  santé : dernier cycle : {entree(sante.dernier_cycle)}"))
    print(nettoyer(f"  santé : dernier succès : {entree(sante.dernier_succes)}"))
    if sante.dernier_arret is None:
        print("  santé : dernier arrêt : aucun")
    else:
        a = sante.dernier_arret.get("arret") or {}
        detail = f" — {a.get('signe')} : {a.get('detail')} sur {a.get('adresse')}"
        print(nettoyer(f"  santé : dernier arrêt : {entree(sante.dernier_arret)}{detail}"))
    print(
        nettoyer(
            f"  santé : {sante.cycles} cycle(s), {sante.passes} passe(s), {sante.alertes} alerte(s), "
            f"{sante.calmes} attente(s) en heures calmes depuis {sante.depuis}"
        )
    )


def _etat(args: argparse.Namespace, reglages: Reglages) -> int:
    dossier, passe = _passe_de(args)
    sante: SanteVeille | None = None
    if args.sante is not None:  # lecture seule : la santé (`sante.json`) n'est jamais modifiée ici
        chemin = Path(args.sante) if args.sante else dossier / FICHIER_SANTE
        try:
            sante = charger_sante(chemin)
        except SanteIllisible as erreur:
            raise RefusParcours(f"santé illisible : {erreur}") from erreur
        if sante is None:
            raise RefusParcours(f"aucune santé de veille dans {chemin} (`{FICHIER_SANTE}` absent)")
    d = donnees_etat(dossier, passe, avec_pages=args.pages)
    if sante is not None:
        d["sante"] = sante.en_dict()
    if args.json:
        print(json.dumps(d, ensure_ascii=True, indent=2, default=str))  # ASCII : jamais de contrôle brut au terminal
        return OK
    c = d["pages"]
    par_type = ", ".join(f"{n} {t}" for t, n in d["pages_par_type"].items())
    enregistrements = ", ".join(f"{n} {nom}" for nom, n in d["enregistrements"].items()) or "aucun"
    print(f"Récolte {d['recette']} · dossier {d['dossier']}")
    print(
        f"passe {d['passe']} · {d['statut']} · début {d['debut']}"
        + (f" · fin {d['fin']}" if d["fin"] else "")
        + (" · une passe tourne en ce moment (verrou pris)" if d["tourne"] else "")
    )
    print(
        f"  {pages_faites(c['faites'])} ({par_type or 'aucune'}), {c['a_faire']} à faire, "
        f"{c['echecs']} échec(s) de lecture (dont {c['anormales']} anormale(s), {c['introuvables']} introuvable(s), "
        f"{c['fins']} fin(s) déclarée(s) par la recette), "
        f"{c['interdites_robots']} interdite(s) par robots.txt, {c['hors_site']} lien(s) hors site"
    )
    if d["incrementale"]:
        i = d["incrementale"]
        print(
            f"  incrémentale : {i['lues']} lue(s) ({i['relues']} relue(s), {i['neuves']} neuve(s)), "
            f"{i['evitees']} évitée(s) car déjà lues"
        )
        print(f"  cache : {i['non_modifiees']} page(s) non modifiée(s) (304), ~{i['octets_evites']} octet(s) évité(s)")
    print(f"  enregistrements : {enregistrements}")
    for r in d["robots"]:
        print(nettoyer(f"  robots.txt {r['origine']} : {_dire_robots(r)}"))
    if d["defis"]:
        g = d["defis"]
        suite = f", pause humaine {g['attente_humain_s']:g} s au plus" if g["humain"] and not g["resoudre"] else ""
        print(f"  défis : clic automatique {'oui' if g['resoudre'] else 'non'}{suite}")
    for montee in d["escalade"]:
        print(nettoyer(f"  escalade : {montee['de']} → {montee['vers']} sur {montee['adresse']} ({montee['motif']})"))
    for cle, libelle in (("pages_par_niveau", "pages rendues par cran"), ("lectures_par_niveau", "lectures par cran")):
        if d[cle]:
            print(f"  {libelle} : " + ", ".join(f"{cran} {n}" for cran, n in d[cle].items()))
    for pause in d["pauses_humaines"]:
        issue = "levée" if pause["levee"] else "non levée"
        print(nettoyer(f"  pause humaine sur {pause['adresse']} : {issue} après {pause['attente_s']:g} s"))
    for ligne in lignes_alertes(d["alertes_lecture"]):
        print(f"  {ligne}")
    if d["hotes_en_plus"]:
        print(nettoyer(f"  hôtes ajoutés par --hote : {', '.join(d['hotes_en_plus'])}"))
    for ligne in lignes_hors_site(d["hors_site_hotes"]):
        print(nettoyer(f"  {ligne}"))
    if d["arret"]:
        a = d["arret"]
        print(nettoyer(f"  arrêt : signe d'alerte ({a['detail']}) sur {a['adresse']} à {a['quand']}"))
    if "partage" in d:
        _etat_partage(d["partage"])
    if args.pages:
        print("\nJournal des pages (n°, heure, statut, type, durées, enregistrements, liens neufs, décision) :")
        for ligne in d["journal_pages"]:
            print(
                nettoyer(
                    f"{ligne['rang_lecture']:>5} {ligne['lu_le']} {ligne['statut']} {ligne['type']:<10} "
                    f"{ligne['duree_chargement_ms'] or 0:>7.0f} ms {ligne['duree_totale_ms'] or 0:>7.0f} ms "
                    f"{ligne['enregistrements']:>3} enreg. {ligne['liens_neufs']:>3} liens {ligne['decision']:<11} "
                    f"{ligne['adresse']}"
                )
            )
    if sante is not None:
        _dire_sante(sante)
    return OK


def _etat_partage(partage: dict[str, Any]) -> None:
    """Récolte partagée : chaque identité (son état, ses pages, ses visites) et la file commune."""
    print(f"  identités : {len(partage['identites'])}")
    for i in partage["identites"]:
        ligne = (
            f"    {i['nom']} · {i['etat']} · {i['lues']} lue(s), {i['echecs']} échec(s), {i['en_cours']} en cours · "
            f"{i['visites']} visite(s)"
        )
        derniere = i["derniere_visite"]
        if derniere:
            ligne += f", dernière le {derniere['debut']} ({derniere['statut']}, {derniere['pages']} page(s))"
        if i["proxy"]:
            ligne += f" · proxy {i['proxy']}"
        if i["usure"]:
            ligne += f" · usure {i['usure']['score']:g}"
        if i["remplace"]:
            ligne += f" · neuve (remplace {i['remplace']})"
        if i["remplacee_par"]:
            ligne += f" · remplacée par {i['remplacee_par']}"
        if i["travaille"]:
            ligne += " · en visite en ce moment"
        print(nettoyer(ligne))
    r = partage["renouvellement"]
    if r["max"] is not None:
        print(
            f"  renouvellement : {r['utilise']} sur {r['max']} · créées {', '.join(r['creees']) or 'aucune'} · "
            f"retirées {', '.join(r['retirees']) or 'aucune'} · bannies {', '.join(r['bannies']) or 'aucune'}"
        )
        for refus in r["refus"]:
            print(nettoyer(f"    {refus['ancienne']} non remplacée : {refus['motif']}"))
    print(f"  file : {partage['file']['a_faire']} à faire, {partage['file']['en_cours']} en cours")


def _ajouter_etat(actions: Any) -> None:  # `add_subparsers()` : un sous-parser par action
    etat = actions.add_parser(
        "etat",
        formatter_class=_formatter,
        help="décrire une récolte",
        description="Décrit la dernière passe d'une récolte : pages, enregistrements, alertes, arrêt, escalade.",
        epilog=EPILOGUE,
    )
    etat.add_argument("nom", help="le nom de la récolte")
    etat.add_argument("--json", action="store_true", help="écrire l'état en JSON")
    etat.add_argument("--pages", action="store_true", help="ajouter le journal des pages")
    etat.add_argument(
        "--sante",
        nargs="?",
        const="",
        default=None,
        metavar="FICHIER.json",
        help="lire la santé de la veille (sans valeur : sante.json du dossier ; ou le fichier donné) sans la "
        "modifier ; fichier absent ou illisible : refus (code 2)",
    )
    _ajouter_sortie(etat)
