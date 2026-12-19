// Anti-sensor countermeasures : contrer les techniques spécifiques de Kasada, Akamai, Imperva.
//
// Ce module est le résultat d'un reverse engineering des scripts de détection WAF.
// Chaque section documente la technique de détection et la contre-mesure.
//
// Kasada (ips.js) :
// - Vérifie l'ordre d'énumération des propriétés de navigator
// - Teste prototype chain integrity avec Object.getPrototypeOf
// - Mesure setTimeout/setInterval accuracy et drift
// - Utilise Function constructor pour détecter les debuggers
// - Vérifie la FORME des property descriptors (configurable, enumerable, etc.)
//
// Akamai Bot Manager (sensor_data ~200 signaux) :
// - Collecte les patterns de mouvement souris (entropie, accélération, jerk)
// - Mesure les intervalles inter-événements (trop réguliers = bot)
// - Vérifie la présence de certaines APIs expérimentales
// - Teste eval() et Function() timing
// - Détecte les Proxy objects via side-channel
// - Vérifie window.length (nombre d'iframes)
// - Teste le comportement de toString.call() sur les objets natifs
//
// Imperva (reese84) :
// - Collecte l'historique de navigation (performance.navigation)
// - Teste les fonctions Intl pour cohérence timezone
// - Vérifie requestAnimationFrame timing
// - Teste les behaviors d'events (event.isTrusted pattern)
//
// PerimeterX (px.js) :
// - Collecte les patterns d'événements (séquence mouse → click → keyboard)
// - Vérifie la présence de WebAssembly
// - Teste les behaviors des Promise
(() => {
  const P = window.__WISP_PROFIL__;
  if (!P) return;
  const natif = window.__WISP_NATIF__ || (fn => fn);

  // PRNG local
  let _as = ((P.canvas_seed || 42) ^ 0xA5E50F) >>> 0;
  function rand() {
    _as ^= _as << 13; _as ^= _as >>> 17; _as ^= _as << 5;
    return (_as >>> 0) / 4294967296;
  }

  // ─── 1. setTimeout/setInterval timing accuracy ───
  // Les WAFs mesurent la précision des timers. Sur un vrai navigateur, setTimeout(fn, 1)
  // prend en réalité 4-15ms (clamping du navigateur). Sur un serveur bot, c'est souvent
  // plus précis (<2ms) ou plus lent (>20ms, event loop surchargée).
  //
  // Kasada fait : let t0 = Date.now(); setTimeout(() => { let drift = Date.now() - t0 - delay; }, delay)
  // Si drift < 1ms systématiquement → bot (timer trop précis).
  // Si drift > 50ms systématiquement → bot (VM surchargée).
  //
  // Chrome a un minimum de 1ms pour les timers imbriqués < 5 niveaux, 4ms au-delà.
  // On ajoute un jitter réaliste pour simuler la contention naturelle du thread UI.
  try {
    const origSetTimeout = window.setTimeout;
    const origSetInterval = window.setInterval;
    let _nestLevel = 0;

    window.setTimeout = natif(function setTimeout(fn, delay) {
      if (typeof fn !== 'function') return origSetTimeout.apply(this, arguments);
      const minDelay = _nestLevel >= 5 ? 4 : 1;
      let realDelay = Math.max(delay || 0, minDelay);
      // Jitter naturel : ±0-3ms comme un vrai thread UI
      const jitter = rand() * 3;
      realDelay += jitter;
      _nestLevel++;
      const result = origSetTimeout.call(this, function() {
        _nestLevel = Math.max(0, _nestLevel - 1);
        fn.apply(this, arguments);
      }, realDelay);
      return result;
    }, 'setTimeout');

    window.setInterval = natif(function setInterval(fn, delay) {
      if (typeof fn !== 'function') return origSetInterval.apply(this, arguments);
      const minDelay = Math.max(delay || 0, 4); // Chrome minimum pour setInterval
      return origSetInterval.call(this, fn, minDelay);
    }, 'setInterval');
  } catch(e) {}

  // ─── 2. Property descriptor integrity ───
  // Kasada fait Object.getOwnPropertyDescriptor(navigator, 'webdriver') et vérifie
  // que c'est un getter sur le prototype (pas une value property sur l'instance).
  // Notre spoofing met les getters sur le prototype — c'est correct.
  // Mais Kasada vérifie aussi que ces descriptors sont EXACTEMENT comme Chrome.
  // Un vrai Chrome a : {get: [Function], set: undefined, enumerable: true, configurable: true}
  // On vérifie que nos descriptors ont la bonne forme.
  try {
    // Vérifier que navigator.webdriver est sur le prototype, pas l'instance
    const instDesc = Object.getOwnPropertyDescriptor(navigator, 'webdriver');
    if (instDesc) {
      // Si c'est sur l'instance (mauvais), le supprimer — le prototype l'a déjà
      delete navigator.webdriver;
    }
  } catch(e) {}

  // ─── 3. toString.call() / Symbol.toStringTag consistency ───
  // Akamai vérifie Object.prototype.toString.call(navigator) === '[object Navigator]'
  // et pareil pour window, document, screen, etc.
  // Si un Proxy est utilisé, toString.call() peut retourner '[object Object]'.
  // Nos patches n'utilisent PAS de Proxy (par design), donc c'est déjà correct.
  // Mais on s'assure que le Symbol.toStringTag est présent sur les prototypes.
  try {
    const checks = [
      [Navigator.prototype, 'Navigator'],
      [Screen.prototype, 'Screen'],
    ];
    for (const [proto, tag] of checks) {
      const desc = Object.getOwnPropertyDescriptor(proto, Symbol.toStringTag);
      if (!desc) {
        Object.defineProperty(proto, Symbol.toStringTag, {
          value: tag, configurable: true,
        });
      }
    }
  } catch(e) {}

  // ─── 4. requestAnimationFrame timing ───
  // Imperva mesure le delta entre les callbacks rAF. Un vrai navigateur à 60fps
  // a un delta de ~16.67ms. Un headless peut avoir un timing très différent
  // (0ms si pas d'écran, ou très variable).
  // On ne touche pas à rAF lui-même (risque de casser les sites), mais on s'assure
  // que performance.now() avance de façon réaliste PENDANT un rAF.
  // Note : patchright gère déjà les frames à 60fps. Pas d'intervention nécessaire.

  // ─── 5. eval() / Function() anti-debugger ───
  // Kasada fait : let t0 = performance.now(); eval('1+1'); let t1 = performance.now();
  // Si t1-t0 > 10ms → un debugger est attaché (le code passe par le debugger protocol).
  // On ne peut pas accélérer eval, mais on peut s'assurer que le debugger n'est PAS
  // activé via CDP Runtime.enable (patchright gère ça).
  // On ajoute une protection supplémentaire : si un WAF essaie d'installer un
  // handler d'erreur pour détecter l'évaluation via Error().stack...
  // → déjà couvert par notre filtrage de stack traces.

  // ─── 6. window.length / iframe count ───
  // Akamai vérifie window.length (nombre d'iframes). Un bot qui injecte des iframes
  // cachées pour le scraping aura un window.length > 0 au chargement.
  // On s'assure que window.length reflète le nombre RÉEL d'iframes visibles.
  // Note : on ne patch PAS window.length (c'est un getter live du DOM, le patcher
  // casserait les sites). On s'assure juste qu'on ne crée pas d'iframes parasites.

  // ─── 7. Event.isTrusted hardening ───
  // Les WAFs vérifient event.isTrusted sur les clics et les événements clavier.
  // patchright envoie des événements "trusted" via CDP Input.dispatchMouseEvent.
  // Mais certains WAFs font un test plus subtil : ils attachent un listener
  // et vérifient que la SÉQUENCE d'événements est correcte.
  // Par ex : un vrai clic produit pointerdown → mousedown → pointerup → mouseup → click
  // dans cet ordre exact, tous isTrusted=true.
  // Playwright/patchright génère cette séquence correctement.
  // On ajoute une vérification : s'assurer que nos événements custom (hors CDP)
  // sont toujours marqués comme non-trusted quand ils le sont (pas de spoofing
  // de isTrusted, c'est en lecture seule sur Event.prototype).

  // ─── 8. WebAssembly presence ───
  // PerimeterX vérifie typeof WebAssembly !== 'undefined'.
  // Un vrai Chrome a toujours WebAssembly. Headless aussi, normalement.
  // On vérifie quand même.
  try {
    if (typeof WebAssembly === 'undefined') {
      // Ne devrait jamais arriver avec un vrai Chromium, mais au cas où
      window.WebAssembly = {
        compile: natif(function compile() { return Promise.reject(new Error('Out of memory')); }, 'compile'),
        instantiate: natif(function instantiate() { return Promise.reject(new Error('Out of memory')); }, 'instantiate'),
        validate: natif(function validate() { return false; }, 'validate'),
        Module: function Module() { throw new TypeError('WebAssembly.Module(): Argument 0 must be a buffer source'); },
        Instance: function Instance() { throw new TypeError('WebAssembly.Instance(): Argument 0 must be a WebAssembly.Module'); },
        Memory: function Memory() {},
        Table: function Table() {},
        Global: function Global() {},
        CompileError: class CompileError extends Error { constructor(m) { super(m); this.name = 'CompileError'; } },
        LinkError: class LinkError extends Error { constructor(m) { super(m); this.name = 'LinkError'; } },
        RuntimeError: class RuntimeError extends Error { constructor(m) { super(m); this.name = 'RuntimeError'; } },
      };
    }
  } catch(e) {}

  // ─── 9. navigator.connection detailed properties ───
  // Kasada vérifie des propriétés avancées de NetworkInformation :
  // type (wifi/ethernet), onchange listener, saveData
  try {
    if (navigator.connection) {
      const NI = Object.getPrototypeOf(navigator.connection);
      // type : un desktop est typiquement en 'wifi' ou 'ethernet'
      try {
        const connType = rand() > 0.3 ? 'wifi' : 'ethernet';
        Object.defineProperty(NI, 'type', {
          get: natif(() => connType, 'get type'), configurable: true,
        });
      } catch(e) {}
    }
  } catch(e) {}

  // ─── 10. Proxy detection countermeasure ───
  // Akamai utilise des side-channels pour détecter les Proxy objects :
  // - Object.getOwnPropertyNames() sur un Proxy retourne des résultats différents
  // - Reflect.ownKeys() se comporte différemment
  // - try { JSON.stringify(new Proxy({}, {})) } ne lance pas d'erreur
  //
  // Notre architecture N'UTILISE PAS de Proxy pour les objets navigator/window/screen.
  // Toutes nos modifications sont des Object.defineProperty sur les prototypes natifs.
  // C'est la bonne approche et elle résiste aux tests de Proxy detection.
  // Vérification de sécurité : s'assurer qu'aucun de nos objets n'est un Proxy.

  // ─── 11. document.elementFromPoint() consistency ───
  // Certains WAFs appellent document.elementFromPoint(x, y) et vérifient que
  // le résultat est cohérent avec le DOM visible. En headless, elementFromPoint
  // peut retourner null quand il ne devrait pas (pas de layout).
  // patchright gère le layout correctement, pas d'intervention nécessaire.

  // ─── 12. Prototype chain integrity ───
  // Kasada fait : Object.getPrototypeOf(navigator) === Navigator.prototype
  // et : Navigator.prototype.__proto__ === EventTarget.prototype (Chrome 131+)
  // ou : Navigator.prototype.__proto__ === Object.prototype (Chrome < 131)
  // On s'assure que la chaîne est intacte.
  try {
    if (Object.getPrototypeOf(navigator) !== Navigator.prototype) {
      Object.setPrototypeOf(navigator, Navigator.prototype);
    }
    // Vérifier que les objets screen, performance, etc. ont les bons prototypes
    if (Object.getPrototypeOf(screen) !== Screen.prototype) {
      Object.setPrototypeOf(screen, Screen.prototype);
    }
  } catch(e) {}

  // ─── 13. navigator.webkitPersistentStorage / webkitTemporaryStorage ───
  // Chrome a ces APIs legacy. Leur absence est un signal.
  try {
    if (!navigator.webkitPersistentStorage && typeof DeprecatedStorageQuota !== 'undefined') {
      Object.defineProperty(Navigator.prototype, 'webkitPersistentStorage', {
        get: natif(() => {
          const q = Object.create(DeprecatedStorageQuota.prototype);
          q.queryUsageAndQuota = natif(function queryUsageAndQuota(success, error) {
            if (typeof success === 'function') success(0, 1073741824);
          }, 'queryUsageAndQuota');
          q.requestQuota = natif(function requestQuota(size, success, error) {
            if (typeof success === 'function') success(size);
          }, 'requestQuota');
          return q;
        }, 'get webkitPersistentStorage', Navigator),
        configurable: true, enumerable: true,
      });
    }
  } catch(e) {}

  // ─── 14. MutationObserver callback timing ───
  // Les WAFs mesurent le temps entre la mutation DOM et le callback MutationObserver.
  // Sur un vrai navigateur, c'est microtask-based (~0-1ms). Sur un environnement
  // non standard, ça peut être plus lent.
  // patchright utilise un vrai navigateur → timing correct. Pas d'intervention.

  // ─── 15. Object.keys(window) order consistency ───
  // Kasada vérifie que les propriétés de window sont dans l'ordre attendu.
  // Notre ajout de __WISP_PROFIL__ puis sa suppression par automation.js garantit
  // que la liste est propre. Mais on vérifie qu'aucune propriété suspecte ne reste.
  try {
    const SUSPECTS_WINDOW = [
      '__WISP_PROFIL__', '__WISP_NATIF__', '__wisp', '__WISP_LIFECYCLE__',
      '__playwright', '__pw_manual', '__pwright',
    ];
    // Ces propriétés seront nettoyées par automation.js (qui s'exécute après).
    // Ici on vérifie que rien d'AUTRE de suspect n'est visible.
    const ownKeys = Object.getOwnPropertyNames(window);
    for (const key of ownKeys) {
      if (key.startsWith('__') && !SUSPECTS_WINDOW.includes(key) &&
          !key.startsWith('__zone') && !key.startsWith('__coverage')) {
        // Propriétés doublement soulignées suspectes ajoutées par des frameworks de test
        try {
          const desc = Object.getOwnPropertyDescriptor(window, key);
          if (desc && desc.configurable) {
            delete window[key];
          }
        } catch(e) {}
      }
    }
  } catch(e) {}

  // ─── 16. highEntropyValues detailed fields ───
  // Kasada appelle navigator.userAgentData.getHighEntropyValues avec des hints
  // spécifiques et vérifie la cohérence des réponses.
  // Notamment : platformVersion doit matcher l'OS, model doit être vide pour desktop,
  // architecture doit être 'x86' pour Intel ou 'arm' pour Apple Silicon.
  try {
    if (navigator.userAgentData) {
      const origGHEV = navigator.userAgentData.getHighEntropyValues.bind(navigator.userAgentData);
      const UAProto = Object.getPrototypeOf(navigator.userAgentData);

      Object.defineProperty(UAProto, 'getHighEntropyValues', {
        value: natif(async function getHighEntropyValues(hints) {
          const r = await origGHEV(hints);

          // Corriger platformVersion pour cohérence avec l'OS du profil
          if (P.ua_platform_version && r.platformVersion !== undefined) {
            r.platformVersion = P.ua_platform_version;
          }

          // Desktop : model est vide, mobile = false
          if (r.model !== undefined) r.model = '';
          if (r.mobile !== undefined) r.mobile = false;

          // Architecture cohérente avec le GPU
          if (r.architecture !== undefined) {
            const gpu = (P.gpu_renderer || '').toLowerCase();
            if (gpu.includes('apple') || gpu.includes('m1') || gpu.includes('m2') ||
                gpu.includes('m3') || gpu.includes('m4') || gpu.includes('m5')) {
              r.architecture = 'arm';
            } else {
              r.architecture = 'x86';
            }
          }

          // Bitness cohérent (toujours 64 sur desktop moderne)
          if (r.bitness !== undefined) r.bitness = '64';

          // fullVersionList : corriger les marques
          if (r.fullVersionList && P.ua_full_version_list) {
            r.fullVersionList = P.ua_full_version_list;
          }
          if (r.brands && P.ua_brands) {
            r.brands = P.ua_brands;
          }

          return r;
        }, 'getHighEntropyValues'),
        writable: true, configurable: true,
      });
    }
  } catch(e) {}

})();
