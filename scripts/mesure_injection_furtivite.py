"""Mesure de l'injection des scripts de furtivité : ce que le monde principal de la page voit.

La mesure écrit deux fichiers, jamais retouchés à la main : `injection-furtivite-<date>.json` (ce qui a été
relevé) et `injection-furtivite-<date>.md` (le même relevé, en tableau). Pour la refaire :

    PLAYWRIGHT_BROWSERS_PATH=<cache des navigateurs> uv run python scripts/mesure_injection_furtivite.py

Six lancements réels du moteur : profil réécrit, profil réécrit avec `marqueur` (le diagnostic qui laisse
`window.__WISP_PROFIL__` dans le monde principal), et identité native, sans interface puis avec. Deux pages :
un faux site local (`ThreadingHTTPServer`, page `text/html`, 200) puis `https://example.com/`.

Trois lectures du même état, pour ne pas confondre « le script n'est pas posé » et « la lecture ne le voit pas » :

- `page.evaluate(...)` — le défaut de Patchright 1.64.4 : `isolated_context=True`, donc le monde **isolé** de
  la page (`utilityContext`), où aucune propriété de `window` posée par un script d'init n'existe ;
- `page.evaluate(..., isolated_context=False)` — le **monde principal**, celui que lisent les scripts du site ;
- une session CDP et `Runtime.evaluate` — le même monde principal, sans passer par Patchright.

Un témoin est posé par `page.add_init_script` au niveau de la page (donc après les scripts du moteur) : sa
présence dans le monde principal prouve que le chemin d'injection de Patchright fonctionne pour ce document.

⚠️  Cette page dit ce que le moteur pose dans la page ; elle ne remplace aucune preuve de la suite (`tests/`).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from wisp.moteur import DriverWisp

URL_REELLE = "https://example.com/"
HOTES = ("127.0.0.1", "example.com")

CONFIGS: list[tuple[str, dict]] = [
    ("profil-headless", {"headless": True}),
    ("profil-headful", {"headless": False}),
    ("marqueur-headless", {"headless": True, "marqueur": True}),
    ("marqueur-headful", {"headless": False, "marqueur": True}),
    ("natif-headless", {"headless": True, "identite_native": True}),
    ("natif-headful", {"headless": False, "identite_native": True, "channel": "chrome"}),
]

TEMOIN = "window.__TEMOIN__ = 'pose';"

# Ce qu'un script de page lit : les marqueurs du moteur, puis ce que les scripts changent vraiment.
ETAT_JS = """
(async () => {
  const marqueur = (nom) => {
    try {
      return {type: typeof window[nom], dans: nom in window};
    } catch (e) {
      return {type: 'erreur', dans: null};
    }
  };
  const canvas = document.createElement('canvas');
  canvas.width = 220;
  canvas.height = 40;
  const ctx = canvas.getContext('2d');
  let empreinte = null;
  if (ctx) {
    ctx.textBaseline = 'top';
    ctx.font = '14px Arial';
    ctx.fillStyle = '#f60';
    ctx.fillRect(2, 2, 200, 20);
    ctx.fillStyle = '#069';
    ctx.fillText('Wisp mesure la furtivité', 4, 4);
    const url = canvas.toDataURL();
    empreinte = 0;
    for (let i = 0; i < url.length; i++) empreinte = (empreinte * 31 + url.charCodeAt(i)) % 1000000007;
  }
  const webgl = document.createElement('canvas').getContext('webgl');
  let gpu = null;
  if (webgl) {
    const ext = webgl.getExtension('WEBGL_debug_renderer_info');
    gpu = {
      vendor: webgl.getParameter(webgl.VENDOR),
      renderer: webgl.getParameter(webgl.RENDERER),
      revele: ext ? webgl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : null,
    };
  }
  let audio = null;
  try {
    const audioCtx = new OfflineAudioContext(1, 4410, 44100);
    const osc = audioCtx.createOscillator();
    osc.type = 'triangle';
    osc.frequency.value = 10000;
    const comp = audioCtx.createDynamicsCompressor();
    comp.threshold.value = -50;
    comp.knee.value = 40;
    comp.ratio.value = 12;
    comp.attack.value = 0;
    comp.release.value = 0.25;
    osc.connect(comp);
    comp.connect(audioCtx.destination);
    osc.start(0);
    const buf = await audioCtx.startRendering();
    const donnees = buf.getChannelData(0);
    audio = 0;
    for (let i = 0; i < donnees.length; i += 7) {
      audio = (audio * 31 + Math.round(donnees[i] * 1000000)) % 1000000007;
    }
  } catch (e) {
    audio = null;
  }
  const polices = {};
  try {
    for (const nom of ['Helvetica', 'Arial', 'Monaco', 'Segoe UI']) {
      polices[nom] = document.fonts.check('12px "' + nom + '"');
    }
  } catch (e) {
    polices.erreur = String(e);
  }
  return {
    profil: marqueur('__WISP_PROFIL__'),
    natif: marqueur('__WISP_NATIF__'),
    temoin: marqueur('__TEMOIN__'),
    ua: navigator.userAgent,
    langues: navigator.languages,
    ecran: [screen.width, screen.height],
    fenetre: [window.outerWidth, window.outerHeight, window.innerWidth, window.innerHeight],
    dpr: window.devicePixelRatio,
    webdriver: navigator.webdriver,
    plugins: navigator.plugins.length,
    canvas: empreinte,
    gpu: gpu,
    audio: audio,
    polices: polices,
  };
})()
"""


class _FauxSite(BaseHTTPRequestHandler):
    """Un faux site local : une page `text/html` de 200, rien d'autre."""

    def log_message(self, *a, **k):  # silence
        pass

    def do_GET(self):  # noqa: N802
        corps = (
            b"<!doctype html><html><head><title>Faux site</title></head>"
            b"<body><h1>Faux site</h1><p>page de mesure</p></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)


def _trois_lectures(page) -> dict:
    """Le même état lu trois fois : monde isolé (défaut), monde principal, puis CDP."""
    releve: dict = {}
    try:
        releve["isole"] = page.evaluate(ETAT_JS)
    except Exception as exc:  # noqa: BLE001 — une lecture qui échoue est notée, la mesure continue
        releve["isole"] = {"erreur": f"{type(exc).__name__}: {exc}"}
    try:
        releve["principal"] = page.evaluate(ETAT_JS, isolated_context=False)
    except Exception as exc:  # noqa: BLE001
        releve["principal"] = {"erreur": f"{type(exc).__name__}: {exc}"}
    try:
        session = page.context.new_cdp_session(page)
        expression = f"(async () => JSON.stringify(await ({ETAT_JS})))()"
        reponse = session.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
        releve["cdp"] = json.loads(reponse["result"]["value"])
    except Exception as exc:  # noqa: BLE001
        releve["cdp"] = {"erreur": f"{type(exc).__name__}: {exc}"}
    return releve


def mesurer(nom: str, options: dict) -> dict:
    """Une passe : lance le moteur, visite le faux site puis le vrai, relève les trois lectures, ferme."""
    debut = time.monotonic()
    releve: dict = {"configuration": nom, "options": options, "pages": {}}
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _FauxSite)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    locale = f"http://127.0.0.1:{serveur.server_port}/page"
    pilote = DriverWisp(HOTES, options)
    try:
        pilote.open()
        pilote.start_session()
        page = pilote._page
        page.add_init_script(TEMOIN)  # après les scripts du moteur : le témoin prouve le chemin
        for etiquette, adresse in (("faux-site", locale), ("example.com", URL_REELLE)):
            page.goto(adresse, wait_until="load", timeout=60_000)
            releve["pages"][etiquette] = _trois_lectures(page)
        releve["navigateur"] = str(pilote._navigateur.version) if pilote._navigateur else None
        releve["configuration_declaree"] = pilote.configuration()
        profil = pilote._profil
        releve["profil"] = None
        if profil is not None:
            releve["profil"] = {
                "nom": profil.nom,
                "os": profil.os,
                "locale": profil.locale,
                "accept_language": profil.accept_language,
                "viewport": profil.viewport(),
                "ecran": [profil.screen_width, profil.screen_height],
                "device_pixel_ratio": profil.device_pixel_ratio,
                "ua": profil.user_agent,
            }
    except Exception as exc:  # noqa: BLE001 — une passe qui échoue est notée, la mesure continue
        releve["erreur"] = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            pilote.close()
        except Exception:  # noqa: BLE001
            pass
        serveur.shutdown()
    releve["duree_s"] = round(time.monotonic() - debut, 1)
    return releve


def _monde(releve: dict, page: str) -> dict:
    return (releve.get("pages", {}).get(page) or {}).get("principal") or {}


def _type_marqueur(releve: dict, page: str, nom: str) -> str:
    etat = _monde(releve, page).get(nom) or {}
    return str(etat.get("type"))


def rendre_page(releves: list[dict], date: dt.date) -> str:
    """La page datée : le même relevé, en tableau (elle est générée, jamais retouchée)."""
    lignes = [
        f"# Injection des scripts de furtivité — mesure du {date.isoformat()}",
        "",
        "Page générée par `scripts/mesure_injection_furtivite.py` à partir de "
        f"`injection-furtivite-{date.isoformat()}.json` : ne pas la retoucher à la main, relancer la mesure.",
        "",
        "Les scripts de furtivité (`furtivite/*.js`) sont posés par un seul `add_init_script` du contexte ;",
        "la question est de savoir s'ils **s'exécutent** dans le document, et dans quel monde JavaScript la",
        "lecture les cherche. Patchright 1.64.4 ajoute `isolated_context` (`True` par défaut) à",
        "`page.evaluate` : le défaut lit le monde **isolé** de la page, où aucune propriété de `window` posée",
        "par un script d'init n'existe — ce n'est pas une preuve d'absence.",
        "",
        "Les marqueurs du moteur (`window.__WISP_PROFIL__`, `window.__WISP_NATIF__`) sont supprimés à la fin du",
        "bloc d'injection par `furtivite/automation.js`, exprès : aucun script du site ne doit lire l'empreinte.",
        "`marqueur: true` (diagnostic, jamais une récolte) repose le profil **en dernier**, après ce ménage : le",
        "marqueur présent dans le monde principal veut donc dire que tous les scripts ont tourné, dans l'ordre.",
        "",
        "## Résumé",
        "",
        "| configuration | page | profil (isolé) | profil (principal) | profil (CDP) | témoin (principal) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in releves:
        if "erreur" in r and not r.get("pages"):
            lignes.append(f"| {r['configuration']} | — | **erreur** : {r['erreur']} | — | — | — |")
            continue
        for page in r.get("pages", {}):
            lectures = r["pages"][page]

            def _type(monde: str, lectures=lectures) -> str:
                etat = (lectures.get(monde) or {}).get("profil") or {}
                return str(etat.get("type", "?"))

            temoin = ((lectures.get("principal") or {}).get("temoin") or {}).get("type", "?")
            lignes.append(
                f"| {r['configuration']} | {page} | `{_type('isole')}` | `{_type('principal')}` | "
                f"`{_type('cdp')}` | `{temoin}` |"
            )
    lignes += ["", "## Ce que les scripts changent (monde principal)", ""]
    lignes += [
        "La preuve de l'injection ne dépend pas des marqueurs du moteur : les scripts changent ce que la page",
        "lit (`navigator.languages`, écran, fenêtre, canvas, WebGL, plugins). Comparaison du profil réécrit et",
        "de l'identité native, sur le faux site local.",
        "",
        "| valeur | profil (sans interface) | natif (sans interface) | profil (avec interface) | "
        "natif (avec interface) |",
        "| --- | --- | --- | --- | --- |",
    ]
    par_nom = {r["configuration"]: _monde(r, "faux-site") for r in releves}

    def cellule(nom: str, cle: str) -> str:
        valeur = par_nom.get(nom, {}).get(cle)
        if isinstance(valeur, list):
            return "×".join(str(v) for v in valeur)
        if isinstance(valeur, dict):
            if "revele" in valeur or "renderer" in valeur:
                return str(valeur.get("revele") or valeur.get("renderer") or "—")
            return ", ".join(f"{nom_police} {'oui' if vu else 'non'}" for nom_police, vu in valeur.items())
        return str(valeur)

    for cle, etiquette in (
        ("langues", "`navigator.languages`"),
        ("ecran", "`screen` (l×h)"),
        ("fenetre", "fenêtre (extérieur, zone d'affichage)"),
        ("ua", "`navigator.userAgent`"),
        ("webdriver", "`navigator.webdriver`"),
        ("plugins", "`navigator.plugins.length`"),
        ("canvas", "empreinte canvas"),
        ("audio", "empreinte audio"),
        ("polices", "`document.fonts.check` (Helvetica, Arial, Monaco, Segoe UI)"),
        ("gpu", "WebGL `UNMASKED_RENDERER`"),
    ):
        lignes.append(
            f"| {etiquette} | {cellule('profil-headless', cle)} | {cellule('natif-headless', cle)} | "
            f"{cellule('profil-headful', cle)} | {cellule('natif-headful', cle)} |"
        )
    lignes += ["", "## Détail", ""]
    for r in releves:
        lignes.append(f"### {r['configuration']}")
        lignes.append("")
        lignes.append(f"- options : `{json.dumps(r['options'], ensure_ascii=False)}`")
        lignes.append(f"- durée : {r.get('duree_s', '?')} s")
        if "erreur" in r:
            lignes += ["", f"**La passe a échoué** : {r['erreur']}", ""]
            continue
        lignes.append(f"- navigateur : `{r.get('navigateur')}`")
        lignes.append(f"- configuration déclarée : `{json.dumps(r.get('configuration_declaree'), ensure_ascii=False)}`")
        profil = r.get("profil")
        if profil:
            lignes.append(
                f"- profil : `{profil['nom']}` (OS {profil['os']}, `Accept-Language` `{profil['accept_language']}`, "
                f"zone d'affichage {profil['viewport']['width']}×{profil['viewport']['height']}, écran "
                f"{profil['ecran'][0]}×{profil['ecran'][1]}, dpr {profil['device_pixel_ratio']})"
            )
        for page, lectures in r.get("pages", {}).items():
            lignes.append("")
            lignes.append(f"**{page}**")
            for monde in ("isole", "principal", "cdp"):
                etat = lectures.get(monde) or {}
                if "erreur" in etat:
                    lignes.append(f"- {monde} : **erreur** — {etat['erreur']}")
                    continue
                lignes.append(
                    f"- {monde} : profil `{etat.get('profil', {}).get('type')}` "
                    f"(dans window : {etat.get('profil', {}).get('dans')}), natif "
                    f"`{etat.get('natif', {}).get('type')}`, témoin `{etat.get('temoin', {}).get('type')}`, "
                    f"langues {etat.get('langues')}, écran {etat.get('ecran')}, fenêtre {etat.get('fenetre')}, "
                    f"webdriver {etat.get('webdriver')}, plugins {etat.get('plugins')}, canvas "
                    f"{etat.get('canvas')}, audio {etat.get('audio')}, polices {etat.get('polices')}, "
                    f"WebGL {(etat.get('gpu') or {}).get('revele')}"
                )
        lignes.append("")
    return "\n".join(lignes) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Mesure de l'injection des scripts de furtivité, page datée.")
    parser.add_argument("--sortie", default="docs/essais", help="dossier des deux fichiers (défaut docs/essais)")
    parser.add_argument("--date", default=None, help="date des fichiers (défaut : aujourd'hui)")
    parser.add_argument("--configuration", action="append", default=None, help="limiter à une configuration")
    args = parser.parse_args()
    date = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    dossier = Path(args.sortie)
    dossier.mkdir(parents=True, exist_ok=True)

    choisies = [c for c in CONFIGS if args.configuration is None or c[0] in args.configuration]
    releves = []
    for nom, options in choisies:
        print(f"… {nom}", flush=True)
        releves.append(mesurer(nom, options))

    avec = dossier / f"injection-furtivite-{date.isoformat()}.json"
    avec.write_text(json.dumps(releves, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    sans = dossier / f"injection-furtivite-{date.isoformat()}.md"
    sans.write_text(rendre_page(releves, date), encoding="utf-8")
    print(avec)
    print(sans)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
