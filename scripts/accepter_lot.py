"""Accepte un lot d'essais réels gardé : rejoue chaque essai hors ligne et compare les VALEURS lues aux valeurs attendues.

    uv run python scripts/accepter_lot.py <lot> --attendus scripts/essais_attendus/2026-12-07.yaml
    uv run python scripts/accepter_lot.py <lot> --attendus … laforet iad     # seulement ceux-là

`<lot>` est un dossier d'essais (`<lot>/<nom>/pages/` : les pages gardées par `rejouer_essais.py`). Chaque essai est
rejoué avec `--rejouer-pages` : **aucun accès au réseau**, sortie dans un dossier temporaire, rien n'est écrit dans le lot.
Une ligne par site : tenu, ou non tenu avec l'écart exact. Code 0 si tout est tenu, 1 sinon, 2 pour une erreur d'usage.

Le fichier d'attendus (un dictionnaire `nom → attendu`) ne porte que des données d'annonces, jamais un nom de personne :
    code            le code de sortie de `wisp`
    methode         la méthode retenue (`essai.json`, `essai.retenue`)
    lignes          des lignes de l'échantillon (`essai/passe-001/*.jsonl`) : retrouvées par leur `lien`, champ par champ
    liste           les lignes lues dans la liste avant un arrêt du rejeu (`liste_lue` de `essai.json`) : même comparaison
    fiche_demandee  le rejeu s'arrête (`PageAbsente`) en demandant l'une de ces adresses
    enregistrements le nombre d'enregistrements de la méthode retenue (`essai.json`) : un découpage qui lit 138 blocs
                    pour 40 cartes ne passe pas
    liens_distincts true : aucun lien en double dans les lignes de l'échantillon et dans la liste lue
    aucun_champ_contient  {champ: texte} : aucune ligne de l'échantillon n'a ce champ contenant ce texte (casse ignorée)
    arret_contient  des morceaux de texte qui doivent figurer dans l'arrêt ou dans le motif d'une méthode
    rejouer_essais  `tenu` : le jugement de `rejouer_essais.py` (code, méthode, champs à 100 %, hors temps) sur les lignes du
                    rejeu hors ligne ; un champ que la source elle-même laisse vide (`_vide_dans_la_source`) ne le fait pas manquer
    identique_au_lot  l'essai du `essai.json` rejoué (clés `essai`, `arret`, `methode`) = celui du lot, durées exceptées
                    (le transport, lui, ne se rejoue pas : aucune requête n'est envoyée)
Une valeur attendue peut être une liste (« l'une de »), `{commence_par: "…"}` (le début d'un long texte) ou
`{contient: "…"}` (la liste d'une ligne, comme `_vide_dans_la_source`, contient ce nom) ; `null` veut dire « vide ». Un champ absent de l'attendu n'est pas jugé.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DOSSIER = Path(__file__).resolve().parent
sys.path.insert(0, str(DOSSIER))

import rejouer_essais  # noqa: E402

DELAI_S = 300.0


@dataclass
class Rejeu:
    code: int | None
    sortie: Path
    journal: str
    essai: dict[str, Any] = field(default_factory=dict)
    lignes: list[dict[str, Any]] = field(default_factory=list)


def _arguments_hors_ligne(
    essai: rejouer_essais.Essai, liste: rejouer_essais.Liste, sortie: Path, pages: Path
) -> list[str]:
    """Les arguments de `wisp` pour cet essai : ceux de `rejouer_essais`, `--garder-pages` devenu `--rejouer-pages`."""
    arguments = rejouer_essais.arguments(essai, liste, sortie)
    i = arguments.index("--garder-pages")
    return [*arguments[:i], "--rejouer-pages", str(pages), *arguments[i + 2 :]]


def rejouer(essai: rejouer_essais.Essai, liste: rejouer_essais.Liste, lot: Path) -> Rejeu:
    pages = lot / essai.nom / "pages"
    with tempfile.TemporaryDirectory(prefix=f"accepter-{essai.nom}-") as temporaire:
        sortie = Path(temporaire) / essai.nom
        commande = [*rejouer_essais.COMMANDE_PAR_DEFAUT, *_arguments_hors_ligne(essai, liste, sortie, pages)]
        environnement = {**os.environ, "WISP_METHODES": str(Path(temporaire) / "methodes")}
        try:
            fini = subprocess.run(  # noqa: S603 — la commande de wisp, arguments d'une liste écrite à la main
                commande, capture_output=True, text=True, timeout=DELAI_S, check=False, env=environnement
            )
            code, journal = fini.returncode, fini.stdout + fini.stderr
        except subprocess.TimeoutExpired:
            code, journal = None, f"délai de {DELAI_S:g} s dépassé"
        resultat = Rejeu(code, sortie, journal)
        fichier = sortie / "essai.json"
        if fichier.is_file():
            resultat.essai = json.loads(fichier.read_text(encoding="utf-8"))
        resultat.lignes = rejouer_essais._lignes_lues(sortie)
    return resultat


# ── La comparaison ────────────────────────────────────────────────────────────────────────────────────────────────────


def _espaces(texte: str) -> str:
    """Le texte, espaces insécables comprises, réduit à des espaces simples : « 1\u00a0kg » et « 1 kg » sont la même valeur."""
    return " ".join(texte.split())


def _egal(obtenu: Any, voulu: Any) -> bool:
    if isinstance(voulu, dict) and "commence_par" in voulu:
        return isinstance(obtenu, str) and _espaces(obtenu).startswith(_espaces(str(voulu["commence_par"])))
    if isinstance(voulu, dict) and "contient" in voulu:
        return isinstance(obtenu, list) and voulu["contient"] in obtenu
    if isinstance(voulu, list):
        return any(_egal(obtenu, v) for v in voulu)
    if voulu is None:
        return obtenu in (None, "", [], {})
    if isinstance(voulu, (int, float)) and not isinstance(voulu, bool):
        return isinstance(obtenu, (int, float)) and not isinstance(obtenu, bool) and abs(obtenu - voulu) < 1e-9
    return isinstance(obtenu, str) and _espaces(obtenu) == _espaces(str(voulu))


def _montrer(valeur: Any) -> str:
    return "vide" if valeur in (None, "", [], {}) else repr(valeur)


def comparer_lignes(nom: str, obtenues: list[dict[str, Any]], voulues: list[dict[str, Any]]) -> list[str]:
    """Chaque ligne voulue est retrouvée par son `lien` ; ses champs sont comparés un à un."""
    ecarts = []
    if not obtenues:
        return [f"{nom} : aucune ligne lue"]
    par_lien = {str(ligne.get("lien")): ligne for ligne in obtenues}
    for voulue in voulues:
        lien = str(voulue["lien"])
        ligne = par_lien.get(lien)
        if ligne is None:
            vus = ", ".join(sorted(par_lien)[:3])
            ecarts.append(f"{nom} : la ligne {lien} n'est pas lue (liens lus : {vus or 'aucun'})")
            continue
        for champ, valeur in voulue.items():
            if isinstance(valeur, dict) and "contient" in valeur:
                if not _egal(ligne.get(champ), valeur):
                    ecarts.append(
                        f"{nom} {lien.rsplit('/', 1)[-1]} : {champ} {_montrer(ligne.get(champ))} "
                        f"ne contient pas {valeur['contient']!r}"
                    )
            elif isinstance(valeur, dict) and "commence_par" in valeur:
                if not _egal(ligne.get(champ), valeur):
                    ecarts.append(
                        f"{nom} {lien.rsplit('/', 1)[-1]} : {champ} {_montrer(ligne.get(champ))} "
                        f"ne commence pas par {valeur['commence_par']!r}"
                    )
            elif not _egal(ligne.get(champ), valeur):
                ecarts.append(
                    f"{nom} {lien.rsplit('/', 1)[-1]} : {champ} {_montrer(ligne.get(champ))} au lieu de {_montrer(valeur)}"
                )
    return ecarts


def _motifs(essai: dict[str, Any]) -> str:
    morceaux = [str(essai.get("arret", ""))]
    for methode in (essai.get("essai") or {}).get("methodes", []):
        morceaux.append(str(methode.get("motif", "")))
        morceaux.append(str(methode.get("fiches", "")))
    return "\n".join(morceaux)


def _sans_durees(valeur: Any) -> Any:
    if isinstance(valeur, dict):
        return {k: _sans_durees(v) for k, v in valeur.items() if k != "secondes"}
    if isinstance(valeur, list):
        return [_sans_durees(v) for v in valeur]
    return valeur


def _liste_lue(essai: dict[str, Any]) -> list[dict[str, Any]]:
    for methode in (essai.get("essai") or {}).get("methodes", []):
        if methode.get("liste_lue"):
            return list(methode["liste_lue"])
    return []


def _enregistrements_retenus(essai: dict[str, Any]) -> int | None:
    """Le nombre d'enregistrements de la méthode retenue (l'entrée `retenue` de la liste des méthodes essayées)."""
    methodes = (essai.get("essai") or {}).get("methodes", [])
    retenue = (essai.get("essai") or {}).get("retenue")
    for methode in methodes:
        if methode.get("statut") == "retenue" and methode.get("methode") == retenue:
            return methode.get("enregistrements")
    return None


def _doubles(nom: str, lignes: list[dict[str, Any]]) -> list[str]:
    liens = [str(ligne["lien"]) for ligne in lignes if ligne.get("lien")]
    return [
        f"{nom} : le lien {lien} est lu {liens.count(lien)} fois"
        for lien in dict.fromkeys(liens)
        if liens.count(lien) > 1
    ]


def juger(
    attendu: dict[str, Any], rejeu: Rejeu, lot_essai: Path, essai: rejouer_essais.Essai | None = None
) -> list[str]:
    """Les écarts entre ce qui a été lu et ce qui est attendu (liste vide : tenu). `essai` : l'essai de la liste, pour
    `rejouer_essais: tenu`."""
    ecarts: list[str] = []
    if "code" in attendu and rejeu.code != attendu["code"]:
        ecarts.append(f"code {rejeu.code} au lieu de {attendu['code']}")
    if "methode" in attendu:
        lue = (rejeu.essai.get("essai") or {}).get("retenue")
        if lue != attendu["methode"]:
            ecarts.append(f"méthode {lue or 'aucune'} au lieu de {attendu['methode']}")
    if "lignes" in attendu:
        ecarts += comparer_lignes("ligne", rejeu.lignes, attendu["lignes"])
    if "liste" in attendu:
        ecarts += comparer_lignes("liste", _liste_lue(rejeu.essai), attendu["liste"])
    if "enregistrements" in attendu:
        compte = _enregistrements_retenus(rejeu.essai)
        if compte is None:
            ecarts.append("enregistrements : aucune méthode retenue dans essai.json")
        elif not _egal(compte, attendu["enregistrements"]):
            ecarts.append(f"enregistrements {compte} au lieu de {attendu['enregistrements']}")
    if attendu.get("liens_distincts"):
        listes = [("ligne", rejeu.lignes), ("liste", _liste_lue(rejeu.essai))]
        if not any(lignes for _, lignes in listes):
            ecarts.append("liens_distincts : aucune ligne ni liste lue")
        for nom_liste, lignes in listes:
            ecarts += _doubles(nom_liste, lignes)
    if "aucun_champ_contient" in attendu:
        if not rejeu.lignes:
            ecarts.append("aucun_champ_contient : aucune ligne lue")
        for champ, morceau in attendu["aucun_champ_contient"].items():
            for ligne in rejeu.lignes:
                valeur = ligne.get(champ)
                if isinstance(valeur, str) and morceau.lower() in valeur.lower():
                    ecarts.append(f"ligne {ligne.get('lien')} : {champ} {valeur[:60]!r} contient « {morceau} »")
    if attendu.get("rejouer_essais") == "tenu":
        if essai is None:
            ecarts.append("rejouer_essais : l'essai de la liste manque")
        else:
            obtenu = rejouer_essais.obtenu_de_lignes(
                rejeu.lignes,
                rejeu.code,
                0.0,
                (rejeu.essai.get("essai") or {}).get("retenue"),
                essai.attendu.champs_a_100,
            )
            ecarts += [f"rejouer_essais : {manque}" for manque in rejouer_essais.juger(essai.attendu, obtenu)]
    if "fiche_demandee" in attendu:
        motifs = _motifs(rejeu.essai)
        if "PageAbsente" not in motifs or not any(a in motifs for a in attendu["fiche_demandee"]):
            ecarts.append("le rejeu ne s'arrête pas en demandant une adresse de fiche attendue (PageAbsente)")
    for morceau in attendu.get("arret_contient", []):
        if morceau not in _motifs(rejeu.essai):
            ecarts.append(f"l'arrêt ne dit pas « {morceau} »")
    if attendu.get("identique_au_lot"):
        fichier = lot_essai / "essai.json"
        if not fichier.is_file():
            ecarts.append("pas d'essai.json dans le lot pour comparer")
        else:
            du_lot = json.loads(fichier.read_text(encoding="utf-8"))
            # Le transport (« réseau », « avertissements », nombre de requêtes) ne se rejoue pas : le rejeu n'en envoie
            # aucune. L'essai (méthodes, motifs, complétudes) et l'arrêt, eux, doivent redonner les mêmes valeurs.
            for cle in ("essai", "arret", "methode"):
                if _sans_durees(du_lot.get(cle)) != _sans_durees(rejeu.essai.get(cle)):
                    ecarts.append(f"essai.json rejoué : « {cle} » différent de celui du lot")
    return ecarts


# ── Le lot ────────────────────────────────────────────────────────────────────────────────────────────────────────────


def accepter(
    lot: Path, attendus: dict[str, Any], liste: rejouer_essais.Liste, noms: list[str]
) -> list[tuple[str, list[str]]]:
    resultats = []
    par_nom = {e.nom: e for e in liste.essais}
    for nom in noms:
        essai = par_nom[nom]
        if not (lot / nom / "pages" / "index.jsonl").is_file():
            resultats.append((nom, [f"pas de pages gardées dans {lot / nom / 'pages'}"]))
            continue
        rejeu = rejouer(essai, liste, lot)
        ecarts = juger(attendus[nom], rejeu, lot / nom, essai)
        if ecarts and rejeu.code not in (0, 1):
            ecarts.append("fin du journal : " + " | ".join(rejeu.journal.strip().splitlines()[-2:])[:300])
        resultats.append((nom, ecarts))
    return resultats


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(
        description="Rejoue un lot gardé hors ligne et compare les valeurs lues aux attendus."
    )
    parseur.add_argument("lot", type=Path, help="le dossier du lot (<lot>/<nom>/pages)")
    parseur.add_argument("--attendus", type=Path, required=True, help="le fichier des valeurs attendues (yaml)")
    parseur.add_argument("--liste", type=Path, default=rejouer_essais.LISTE_PAR_DEFAUT, help="la liste des essais")
    parseur.add_argument("essais", nargs="*", help="seulement ces essais (défaut : tous ceux du fichier d'attendus)")
    args = parseur.parse_args(argv)
    try:
        attendus = yaml.safe_load(args.attendus.read_text(encoding="utf-8"))
        liste = rejouer_essais.charger_liste(args.liste)
    except (OSError, yaml.YAMLError, rejouer_essais.ListeInvalide) as erreur:
        print(f"Usage : {erreur}", file=sys.stderr)
        return 2
    if not isinstance(attendus, dict) or not args.lot.is_dir():
        print("Usage : un lot (dossier) et un fichier d'attendus (dictionnaire) sont attendus", file=sys.stderr)
        return 2
    connus = {e.nom for e in liste.essais}
    noms = args.essais or [n for n in attendus if n in connus]
    inconnus = [n for n in noms if n not in connus or n not in attendus]
    if inconnus:
        print(f"Usage : essai(s) sans attendu ou hors liste : {', '.join(inconnus)}", file=sys.stderr)
        return 2
    resultats = accepter(args.lot, attendus, liste, noms)
    for nom, ecarts in resultats:
        if ecarts:
            print(f"{nom:<14} NON TENU")
            for ecart in ecarts:
                print(f"{'':<14}   - {ecart}")
        else:
            print(f"{nom:<14} tenu")
    tenus = sum(not e for _, e in resultats)
    print(f"\n{tenus} tenu(s) sur {len(resultats)}")
    return 0 if tenus == len(resultats) else 1


if __name__ == "__main__":
    sys.exit(main())
