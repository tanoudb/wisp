# Injection des scripts de furtivité — mesure du 2026-12-13

Page générée par `scripts/mesure_injection_furtivite.py` à partir de `injection-furtivite-2026-12-13.json` : ne pas la retoucher à la main, relancer la mesure.

Les scripts de furtivité (`furtivite/*.js`) sont posés par un seul `add_init_script` du contexte ;
la question est de savoir s'ils **s'exécutent** dans le document, et dans quel monde JavaScript la
lecture les cherche. Patchright 1.64.4 ajoute `isolated_context` (`True` par défaut) à
`page.evaluate` : le défaut lit le monde **isolé** de la page, où aucune propriété de `window` posée
par un script d'init n'existe — ce n'est pas une preuve d'absence.

Les marqueurs du moteur (`window.__WISP_PROFIL__`, `window.__WISP_NATIF__`) sont supprimés à la fin du
bloc d'injection par `furtivite/automation.js`, exprès : aucun script du site ne doit lire l'empreinte.
`marqueur: true` (diagnostic, jamais une récolte) repose le profil **en dernier**, après ce ménage : le
marqueur présent dans le monde principal veut donc dire que tous les scripts ont tourné, dans l'ordre.

## Résumé

| configuration | page | profil (isolé) | profil (principal) | profil (CDP) | témoin (principal) |
| --- | --- | --- | --- | --- | --- |
| profil-headless | faux-site | `undefined` | `undefined` | `undefined` | `string` |
| profil-headless | example.com | `undefined` | `undefined` | `undefined` | `string` |
| profil-headful | faux-site | `undefined` | `undefined` | `undefined` | `string` |
| profil-headful | example.com | `undefined` | `undefined` | `undefined` | `string` |
| marqueur-headless | faux-site | `undefined` | `object` | `object` | `string` |
| marqueur-headless | example.com | `undefined` | `object` | `object` | `string` |
| marqueur-headful | faux-site | `undefined` | `object` | `object` | `string` |
| marqueur-headful | example.com | `undefined` | `object` | `object` | `string` |
| natif-headless | faux-site | `undefined` | `undefined` | `undefined` | `string` |
| natif-headless | example.com | `undefined` | `undefined` | `undefined` | `string` |
| natif-headful | faux-site | `undefined` | `undefined` | `undefined` | `string` |
| natif-headful | example.com | `undefined` | `undefined` | `undefined` | `string` |

## Ce que les scripts changent (monde principal)

La preuve de l'injection ne dépend pas des marqueurs du moteur : les scripts changent ce que la page
lit (`navigator.languages`, écran, fenêtre, canvas, WebGL, plugins). Comparaison du profil réécrit et
de l'identité native, sur le faux site local.

| valeur | profil (sans interface) | natif (sans interface) | profil (avec interface) | natif (avec interface) |
| --- | --- | --- | --- | --- |
| `navigator.languages` | en-US×en | fr-FR×fr×en-US×en | en-US×en | fr-FR×fr×en-US×en |
| `screen` (l×h) | 1728×1117 | 800×600 | 2560×1440 | 1680×1050 |
| fenêtre (extérieur, zone d'affichage) | 1728×1065×1728×1037 | 756×556×756×469 | 1920×910×1920×882 | 1200×919×1200×832 |
| `navigator.userAgent` | Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36 | Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36 | Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36 | Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 |
| `navigator.webdriver` | False | False | False | False |
| `navigator.plugins.length` | 4 | 5 | 4 | 5 |
| empreinte canvas | 860409661 | 360232092 | 618851936 | 360232092 |
| empreinte audio | 161859401 | 670564137 | 48089393 | 670564137 |
| `document.fonts.check` (Helvetica, Arial, Monaco, Segoe UI) | Helvetica oui, Arial oui, Monaco oui, Segoe UI non | Helvetica oui, Arial oui, Monaco oui, Segoe UI oui | Helvetica oui, Arial oui, Monaco oui, Segoe UI non | Helvetica oui, Arial oui, Monaco oui, Segoe UI oui |
| WebGL `UNMASKED_RENDERER` | ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version) | ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version) | ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version) | ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version) |

## Détail

### profil-headless

- options : `{"headless": true}`
- durée : 2.9 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": false, "stockage_tiers_partitionne": true, "headless": true, "locale": "fr-FR", "viewport": "1920x1080", "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": false, "furtivite_canvas": true, "furtivite_webgl": true, "furtivite_audio": true, "furtivite_navigateur": true, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "webrtc_politique": "--webrtc-ip-handling-policy=disable_non_proxied_udp", "canal_sans_interface": "chromium", "profil": "profil-6eadd912", "profil_os": "macos", "profil_gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)", "profil_digest": "179693c11014e8fb"}`
- profil : `profil-6eadd912` (OS macos, `Accept-Language` `en-US,en;q=0.9`, zone d'affichage 1728×1037, écran 1728×1117, dpr 2.0)

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1730, 1117, 1728, 1037], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1728, 1065, 1728, 1037], webdriver False, plugins 4, canvas 860409661, audio 161859401, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1728, 1065, 1728, 1037], webdriver False, plugins 4, canvas 860409661, audio 161859401, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1730, 1117, 1728, 1037], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1728, 1065, 1728, 1037], webdriver False, plugins 4, canvas 860409661, audio 161859401, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1728, 1065, 1728, 1037], webdriver False, plugins 4, canvas 860409661, audio 161859401, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### profil-headful

- options : `{"headless": false}`
- durée : 2.5 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": false, "stockage_tiers_partitionne": true, "headless": false, "locale": "fr-FR", "viewport": "1920x1080", "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": false, "furtivite_canvas": true, "furtivite_webgl": true, "furtivite_audio": true, "furtivite_navigateur": true, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "webrtc_politique": "--webrtc-ip-handling-policy=disable_non_proxied_udp", "profil": "profil-6e6a6091", "profil_os": "macos", "profil_gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)", "profil_digest": "23eea331b25ee114"}`
- profil : `profil-6e6a6091` (OS macos, `Accept-Language` `en-US,en;q=0.9`, zone d'affichage 1920×1080, écran 2560×1440, dpr 2.0)

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['en-US', 'en'], écran [2560, 1440], fenêtre [1922, 962, 1920, 882], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [2560, 1440], fenêtre [1920, 910, 1920, 882], webdriver False, plugins 4, canvas 618851936, audio 48089393, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [2560, 1440], fenêtre [1920, 910, 1920, 882], webdriver False, plugins 4, canvas 618851936, audio 48089393, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['en-US', 'en'], écran [2560, 1440], fenêtre [1922, 962, 1920, 882], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [2560, 1440], fenêtre [1920, 910, 1920, 882], webdriver False, plugins 4, canvas 618851936, audio 48089393, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [2560, 1440], fenêtre [1920, 910, 1920, 882], webdriver False, plugins 4, canvas 618851936, audio 48089393, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### marqueur-headless

- options : `{"headless": true, "marqueur": true}`
- durée : 3.1 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": false, "stockage_tiers_partitionne": true, "headless": true, "locale": "fr-FR", "viewport": "1920x1080", "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": true, "furtivite_canvas": true, "furtivite_webgl": true, "furtivite_audio": true, "furtivite_navigateur": true, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "webrtc_politique": "--webrtc-ip-handling-policy=disable_non_proxied_udp", "canal_sans_interface": "chromium", "profil": "profil-fb90976c", "profil_os": "macos", "profil_gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)", "profil_digest": "a6852fd2248ff0ff"}`
- profil : `profil-fb90976c` (OS macos, `Accept-Language` `de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7`, zone d'affichage 1728×1037, écran 1728×1117, dpr 2.0)

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['de-DE', 'de', 'en-US', 'en'], écran [1728, 1117], fenêtre [1730, 1117, 1728, 1037], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `object` (dans window : True), natif `undefined`, témoin `string`, lanques ['de-DE', 'de'], écran [1728, 1117], fenêtre [1728, 1065, 1728, 1037], webdriver False, plugins 4, canvas 452934989, audio 435434945, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `object` (dans window : True), natif `undefined`, témoin `string`, lanques ['de-DE', 'de'], écran [1728, 1117], fenêtre [1728, 1065, 1728, 1037], webdriver False, plugins 4, canvas 452934989, audio 435434945, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['de-DE', 'de', 'en-US', 'en'], écran [1728, 1117], fenêtre [1730, 1117, 1728, 1037], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `object` (dans window : True), natif `undefined`, témoin `string`, lanques ['de-DE', 'de'], écran [1728, 1117], fenêtre [1728, 1065, 1728, 1037], webdriver False, plugins 4, canvas 452934989, audio 435434945, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `object` (dans window : True), natif `undefined`, témoin `string`, lanques ['de-DE', 'de'], écran [1728, 1117], fenêtre [1728, 1065, 1728, 1037], webdriver False, plugins 4, canvas 452934989, audio 435434945, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### marqueur-headful

- options : `{"headless": false, "marqueur": true}`
- durée : 2.5 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": false, "stockage_tiers_partitionne": true, "headless": false, "locale": "fr-FR", "viewport": "1920x1080", "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": true, "furtivite_canvas": true, "furtivite_webgl": true, "furtivite_audio": true, "furtivite_navigateur": true, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "webrtc_politique": "--webrtc-ip-handling-policy=disable_non_proxied_udp", "profil": "profil-a42c475b", "profil_os": "macos", "profil_gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)", "profil_digest": "d17157a8b32beaa9"}`
- profil : `profil-a42c475b` (OS macos, `Accept-Language` `en-US,en;q=0.9`, zone d'affichage 1728×1037, écran 1728×1117, dpr 2.0)

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1730, 963, 1728, 883], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `object` (dans window : True), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1728, 911, 1728, 883], webdriver False, plugins 4, canvas 445177405, audio 523059533, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `object` (dans window : True), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1728, 911, 1728, 883], webdriver False, plugins 4, canvas 445177405, audio 523059533, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1730, 963, 1728, 883], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `object` (dans window : True), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1728, 911, 1728, 883], webdriver False, plugins 4, canvas 445177405, audio 523059533, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `object` (dans window : True), natif `undefined`, témoin `string`, lanques ['en-US', 'en'], écran [1728, 1117], fenêtre [1728, 911, 1728, 883], webdriver False, plugins 4, canvas 445177405, audio 523059533, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### natif-headless

- options : `{"headless": true, "identite_native": true}`
- durée : 3.0 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": true, "stockage_tiers_partitionne": true, "headless": true, "locale": null, "viewport": null, "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": false, "furtivite_canvas": false, "furtivite_webgl": false, "furtivite_audio": false, "furtivite_navigateur": false, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "canal_sans_interface": "chromium"}`

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### natif-headful

- options : `{"headless": false, "identite_native": true, "channel": "chrome"}`
- durée : 4.1 s
- navigateur : `158.0.8127.108`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": "chrome", "identite_native": true, "stockage_tiers_partitionne": true, "headless": false, "locale": null, "viewport": null, "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": false, "furtivite_canvas": false, "furtivite_webgl": false, "furtivite_audio": false, "furtivite_navigateur": false, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false}`

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 919, 1200, 832], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 919, 1200, 832], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 919, 1200, 832], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 919, 1200, 832], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 919, 1200, 832], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, lanques ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 919, 1200, 832], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

