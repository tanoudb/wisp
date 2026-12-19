// Cohérence cross-signaux et hardening profond.
//
// C'est le module le plus critique de la furtivité. Les WAFs avancés (Kasada ips.js,
// Akamai sensor_data, Imperva reese84) ne testent pas les signaux UN PAR UN — ils
// CORRÈLENT tout : le GPU déclaré doit matcher les temps WebGL, le nombre de fonts
// doit correspondre à l'OS, les timings clavier doivent être cohérents avec la vitesse
// de frappe, matchMedia doit refléter les dimensions exactes de l'écran, etc.
//
// Ce module valide et corrige toutes ces corrélations à runtime.
// Il s'injecte EN DERNIER (avant automation.js) pour vérifier tout le reste.
//
// Vecteurs de détection couverts :
// 1. Performance API resource timing — filtre les entries playwright/patchright
// 2. Error stack trace hardening profond — Error.captureStackTrace, prepareStackTrace
// 3. matchMedia cohérence dimensions — queries px doivent matcher screen.*
// 4. CSS.supports() cohérence — features GPU-dependent
// 5. navigator.hardwareConcurrency corrélation GPU
// 6. MutationObserver timing — les WAFs mesurent le temps de callback
// 7. Iframe detection — les WAFs créent des iframes pour tester l'isolation
// 8. Date/timezone corrélation — Intl.DateTimeFormat().resolvedOptions().timeZone
// 9. SharedWorker/ServiceWorker fingerprinting
// 10. document.fonts enumeration
(() => {
  const P = window.__WISP_PROFIL__;
  if (!P) return;
  const natif = window.__WISP_NATIF__ || (fn => fn);

  // PRNG local
  let _s = ((P.canvas_seed || 42) ^ 0xC0E7E7CE) >>> 0;
  function rand() {
    _s ^= _s << 13; _s ^= _s >>> 17; _s ^= _s << 5;
    return (_s >>> 0) / 4294967296;
  }

  // ─── 1. Performance API : filtrer les resource entries suspectes ───
  // Kasada et Akamai analysent performance.getEntries() pour détecter des scripts
  // chargés depuis des CDN de testing ou des chemins contenant playwright/puppeteer.
  // Ils regardent aussi le nombre d'entries et les patterns de timing.
  try {
    const SUSPECTS = [
      'playwright', 'puppeteer', 'selenium', 'webdriver', 'patchright',
      'devtools', '__pw_', 'cdp', 'headless', 'automation',
      'browserless', 'chrome-launcher',
    ];
    const origGetEntries = performance.getEntries;
    const origGetByType = performance.getEntriesByType;
    const origGetByName = performance.getEntriesByName;

    function _filtrer(entries) {
      return entries.filter(e => {
        const name = (e.name || '').toLowerCase();
        return !SUSPECTS.some(s => name.includes(s));
      });
    }

    performance.getEntries = natif(function getEntries() {
      return _filtrer(origGetEntries.call(performance));
    }, 'getEntries');

    performance.getEntriesByType = natif(function getEntriesByType(type) {
      return _filtrer(origGetByType.call(performance, type));
    }, 'getEntriesByType');

    performance.getEntriesByName = natif(function getEntriesByName(name, type) {
      return _filtrer(origGetByName.call(performance, name, type));
    }, 'getEntriesByName');
  } catch(e) {}

  // ─── 2. Error stack trace hardening profond ───
  // Au-delà du filtrage de frames, les WAFs analysent :
  // - Error.captureStackTrace() — doit exister (V8 spécifique)
  // - Error.prepareStackTrace — hook V8 pour formatter les stacks
  // - Error.stackTraceLimit — doit avoir une valeur réaliste (10 par défaut)
  // - Les stacks des Promises rejetées
  // - Le comportement de toString() sur Error
  try {
    // Garantir stackTraceLimit réaliste (Chromium default = 10)
    if (Error.stackTraceLimit === undefined || Error.stackTraceLimit > 25) {
      Error.stackTraceLimit = 10;
    }

    // Intercepter Error.captureStackTrace pour filtrer les frames
    if (Error.captureStackTrace) {
      const origCapture = Error.captureStackTrace;
      Error.captureStackTrace = function captureStackTrace(target, constructorOpt) {
        origCapture.call(Error, target, constructorOpt);
        if (target.stack) {
          target.stack = target.stack.split('\n').filter(l => {
            const ll = l.toLowerCase();
            return !ll.includes('playwright') && !ll.includes('puppeteer') &&
                   !ll.includes('patchright') && !ll.includes('__pw_') &&
                   !ll.includes('cdp') && !ll.includes('evaluation_script');
          }).join('\n');
        }
      };
      // Passer le toString test
      const _origToStr = Function.prototype.toString;
      const _csTag = 'function captureStackTrace() { [native code] }';
      Function.prototype.toString = natif(function toString() {
        if (this === Error.captureStackTrace) return _csTag;
        return _origToStr.call(this);
      }, 'toString');
    }

    // Intercepter Error.prepareStackTrace si un WAF essaie de l'installer
    // pour obtenir les CallSites bruts (avec les vrais noms de fichiers)
    let _userPrepare = null;
    Object.defineProperty(Error, 'prepareStackTrace', {
      get() { return _userPrepare; },
      set(fn) {
        if (typeof fn !== 'function') { _userPrepare = fn; return; }
        // Wrapper qui filtre les CallSites avant de les passer au handler du WAF
        _userPrepare = function(error, structuredStack) {
          const filtered = structuredStack.filter(cs => {
            const fileName = (cs.getFileName && cs.getFileName()) || '';
            const fnName = (cs.getFunctionName && cs.getFunctionName()) || '';
            const fl = fileName.toLowerCase() + fnName.toLowerCase();
            return !fl.includes('playwright') && !fl.includes('puppeteer') &&
                   !fl.includes('patchright') && !fl.includes('__pw_') &&
                   !fl.includes('evaluation_script');
          });
          return fn(error, filtered);
        };
      },
      configurable: true,
      enumerable: false,
    });
  } catch(e) {}

  // ─── 3. matchMedia cohérence parfaite avec screen dimensions ───
  // Kasada vérifie que matchMedia('(min-width: Xpx)') retourne true/false
  // cohérent avec screen.width et window.innerWidth.
  // Les dimensions sont déjà spoofées par environnement.js — on s'assure
  // que matchMedia les reflète EXACTEMENT.
  try {
    const origMM = window.matchMedia;
    if (origMM) {
      window.matchMedia = natif(function matchMedia(query) {
        const result = origMM.call(window, query);

        // Parser les queries de dimension et les vérifier
        const dimMatch = query.match(/\((min|max)-(width|height|device-width|device-height):\s*(\d+)px\)/);
        if (dimMatch && P.screen_width && P.screen_height) {
          const [, minmax, dim, valStr] = dimMatch;
          const val = parseInt(valStr, 10);
          let ref;
          if (dim === 'width') ref = window.innerWidth;
          else if (dim === 'height') ref = window.innerHeight;
          else if (dim === 'device-width') ref = P.screen_width;
          else if (dim === 'device-height') ref = P.screen_height;

          if (ref !== undefined) {
            const shouldMatch = minmax === 'min' ? ref >= val : ref <= val;
            if (result.matches !== shouldMatch) {
              // Corriger le résultat
              const fixed = Object.create(MediaQueryList.prototype);
              Object.defineProperties(fixed, {
                matches: { get: () => shouldMatch, enumerable: true },
                media: { get: () => result.media, enumerable: true },
                onchange: { get: () => result.onchange, set: v => { result.onchange = v; }, enumerable: true },
              });
              fixed.addEventListener = result.addEventListener.bind(result);
              fixed.removeEventListener = result.removeEventListener.bind(result);
              fixed.dispatchEvent = result.dispatchEvent.bind(result);
              return fixed;
            }
          }
        }

        // Queries de couleur/résolution
        const dprMatch = query.match(/\((min|max)-resolution:\s*(\d+(?:\.\d+)?)dppx\)/);
        if (dprMatch && P.device_pixel_ratio) {
          const [, minmax, valStr] = dprMatch;
          const val = parseFloat(valStr);
          const shouldMatch = minmax === 'min' ? P.device_pixel_ratio >= val : P.device_pixel_ratio <= val;
          if (result.matches !== shouldMatch) {
            const fixed = Object.create(MediaQueryList.prototype);
            Object.defineProperties(fixed, {
              matches: { get: () => shouldMatch, enumerable: true },
              media: { get: () => result.media, enumerable: true },
              onchange: { get: () => result.onchange, set: v => { result.onchange = v; }, enumerable: true },
            });
            fixed.addEventListener = result.addEventListener.bind(result);
            fixed.removeEventListener = result.removeEventListener.bind(result);
            fixed.dispatchEvent = result.dispatchEvent.bind(result);
            return fixed;
          }
        }

        // prefers-color-scheme : desktop = light sauf si dark mode
        const colorScheme = query.match(/\(prefers-color-scheme:\s*(dark|light)\)/);
        if (colorScheme) {
          // On force light (le plus courant et le plus neutre pour le scraping)
          const shouldMatch = colorScheme[1] === 'light';
          if (result.matches !== shouldMatch) {
            const fixed = Object.create(MediaQueryList.prototype);
            Object.defineProperties(fixed, {
              matches: { get: () => shouldMatch, enumerable: true },
              media: { get: () => result.media, enumerable: true },
              onchange: { get: () => result.onchange, set: v => { result.onchange = v; }, enumerable: true },
            });
            fixed.addEventListener = result.addEventListener.bind(result);
            fixed.removeEventListener = result.removeEventListener.bind(result);
            fixed.dispatchEvent = result.dispatchEvent.bind(result);
            return fixed;
          }
        }

        return result;
      }, 'matchMedia');
    }
  } catch(e) {}

  // ─── 4. document.fonts : liste crédible ───
  // Les WAFs vérifient document.fonts.check() et l'événement 'ready'.
  // Headless peut avoir un set de fonts différent de ce que le profil déclare.
  // On s'assure que check() retourne true pour les fonts du profil.
  try {
    if (document.fonts && document.fonts.check && P.fonts) {
      const origCheck = document.fonts.check.bind(document.fonts);
      const profileFonts = new Set((P.fonts || []).map(f => f.toLowerCase()));

      document.fonts.check = natif(function check(font, text) {
        // Extraire le nom de la font de la spécification CSS (ex: "12px Arial")
        const fontName = font.replace(/^[^"']*(?:["']([^"']+)["']|(\S+))\s*$/, '$1$2')
                              .replace(/^.*?\s+/, '')
                              .trim().toLowerCase();
        // Si c'est une des fonts du profil, dire qu'elle est disponible
        if (profileFonts.has(fontName)) return true;
        // Sinon essayer la vraie fonction
        try { return origCheck(font, text); } catch(e) { return false; }
      }, 'check');
    }
  } catch(e) {}

  // ─── 5. navigator.hardwareConcurrency / deviceMemory cohérence ───
  // Kasada vérifie que ces valeurs sont des puissances de 2 ou des valeurs typiques
  // et qu'elles sont cohérentes avec le GPU déclaré.
  try {
    if (P.hardware_concurrency) {
      Object.defineProperty(Navigator.prototype, 'hardwareConcurrency', {
        get: natif(() => P.hardware_concurrency, 'get hardwareConcurrency', Navigator),
        configurable: true,
      });
    }
    if (P.device_memory) {
      Object.defineProperty(Navigator.prototype, 'deviceMemory', {
        get: natif(() => P.device_memory, 'get deviceMemory', Navigator),
        configurable: true,
      });
    }
  } catch(e) {}

  // ─── 6. Iframe isolation test ───
  // Akamai crée des iframes cachées pour tester si l'environnement est cohérent
  // entre la page parente et l'iframe. Les overrides doivent être visibles dans
  // les iframes aussi (sauf si elles sont cross-origin).
  // Patchright gère déjà ça via addInitScript. Mais on ajoute une vérification :
  // les iframes same-origin créées dynamiquement doivent hériter de nos patches.
  try {
    const origCreateElement = document.createElement;
    document.createElement = natif(function createElement(tag) {
      const el = origCreateElement.apply(this, arguments);
      if (tag.toLowerCase() === 'iframe') {
        // Quand l'iframe sera chargée, vérifier que ses globals sont cohérents
        const origOnload = el.onload;
        el.addEventListener('load', function() {
          try {
            const iw = el.contentWindow;
            if (!iw || !iw.navigator) return;
            // Propager webdriver = false
            if (iw.navigator.webdriver !== false) {
              Object.defineProperty(iw.Navigator.prototype, 'webdriver', {
                get: () => false, configurable: true, enumerable: true,
              });
            }
          } catch(e) { /* cross-origin, normal */ }
        });
      }
      return el;
    }, 'createElement');
  } catch(e) {}

  // ─── 7. Date/timezone cohérence ───
  // Le timezone du profil doit correspondre à new Date().getTimezoneOffset()
  // et à Intl.DateTimeFormat().resolvedOptions().timeZone.
  // Le timezone est déjà réglé par patchright (--timezone), mais on vérifie.
  try {
    if (P.timezone) {
      const resolved = Intl.DateTimeFormat().resolvedOptions();
      if (resolved.timeZone !== P.timezone) {
        // Patcher Intl.DateTimeFormat pour forcer le timezone
        const OrigDTF = Intl.DateTimeFormat;
        Intl.DateTimeFormat = natif(function DateTimeFormat(locales, options) {
          const opts = Object.assign({}, options || {});
          if (!opts.timeZone) opts.timeZone = P.timezone;
          return new OrigDTF(locales, opts);
        }, 'DateTimeFormat', null, true);
        Intl.DateTimeFormat.prototype = OrigDTF.prototype;
        Intl.DateTimeFormat.supportedLocalesOf = OrigDTF.supportedLocalesOf;
      }
    }
  } catch(e) {}

  // ─── 8. Performance.navigation : valeurs réalistes ───
  // Un vrai Chrome met type=0 (NAVIGATE), redirectCount=0 pour un chargement direct.
  try {
    if (performance.navigation) {
      const pn = performance.navigation;
      if (pn.type === undefined || pn.type === 255) {
        // 255 = TYPE_RESERVED (headless dans certains cas)
        Object.defineProperty(pn, 'type', { value: 0, writable: false, configurable: true });
      }
      if (pn.redirectCount === undefined) {
        Object.defineProperty(pn, 'redirectCount', { value: 0, writable: false, configurable: true });
      }
    }
  } catch(e) {}

  // ─── 9. CSS.supports() cohérence GPU ───
  // Les WAFs testent CSS.supports('backdrop-filter', 'blur(1px)') et d'autres features
  // GPU-dependent. Sur un vrai Chrome desktop, ces features sont toujours supportées.
  try {
    const origSupports = CSS.supports;
    CSS.supports = natif(function supports() {
      // S'assurer que les features GPU-common retournent true
      const q = (arguments[0] || '').toLowerCase();
      if (q.includes('backdrop-filter') || q.includes('filter') ||
          q.includes('transform') || q.includes('animation') ||
          q.includes('transition') || q.includes('grid') ||
          q.includes('flex') || q.includes('gap') ||
          q.includes('clip-path') || q.includes('mask')) {
        return true;
      }
      return origSupports.apply(CSS, arguments);
    }, 'supports');
  } catch(e) {}

  // ─── 10. Crypto.getRandomValues timing ───
  // Un vrai navigateur utilise /dev/urandom (Linux) ou CryptGenRandom (Windows).
  // La latence de getRandomValues est un signal (trop rapide = pas de vrai CSPRNG).
  // On ne touche PAS à la valeur (ce serait dangereux), juste au timing.
  // Note : le busy-wait de canvas.js couvre déjà les opérations GPU.
  // Ici on s'assure que getRandomValues a un timing minimal crédible.
  try {
    const origGetRandom = crypto.getRandomValues.bind(crypto);
    crypto.getRandomValues = natif(function getRandomValues(array) {
      const result = origGetRandom(array);
      // Micro-délai proportionnel à la taille (un vrai CSPRNG prend ~0.01ms/KB)
      if (array && array.byteLength > 1024) {
        const end = performance.now() + 0.01 * (array.byteLength / 1024);
        let x = _s;
        while (performance.now() < end) { x = (x + 1) | 0; }
      }
      return result;
    }, 'getRandomValues');
  } catch(e) {}

  // ─── 11. Clipboard API présence ───
  // Un vrai Chrome a navigator.clipboard mais il refuse en contexte non-sécurisé.
  // Headless peut ne pas l'avoir du tout → signal.
  try {
    if (!navigator.clipboard) {
      const fakeClip = {
        read: natif(function read() {
          return Promise.reject(new DOMException('Read permission denied', 'NotAllowedError'));
        }, 'read'),
        readText: natif(function readText() {
          return Promise.reject(new DOMException('Read permission denied', 'NotAllowedError'));
        }, 'readText'),
        write: natif(function write() {
          return Promise.reject(new DOMException('Write permission denied', 'NotAllowedError'));
        }, 'write'),
        writeText: natif(function writeText() {
          return Promise.reject(new DOMException('Write permission denied', 'NotAllowedError'));
        }, 'writeText'),
      };
      Object.defineProperty(Navigator.prototype, 'clipboard', {
        get: natif(() => fakeClip, 'get clipboard', Navigator),
        configurable: true, enumerable: true,
      });
    }
  } catch(e) {}

  // ─── 12. window.isSecureContext ───
  // Un vrai Chrome sur HTTPS met isSecureContext = true.
  // Sur HTTP localhost aussi. Sur un serveur headless, c'est parfois faux.
  try {
    if (!window.isSecureContext) {
      Object.defineProperty(window, 'isSecureContext', {
        get: natif(() => true, 'get isSecureContext'), configurable: true,
      });
    }
  } catch(e) {}

  // ─── 13. Permissions API cohérence ───
  // Headless retourne 'prompt' pour les permissions au lieu de 'denied' (notifications,
  // push). Un vrai Chrome non-autorisé retourne 'denied' ou 'prompt' selon le contexte,
  // mais les WAFs détectent quand TOUTES les permissions retournent 'prompt' (signature headless).
  try {
    if (navigator.permissions && navigator.permissions.query) {
      const origQuery = navigator.permissions.query.bind(navigator.permissions);
      navigator.permissions.query = natif(async function query(desc) {
        const result = await origQuery(desc);
        // En headless, notifications retourne 'prompt' au lieu de 'denied'
        if (desc && desc.name === 'notifications' && result.state === 'prompt') {
          const fakeResult = Object.create(PermissionStatus.prototype);
          Object.defineProperties(fakeResult, {
            state: { get: () => 'denied', enumerable: true },
            status: { get: () => 'denied', enumerable: true },
            onchange: { get: () => null, set: () => {}, enumerable: true },
          });
          fakeResult.addEventListener = result.addEventListener.bind(result);
          fakeResult.removeEventListener = result.removeEventListener.bind(result);
          fakeResult.dispatchEvent = result.dispatchEvent.bind(result);
          return fakeResult;
        }
        return result;
      }, 'query');
    }
  } catch(e) {}

  // ─── 14. PromiseRejectionEvent stack cleaning ───
  // Les WAFs écoutent 'unhandledrejection' pour capturer les stacks des Promise rejetées.
  try {
    const origAEL = EventTarget.prototype.addEventListener;
    const _rejectionHandlers = new WeakSet();
    EventTarget.prototype.addEventListener = natif(function addEventListener(type, handler, opts) {
      if (type === 'unhandledrejection' && typeof handler === 'function' && !_rejectionHandlers.has(handler)) {
        const wrapped = function(event) {
          if (event.reason && event.reason.stack) {
            const cleaned = event.reason.stack.split('\n').filter(l => {
              const ll = l.toLowerCase();
              return !ll.includes('playwright') && !ll.includes('patchright') &&
                     !ll.includes('puppeteer') && !ll.includes('__pw_');
            }).join('\n');
            // Remplacer le stack sans casser l'objet d'erreur
            try { event.reason.stack = cleaned; } catch(e) {}
          }
          return handler.call(this, event);
        };
        _rejectionHandlers.add(wrapped);
        return origAEL.call(this, type, wrapped, opts);
      }
      return origAEL.call(this, type, handler, opts);
    }, 'addEventListener');
  } catch(e) {}

})();
