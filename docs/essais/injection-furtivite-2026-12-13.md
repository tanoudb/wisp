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
| `navigator.languages` | es-ES×es | fr-FR×fr×en-US×en | fr-FR×fr | fr-FR×fr×en-US×en |
| `screen` (l×h) | 1512×982 | 800×600 | 1728×1117 | 1680×1050 |
| fenêtre (extérieur, zone d'affichage) | 1512×930×1512×902 | 756×556×756×469 | 1728×910×1728×882 | 1200×918×1200×831 |
| `navigator.userAgent` | Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36 | Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36 | Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36 | Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 |
| `navigator.webdriver` | False | False | False | False |
| `navigator.plugins.length` | 4 | 5 | 4 | 5 |
| empreinte canvas | 244237877 | 360232092 | 920878952 | 360232092 |
| empreinte audio | 139152091 | 670564137 | 780818061 | 670564137 |
| `document.fonts.check` (Helvetica, Arial, Monaco, Segoe UI) | Helvetica oui, Arial oui, Monaco oui, Segoe UI non | Helvetica oui, Arial oui, Monaco oui, Segoe UI oui | Helvetica oui, Arial oui, Monaco oui, Segoe UI non | Helvetica oui, Arial oui, Monaco oui, Segoe UI oui |
| WebGL `UNMASKED_RENDERER` | ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version) | ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version) | ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version) | ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version) |

## Détail

### profil-headless

- options : `{"headless": true}`
- durée : 2.8 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": false, "stockage_tiers_partitionne": true, "headless": true, "locale": "fr-FR", "viewport": "1920x1080", "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": false, "furtivite_canvas": true, "furtivite_webgl": true, "furtivite_audio": true, "furtivite_navigateur": true, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "webrtc_politique": "--webrtc-ip-handling-policy=disable_non_proxied_udp", "canal_sans_interface": "chromium", "profil": "profil-4ddc5e74", "profil_os": "macos", "profil_gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)", "profil_digest": "c49650b93ff7ea7d"}`
- profil : `profil-4ddc5e74` (OS macos, `Accept-Language` `es-ES,es;q=0.9,en-US;q=0.8,en;q=0.7`, zone d'affichage 1512×902, écran 1512×982, dpr 2.0)

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['es-ES', 'es', 'en-US', 'en'], écran [1512, 982], fenêtre [1514, 982, 1512, 902], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['es-ES', 'es'], écran [1512, 982], fenêtre [1512, 930, 1512, 902], webdriver False, plugins 4, canvas 244237877, audio 139152091, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['es-ES', 'es'], écran [1512, 982], fenêtre [1512, 930, 1512, 902], webdriver False, plugins 4, canvas 244237877, audio 139152091, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['es-ES', 'es', 'en-US', 'en'], écran [1512, 982], fenêtre [1514, 982, 1512, 902], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['es-ES', 'es'], écran [1512, 982], fenêtre [1512, 930, 1512, 902], webdriver False, plugins 4, canvas 244237877, audio 139152091, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['es-ES', 'es'], écran [1512, 982], fenêtre [1512, 930, 1512, 902], webdriver False, plugins 4, canvas 244237877, audio 139152091, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### profil-headful

- options : `{"headless": false}`
- durée : 2.3 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": false, "stockage_tiers_partitionne": true, "headless": false, "locale": "fr-FR", "viewport": "1920x1080", "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": false, "furtivite_canvas": true, "furtivite_webgl": true, "furtivite_audio": true, "furtivite_navigateur": true, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "webrtc_politique": "--webrtc-ip-handling-policy=disable_non_proxied_udp", "profil": "profil-0643cd1e", "profil_os": "macos", "profil_gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)", "profil_digest": "9fa71cd0340e760f"}`
- profil : `profil-0643cd1e` (OS macos, `Accept-Language` `fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7`, zone d'affichage 1728×1037, écran 1728×1117, dpr 2.0)

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [1728, 1117], fenêtre [1730, 962, 1728, 882], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr'], écran [1728, 1117], fenêtre [1728, 910, 1728, 882], webdriver False, plugins 4, canvas 920878952, audio 780818061, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr'], écran [1728, 1117], fenêtre [1728, 910, 1728, 882], webdriver False, plugins 4, canvas 920878952, audio 780818061, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [1728, 1117], fenêtre [1730, 962, 1728, 882], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr'], écran [1728, 1117], fenêtre [1728, 910, 1728, 882], webdriver False, plugins 4, canvas 920878952, audio 780818061, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr'], écran [1728, 1117], fenêtre [1728, 910, 1728, 882], webdriver False, plugins 4, canvas 920878952, audio 780818061, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### marqueur-headless

- options : `{"headless": true, "marqueur": true}`
- durée : 3.5 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": false, "stockage_tiers_partitionne": true, "headless": true, "locale": "fr-FR", "viewport": "1920x1080", "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": true, "furtivite_canvas": true, "furtivite_webgl": true, "furtivite_audio": true, "furtivite_navigateur": true, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "webrtc_politique": "--webrtc-ip-handling-policy=disable_non_proxied_udp", "canal_sans_interface": "chromium", "profil": "profil-1f520e36", "profil_os": "macos", "profil_gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)", "profil_digest": "78f62885852870bf"}`
- profil : `profil-1f520e36` (OS macos, `Accept-Language` `en-US,en;q=0.9`, zone d'affichage 1920×1080, écran 2560×1440, dpr 2.0)

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['en-US', 'en'], écran [2560, 1440], fenêtre [1922, 1160, 1920, 1080], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `object` (dans window : True), natif `undefined`, témoin `string`, langues ['en-US', 'en'], écran [2560, 1440], fenêtre [1920, 1108, 1920, 1080], webdriver False, plugins 4, canvas 425279044, audio 705018604, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `object` (dans window : True), natif `undefined`, témoin `string`, langues ['en-US', 'en'], écran [2560, 1440], fenêtre [1920, 1108, 1920, 1080], webdriver False, plugins 4, canvas 425279044, audio 705018604, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['en-US', 'en'], écran [2560, 1440], fenêtre [1922, 1160, 1920, 1080], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `object` (dans window : True), natif `undefined`, témoin `string`, langues ['en-US', 'en'], écran [2560, 1440], fenêtre [1920, 1108, 1920, 1080], webdriver False, plugins 4, canvas 425279044, audio 705018604, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `object` (dans window : True), natif `undefined`, témoin `string`, langues ['en-US', 'en'], écran [2560, 1440], fenêtre [1920, 1108, 1920, 1080], webdriver False, plugins 4, canvas 425279044, audio 705018604, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### marqueur-headful

- options : `{"headless": false, "marqueur": true}`
- durée : 2.5 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": false, "stockage_tiers_partitionne": true, "headless": false, "locale": "fr-FR", "viewport": "1920x1080", "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": true, "furtivite_canvas": true, "furtivite_webgl": true, "furtivite_audio": true, "furtivite_navigateur": true, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "webrtc_politique": "--webrtc-ip-handling-policy=disable_non_proxied_udp", "profil": "profil-f73eaa90", "profil_os": "macos", "profil_gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)", "profil_digest": "bad1070c06bbaf51"}`
- profil : `profil-f73eaa90` (OS macos, `Accept-Language` `es-ES,es;q=0.9,en-US;q=0.8,en;q=0.7`, zone d'affichage 1728×1037, écran 1728×1117, dpr 2.0)

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['es-ES', 'es', 'en-US', 'en'], écran [1728, 1117], fenêtre [1730, 962, 1728, 882], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `object` (dans window : True), natif `undefined`, témoin `string`, langues ['es-ES', 'es'], écran [1728, 1117], fenêtre [1728, 910, 1728, 882], webdriver False, plugins 4, canvas 786749555, audio 329726379, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `object` (dans window : True), natif `undefined`, témoin `string`, langues ['es-ES', 'es'], écran [1728, 1117], fenêtre [1728, 910, 1728, 882], webdriver False, plugins 4, canvas 786749555, audio 329726379, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['es-ES', 'es', 'en-US', 'en'], écran [1728, 1117], fenêtre [1730, 962, 1728, 882], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `object` (dans window : True), natif `undefined`, témoin `string`, langues ['es-ES', 'es'], écran [1728, 1117], fenêtre [1728, 910, 1728, 882], webdriver False, plugins 4, canvas 786749555, audio 329726379, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `object` (dans window : True), natif `undefined`, témoin `string`, langues ['es-ES', 'es'], écran [1728, 1117], fenêtre [1728, 910, 1728, 882], webdriver False, plugins 4, canvas 786749555, audio 329726379, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': False}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### natif-headless

- options : `{"headless": true, "identite_native": true}`
- durée : 2.4 s
- navigateur : `156.0.8078.4`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": null, "identite_native": true, "stockage_tiers_partitionne": true, "headless": true, "locale": null, "viewport": null, "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": false, "furtivite_canvas": false, "furtivite_webgl": false, "furtivite_audio": false, "furtivite_navigateur": false, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false, "canal_sans_interface": "chromium"}`

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [800, 600], fenêtre [756, 556, 756, 469], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

### natif-headful

- options : `{"headless": false, "identite_native": true, "channel": "chrome"}`
- durée : 2.0 s
- navigateur : `158.0.8127.108`
- configuration déclarée : `{"browser": "chromium-patchright", "channel": "chrome", "identite_native": true, "stockage_tiers_partitionne": true, "headless": false, "locale": null, "viewport": null, "simuler_souris": true, "simuler_frappe": true, "simuler_defilement": true, "lecture_humaine": false, "marqueur": false, "furtivite_canvas": false, "furtivite_webgl": false, "furtivite_audio": false, "furtivite_navigateur": false, "eviter_pieges": true, "interaction_post_page": true, "duree_pages_defi": "dispersee", "resoudre_defis": true, "bloquer_ressources": false, "verifier_tls": false}`

**faux-site**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 918, 1200, 831], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 918, 1200, 831], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 918, 1200, 831], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

**example.com**
- isole : profil `undefined` (dans window : False), natif `undefined`, témoin `undefined`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 918, 1200, 831], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- principal : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 918, 1200, 831], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)
- cdp : profil `undefined` (dans window : False), natif `undefined`, témoin `string`, langues ['fr-FR', 'fr', 'en-US', 'en'], écran [1680, 1050], fenêtre [1200, 918, 1200, 831], webdriver False, plugins 5, canvas 360232092, audio 670564137, polices {'Helvetica': True, 'Arial': True, 'Monaco': True, 'Segoe UI': True}, WebGL ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)

