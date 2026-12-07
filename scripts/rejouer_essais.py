"""Rejoue les essais réels de Wisp d'une commande et range les traces au format que lisent les corrections.

    uv run python scripts/rejouer_essais.py --a-blanc          # affiche les commandes, ne lance rien
    uv run python scripts/rejouer_essais.py                    # tous les essais de scripts/essais_reels.yaml
    uv run python scripts/rejouer_essais.py laforet ewrc       # seulement ceux-là

Pour chaque essai, `outputs/essais-<date>/<nom>/` contient : la sortie de `wisp` (`--sortie`), `essai.json` (écrit par
`wisp`), `journal.txt` (ce que la commande a affiché), `execution.json` (commande, code, temps, ce qui a été obtenu,
tenu ou non). `outputs/essais-<date>/bilan.md` donne une ligne par essai : attendu, obtenu, tenu ou non. Un second
lancement le même jour a son propre dossier (`essais-<date>-2`) : une récolte n'est jamais reprise par erreur.

Code de sortie : 0 si tous les essais lancés sont tenus (ou avec `--a-blanc`), 1 si l'un manque, 2 si l'usage est faux.
Guide : docs/essais/a-rejouer.md. Ce script ne lit que les adresses de la liste donnée.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

RACINE = Path(__file__).resolve().parent.parent
LISTE_PAR_DEFAUT = Path(__file__).resolve().parent / "essais_reels.yaml"
NOM_VALIDE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
COMMANDE_PAR_DEFAUT = [sys.executable, "-m", "wisp.cli"]  # la commande `wisp`, de l'environnement qui lance ce script
DELAI_PAR_DEFAUT_S = 600.0


class ListeInvalide(ValueError):
    """La liste d'essais est mal écrite : le message dit où."""


@dataclass
class Attendu:
    code: int = 0
    methode: list[str] = field(default_factory=list)
    champs_a_100: list[str] = field(default_factory=list)
    secondes_max: float | None = None

    def en_texte(self) -> str:
        morceaux = [f"code {self.code}"]
        if self.methode:
            morceaux.append("méthode " + "/".join(self.methode))
        if self.champs_a_100:
            morceaux.append(", ".join(self.champs_a_100) + " à 100 %")
        if self.secondes_max is not None:
            morceaux.append(f"≤ {self.secondes_max:g} s")
        return " · ".join(morceaux)


@dataclass
class Essai:
    nom: str
    demande: str
    adresse: str
    options: list[str]
    attendu: Attendu


@dataclass
class Liste:
    autorisation: str
    options_communes: list[str]
    delai_s: float
    essais: list[Essai]


@dataclass
class Obtenu:
    code: int | None
    secondes: float
    methode: str | None = None
    lignes: int = 0
    champs: dict[str, float] = field(default_factory=dict)
    delai_depasse: bool = False
    # Champs que la SOURCE laisse vides (clé présente, valeur vide : la ligne porte `_vide_dans_la_source`) et qui le
    # sont restés : nombre de lignes par champ. Un champ vide sans cette marque n'est pas compté ici.
    vides_source: dict[str, int] = field(default_factory=dict)

    def part_de_la_source(self, champ: str) -> tuple[float, int]:
        """(part des lignes où la source donne le champ qui sont remplies, vides non marqués). Sans vide marqué : la
        part de toutes les lignes, comme avant. Une source qui ne donne rien nulle part : 0 %."""
        brute = self.champs.get(champ, 0.0)
        vides = self.vides_source.get(champ, 0)
        if not vides:
            return brute, round((1.0 - brute) * self.lignes) if self.lignes else 0
        donnees = self.lignes - vides
        if donnees <= 0:
            return 0.0, 0
        remplies = round(brute * self.lignes)
        return remplies / donnees, donnees - remplies

    def en_texte(self, attendu: Attendu) -> str:
        if self.delai_depasse:
            return f"délai dépassé ({self.secondes:.0f} s)"
        morceaux = [f"code {self.code}", f"méthode {self.methode or '—'}"]
        if attendu.champs_a_100:
            morceaux.append(", ".join(self._champ_en_texte(c) for c in attendu.champs_a_100))
        morceaux.append(f"{self.lignes} ligne(s)")
        morceaux.append(f"{self.secondes:.1f} s")
        return " · ".join(morceaux)

    def _champ_en_texte(self, champ: str) -> str:
        if champ not in self.champs:
            return f"{champ} 0 %"
        vides = self.vides_source.get(champ, 0)
        if not vides:
            return f"{champ} {self.champs[champ]:.0%}"
        part, _ = self.part_de_la_source(champ)
        return (
            f"{champ} {part:.0%} des lignes où la source le donne ; "
            f"{vides} vide{'s' if vides > 1 else ''} dans la source"
        )


# ── La liste ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def _liste_de_textes(valeur: Any, ou: str) -> list[str]:
    if valeur is None:
        return []
    if not isinstance(valeur, list) or not all(isinstance(v, str) for v in valeur):
        raise ListeInvalide(f"{ou} : une liste de textes est attendue")
    return list(valeur)


def charger_liste(chemin: Path) -> Liste:
    try:
        brut = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as erreur:
        raise ListeInvalide(f"{chemin} illisible : {erreur}") from erreur
    if not isinstance(brut, dict):
        raise ListeInvalide(f"{chemin} : un dictionnaire est attendu")
    autorisation = brut.get("autorisation")
    if not isinstance(autorisation, str) or not autorisation.strip():
        raise ListeInvalide("la liste n'a pas de ligne `autorisation` (en vertu de quoi on lit ces sites)")
    brutes = brut.get("essais") or []
    if not brutes:
        raise ListeInvalide("la liste n'a aucun essai")
    essais: list[Essai] = []
    vus: set[str] = set()
    for i, e in enumerate(brutes, 1):
        if not isinstance(e, dict):
            raise ListeInvalide(f"essai {i} : un dictionnaire est attendu")
        nom = e.get("nom")
        if not isinstance(nom, str) or not NOM_VALIDE.match(nom):
            raise ListeInvalide(f"essai {i} : le nom {nom!r} doit être en minuscules, chiffres et tirets, sans espace")
        if nom in vus:
            raise ListeInvalide(f"le nom {nom} est écrit deux fois")
        vus.add(nom)
        for cle in ("demande", "adresse"):
            if not isinstance(e.get(cle), str) or not e[cle].strip():
                raise ListeInvalide(f"essai {nom} : il manque `{cle}`")
        attendu_brut = e.get("attendu")
        if not isinstance(attendu_brut, dict):
            raise ListeInvalide(f"essai {nom} : il manque `attendu` (code, méthode, champs_a_100, secondes_max)")
        attendu = Attendu(
            code=int(attendu_brut.get("code", 0)),
            methode=_liste_de_textes(attendu_brut.get("methode"), f"essai {nom} : attendu.methode"),
            champs_a_100=_liste_de_textes(attendu_brut.get("champs_a_100"), f"essai {nom} : attendu.champs_a_100"),
            secondes_max=float(attendu_brut["secondes_max"]) if attendu_brut.get("secondes_max") is not None else None,
        )
        essais.append(
            Essai(
                nom, e["demande"], e["adresse"], _liste_de_textes(e.get("options"), f"essai {nom} : options"), attendu
            )
        )
    return Liste(
        autorisation=autorisation.strip(),
        options_communes=_liste_de_textes(brut.get("options_communes"), "options_communes"),
        delai_s=float(brut.get("delai_s", DELAI_PAR_DEFAUT_S)),
        essais=essais,
    )


# ── La commande ───────────────────────────────────────────────────────────────────────────────────────────────────────


def arguments(essai: Essai, liste: Liste, dossier: Path) -> list[str]:
    """Les arguments de `wisp` (sans le nom de la commande) pour cet essai."""
    return [
        essai.demande,
        essai.adresse,
        *liste.options_communes,
        *essai.options,
        "--autorisation",
        liste.autorisation,
        "--nom",
        essai.nom,
        "--sortie",
        str(dossier),
        # Chaque page lue est gardée : c'est ce qui permet de corriger au tour suivant, sans revisiter le site.
        "--garder-pages",
        str(dossier / "pages"),
    ]


def environnement(dossier: Path) -> dict[str, str]:
    """L'environnement de la commande : la mémoire des méthodes **du lot** (`<lot>/methodes`), jamais celle de la personne
    qui lance. `dossier` est celui d'un essai (`<lot>/<nom>`)."""
    return {**os.environ, "WISP_METHODES": str(dossier.parent / "methodes")}


def commande_affichee(essai: Essai, liste: Liste, dossier: Path) -> list[str]:
    return ["wisp", *arguments(essai, liste, dossier)]


# ── Ce qui a été obtenu ───────────────────────────────────────────────────────────────────────────────────────────────


def _lignes_lues(dossier: Path) -> list[dict[str, Any]]:
    """Les lignes de la dernière passe (dans `<dossier>/essai/` pour un essai, dans `<dossier>` sinon)."""
    fichiers = sorted(f for f in dossier.rglob("passe-*/*.jsonl") if not f.name.startswith("nouveautes"))
    if not fichiers:
        return []
    texte = fichiers[-1].read_text(encoding="utf-8")
    return [json.loads(ligne) for ligne in texte.splitlines() if ligne.strip()]


def _rempli(valeur: Any) -> bool:
    return valeur is not None and valeur != "" and valeur != [] and valeur != {}


def lire_obtenu(dossier: Path, code: int | None, secondes: float, champs_voulus: list[str], *, delai: bool) -> Obtenu:
    methode = None
    journal = dossier / "essai.json"
    if journal.is_file():
        try:
            methode = json.loads(journal.read_text(encoding="utf-8")).get("methode")
        except (OSError, ValueError):
            methode = None
    return obtenu_de_lignes(_lignes_lues(dossier), code, secondes, methode, champs_voulus, delai=delai)


def obtenu_de_lignes(
    lignes: list[dict[str, Any]],
    code: int | None,
    secondes: float,
    methode: str | None,
    champs_voulus: list[str],
    *,
    delai: bool = False,
) -> Obtenu:
    """Ce qu'une récolte a obtenu, depuis ses lignes : la part de chaque champ rempli, et les vides que la source elle-même
    laisse (`_vide_dans_la_source`). Sert à `rejouer_essais` et, hors ligne, à `accepter_lot`."""
    champs = {
        c: (sum(_rempli(ligne.get(c)) for ligne in lignes) / len(lignes) if lignes else 0.0) for c in champs_voulus
    }
    vides = {
        c: n
        for c in champs_voulus
        if (
            n := sum(
                c in (ligne.get("_vide_dans_la_source") or []) and not _rempli(ligne.get(c)) for ligne in lignes
            )
        )
    }
    return Obtenu(code, secondes, methode, len(lignes), champs, delai, vides)


def juger(attendu: Attendu, obtenu: Obtenu) -> list[str]:
    """Ce qui n'est pas tenu (liste vide : l'essai est tenu)."""
    if obtenu.delai_depasse:
        return [f"temps : délai dépassé ({obtenu.secondes:.0f} s)"]
    manques = []
    if obtenu.code != attendu.code:
        manques.append(f"code {obtenu.code} au lieu de {attendu.code}")
    if attendu.methode and obtenu.methode not in attendu.methode:
        manques.append(f"méthode {obtenu.methode or 'aucune'} hors de {'/'.join(attendu.methode)}")
    for champ in attendu.champs_a_100:
        if not obtenu.vides_source.get(champ):
            part = obtenu.champs.get(champ, 0.0)
            if part < 1.0:
                manques.append(f"champ {champ} à {part:.0%}")
            continue
        # Des vides que la source elle-même donne vides (clé présente, valeur vide) : la part se mesure sur les lignes où
        # la source donne le champ ; un vide sans cette marque reste un échec. Le critère mesurait le site, pas Wisp.
        part, non_marques = obtenu.part_de_la_source(champ)
        if obtenu.lignes - obtenu.vides_source[champ] <= 0:
            manques.append(f"champ {champ} à 0% : vide dans toutes les lignes")
        elif non_marques:
            manques.append(
                f"champ {champ} à {part:.0%} des lignes où la source le donne "
                f"({non_marques} vide{'s' if non_marques > 1 else ''} non marqué{'s' if non_marques > 1 else ''})"
            )
    if attendu.secondes_max is not None and obtenu.secondes > attendu.secondes_max:
        manques.append(f"temps {obtenu.secondes:.1f} s au-delà de {attendu.secondes_max:g} s")
    return manques


# ── Le lancement ──────────────────────────────────────────────────────────────────────────────────────────────────────


def lancer(essai: Essai, liste: Liste, dossier: Path, commande: list[str]) -> tuple[Obtenu, list[str]]:
    dossier.mkdir(parents=True, exist_ok=True)
    complete = [*commande, *arguments(essai, liste, dossier)]
    debut = time.perf_counter()
    code: int | None
    delai = False
    with (dossier / "journal.txt").open("w", encoding="utf-8") as journal:
        try:
            code = subprocess.run(  # noqa: S603 — la commande de wisp, arguments d'une liste écrite à la main
                complete,
                stdout=journal,
                stderr=subprocess.STDOUT,
                timeout=liste.delai_s,
                check=False,
                env=environnement(dossier),
            ).returncode
        except subprocess.TimeoutExpired:
            code, delai = None, True
            journal.write(f"\nARRÊTÉ par rejouer_essais : délai de {liste.delai_s:g} s dépassé\n")
    secondes = time.perf_counter() - debut
    obtenu = lire_obtenu(dossier, code, secondes, essai.attendu.champs_a_100, delai=delai)
    manques = juger(essai.attendu, obtenu)
    (dossier / "execution.json").write_text(
        json.dumps(
            {
                "nom": essai.nom,
                "commande": commande_affichee(essai, liste, dossier),
                "code": obtenu.code,
                "secondes": round(secondes, 2),
                "delai_depasse": delai,
                "methode": obtenu.methode,
                "lignes": obtenu.lignes,
                "champs": obtenu.champs,
                **({"vides_dans_la_source": obtenu.vides_source} if obtenu.vides_source else {}),
                "attendu": attendu_en_dict(essai.attendu),
                "tenu": not manques,
                "manques": manques,
                "date": datetime.datetime.now().isoformat(timespec="seconds"),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return obtenu, manques


def attendu_en_dict(a: Attendu) -> dict[str, Any]:
    return {"code": a.code, "methode": a.methode, "champs_a_100": a.champs_a_100, "secondes_max": a.secondes_max}


def bilan(date: str, resultats: list[tuple[Essai, Obtenu, list[str]]]) -> str:
    tenus = sum(1 for _, _, manques in resultats if not manques)
    lignes = [
        f"# Essais réels du {date}",
        "",
        f"**{tenus} essai{'s' if tenus > 1 else ''} sur {len(resultats)} tenu{'s' if tenus > 1 else ''}.**",
        "",
        "| Essai | Attendu | Obtenu | Tenu |",
        "|---|---|---|---|",
    ]
    for essai, obtenu, manques in resultats:
        verdict = "tenu" if not manques else "non tenu : " + " ; ".join(manques)
        lignes.append(f"| {essai.nom} | {essai.attendu.en_texte()} | {obtenu.en_texte(essai.attendu)} | {verdict} |")
    lignes += [
        "",
        "Traces de chaque essai : `<nom>/` (sortie de `wisp`, `essai.json`, `journal.txt`, `execution.json`).",
        "Un attendu est un objectif, pas une mesure : « non tenu » dit ce qu'il reste à corriger.",
        "",
    ]
    return "\n".join(lignes)


def dossier_du_lancement(racine: Path, date: str) -> Path:
    """`essais-<date>`, ou `essais-<date>-2`, `-3`… : un dossier neuf par lancement."""
    dossier = racine / f"essais-{date}"
    n = 1
    while dossier.exists():
        n += 1
        dossier = racine / f"essais-{date}-{n}"
    return dossier


# ── La commande ───────────────────────────────────────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rejoue les essais réels de Wisp (scripts/essais_reels.yaml) et écrit un bilan.",
    )
    parser.add_argument("essais", nargs="*", metavar="NOM", help="seulement ces essais (défaut : tous)")
    parser.add_argument("--a-blanc", action="store_true", help="affiche les commandes sans rien lancer ni écrire")
    parser.add_argument("--liste", type=Path, default=LISTE_PAR_DEFAUT, help="le fichier des essais")
    parser.add_argument("--date", default=datetime.date.today().isoformat(), help="la date du dossier (AAAA-MM-JJ)")
    parser.add_argument(
        "--racine-sortie", type=Path, default=RACINE / "outputs", help="le dossier qui reçoit essais-<date>/"
    )
    parser.add_argument(
        "--commande",
        default=None,
        help="la commande qui lance wisp (défaut : le Python de ce script, `-m wisp.cli`)",
    )
    args = parser.parse_args(argv)

    try:
        liste = charger_liste(args.liste)
    except ListeInvalide as erreur:
        print(f"Liste d'essais invalide : {erreur}", file=sys.stderr)
        return 2
    connus = {e.nom for e in liste.essais}
    inconnus = [n for n in args.essais if n not in connus]
    if inconnus:
        print(
            f"Essai inconnu : {', '.join(inconnus)}. Essais connus : {', '.join(e.nom for e in liste.essais)}",
            file=sys.stderr,
        )
        return 2
    voulus = [e for e in liste.essais if not args.essais or e.nom in args.essais]
    commande = shlex.split(args.commande) if args.commande else list(COMMANDE_PAR_DEFAUT)

    if args.a_blanc:
        dossier = args.racine_sortie / f"essais-{args.date}"
        print(f"À blanc : {len(voulus)} essai(s), rien n'est lancé ni écrit. Dossier prévu : {dossier}\n")
        for essai in voulus:
            print(f"# {essai.nom} — attendu : {essai.attendu.en_texte()}")
            print(f"# WISP_METHODES={dossier / 'methodes'} (la mémoire des méthodes de ce lot, pas la vôtre)")
            print(shlex.join(commande_affichee(essai, liste, dossier / essai.nom)) + "\n")
        return 0

    dossier = dossier_du_lancement(args.racine_sortie, args.date)
    dossier.mkdir(parents=True)
    print(f"Essais réels : {len(voulus)} essai(s), traces dans {dossier}", flush=True)
    resultats: list[tuple[Essai, Obtenu, list[str]]] = []
    for essai in voulus:
        print(f"\n== {essai.nom} : {essai.adresse}", flush=True)
        obtenu, manques = lancer(essai, liste, dossier / essai.nom, commande)
        print(
            f"   {obtenu.en_texte(essai.attendu)} → {'tenu' if not manques else 'non tenu : ' + ' ; '.join(manques)}",
            flush=True,
        )
        resultats.append((essai, obtenu, manques))
    (dossier / "bilan.md").write_text(bilan(args.date, resultats), encoding="utf-8")
    tenus = sum(1 for _, _, m in resultats if not m)
    print(f"\n{tenus} essai(s) sur {len(resultats)} tenu(s). Bilan : {dossier / 'bilan.md'}")
    return 0 if tenus == len(resultats) else 1


if __name__ == "__main__":
    sys.exit(main())
