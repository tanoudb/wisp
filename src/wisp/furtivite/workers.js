// Interception des Web Workers pour propager les patches navigator.
// Un Worker a son propre scope global : addInitScript ne s'y applique pas.
// Un détecteur peut lire hardwareConcurrency/deviceMemory/platform dans un Worker
// et comparer avec les valeurs du main thread — la moindre différence = bot.
//
// Stratégie : intercepter le constructeur Worker/SharedWorker, lire le script
// source via fetch, préfixer notre prologue, et créer un Blob URL à la place.
(() => {
  const P = window.__WISP_PROFIL__;
  if (!P) return;
  const natif = window.__WISP_NATIF__ || (fn => fn);

  // Langues comme sur le thread principal (navigateur.js) : [locale, base] gelées.
  const _langPrim = (P.locale || '').replace('_', '-');
  const _langBase = _langPrim.split('-')[0];
  const _langues = !_langPrim ? null : (_langPrim === _langBase ? [_langPrim] : [_langPrim, _langBase]);

  const PROLOGUE = `
(function() {
  var _hc = ${P.hardware_concurrency || 'undefined'};
  var _dm = ${P.device_memory || 'undefined'};
  var _pf = ${JSON.stringify(P.platform || '')};
  var _pn = ${JSON.stringify(P.platform_name || '')};
  var _langues = ${JSON.stringify(_langues)};
  var _brands = ${JSON.stringify(P.ua_brands || null)};
  var _fvl = ${JSON.stringify(P.ua_full_version_list || null)};
  var _pv = ${JSON.stringify(P.ua_platform_version || '')};
  var _tz = ${JSON.stringify(P.timezone || '')};
  var NP = Object.getPrototypeOf(navigator);
  var _copie = function(liste) { return liste.map(function(b) { return {brand: b.brand, version: b.version}; }); };
  if (_hc !== undefined) {
    Object.defineProperty(NP, 'hardwareConcurrency', {
      get: function() { return _hc; }, configurable: true, enumerable: true,
    });
    try { delete navigator.hardwareConcurrency; } catch(e) {}
  }
  if (_dm !== undefined) {
    Object.defineProperty(NP, 'deviceMemory', {
      get: function() { return _dm; }, configurable: true, enumerable: true,
    });
    try { delete navigator.deviceMemory; } catch(e) {}
  }
  if (_pf) {
    Object.defineProperty(NP, 'platform', {
      get: function() { return _pf; }, configurable: true,
    });
  }
  // languages / language : sinon un Worker révèle la langue native (fuite hasInconsistentWorkerValues).
  if (_langues) {
    var _lf = Object.freeze(_langues.slice());
    Object.defineProperty(NP, 'languages', { get: function() { return _lf; }, configurable: true, enumerable: true });
    Object.defineProperty(NP, 'language', { get: function() { return _lf[0]; }, configurable: true, enumerable: true });
  }
  // userAgentData : aligner marques / plateforme / versions sur la page (patch direct du prototype, pas de Proxy).
  try {
    var uad = navigator.userAgentData;
    if (uad) {
      var UAP = Object.getPrototypeOf(uad);
      if (_brands) {
        Object.defineProperty(UAP, 'brands', {
          get: function() { return _copie(_brands); }, configurable: true, enumerable: true,
        });
      }
      if (_pn) {
        Object.defineProperty(UAP, 'platform', {
          get: function() { return _pn; }, configurable: true, enumerable: true,
        });
      }
      var _origGHEV = uad.getHighEntropyValues.bind(uad);
      Object.defineProperty(UAP, 'getHighEntropyValues', {
        value: function(hints) {
          return _origGHEV(hints).then(function(r) {
            if (_brands) r.brands = _copie(_brands);
            if (_fvl) r.fullVersionList = _copie(_fvl);
            if (_pn) r.platform = _pn;
            if (_pv) r.platformVersion = _pv;
            return r;
          });
        }, writable: true, configurable: true,
      });
      if (typeof uad.toJSON === 'function') {
        var _origToJSON = uad.toJSON.bind(uad);
        Object.defineProperty(UAP, 'toJSON', {
          value: function() {
            var j = _origToJSON();
            if (_brands) j.brands = _copie(_brands);
            if (_pn) j.platform = _pn;
            return j;
          }, writable: true, configurable: true,
        });
      }
    }
  } catch(e) {}
  // Timezone : Playwright pose le timezone sur le contexte (main thread) mais pas dans les Workers.
  // Un détecteur qui lit new Date().getTimezoneOffset() dans un Worker voit le timezone réel de la machine.
  if (_tz) {
    try {
      var _OrigDTF = Intl.DateTimeFormat;
      Intl.DateTimeFormat = function(locales, options) {
        var o = Object.assign({}, options);
        if (!o.timeZone) o.timeZone = _tz;
        return new _OrigDTF(locales, o);
      };
      Intl.DateTimeFormat.prototype = _OrigDTF.prototype;
      Intl.DateTimeFormat.supportedLocalesOf = _OrigDTF.supportedLocalesOf;
    } catch(e) {}
  }
})();
`;

  const OrigWorker = window.Worker;
  if (!OrigWorker) return;

  // Tracker les blobs JS pour injecter le prologue dans les workers blob:
  const _blobRegistry = new Map();
  const _origCreateObjectURL = URL.createObjectURL;
  URL.createObjectURL = natif(function createObjectURL(obj) {
    const url = _origCreateObjectURL.call(URL, obj);
    if (obj instanceof Blob && /javascript/.test(obj.type)) {
      _blobRegistry.set(url, obj);
    }
    return url;
  }, 'createObjectURL');
  const _origRevokeObjectURL = URL.revokeObjectURL;
  URL.revokeObjectURL = natif(function revokeObjectURL(url) {
    _blobRegistry.delete(url);
    return _origRevokeObjectURL.call(URL, url);
  }, 'revokeObjectURL');

  function _patchedWorker(scriptURL, options) {
    if (scriptURL instanceof URL) scriptURL = scriptURL.href;
    if (typeof scriptURL !== 'string') return new OrigWorker(scriptURL, options);

    if (options && options.type === 'module') {
      const wrapper = `${PROLOGUE}\nimport ${JSON.stringify(scriptURL)};`;
      const blob = new Blob([wrapper], {type: 'application/javascript'});
      const blobURL = _origCreateObjectURL.call(URL, blob);
      return new OrigWorker(blobURL, options);
    }

    if (scriptURL.startsWith('blob:')) {
      const origBlob = _blobRegistry.get(scriptURL);
      if (origBlob) {
        const patched = new Blob([PROLOGUE + '\n', origBlob], {type: 'application/javascript'});
        const newURL = _origCreateObjectURL.call(URL, patched);
        return new OrigWorker(newURL, options);
      }
      try {
        const xhr = new XMLHttpRequest();
        xhr.open('GET', scriptURL, false);
        xhr.send();
        if (xhr.status === 200) {
          const patched = PROLOGUE + '\n' + xhr.responseText;
          const blob = new Blob([patched], {type: 'application/javascript'});
          const newURL = _origCreateObjectURL.call(URL, blob);
          return new OrigWorker(newURL, options);
        }
      } catch(e) {}
      return new OrigWorker(scriptURL, options);
    }

    const importWrapper = PROLOGUE + '\nimportScripts(' + JSON.stringify(scriptURL) + ');';
    const blob = new Blob([importWrapper], {type: 'application/javascript'});
    const blobURL = _origCreateObjectURL.call(URL, blob);
    return new OrigWorker(blobURL, options);
  }

  window.Worker = natif(function Worker(scriptURL, options) {
    return _patchedWorker(scriptURL, options);
  }, 'Worker', null, true);
  window.Worker.prototype = OrigWorker.prototype;

  const OrigShared = window.SharedWorker;
  if (OrigShared) {
    window.SharedWorker = natif(function SharedWorker(scriptURL, options) {
      if (scriptURL instanceof URL) scriptURL = scriptURL.href;
      if (typeof scriptURL !== 'string') return new OrigShared(scriptURL, options);

      if (options && typeof options === 'object' && options.type === 'module') {
        const wrapper = `${PROLOGUE}\nimport ${JSON.stringify(scriptURL)};`;
        const blob = new Blob([wrapper], {type: 'application/javascript'});
        const blobURL = URL.createObjectURL(blob);
        return new OrigShared(blobURL, options);
      }

      const importWrapper = PROLOGUE + '\nimportScripts(' + JSON.stringify(scriptURL) + ');';
      const blob = new Blob([importWrapper], {type: 'application/javascript'});
      const blobURL = URL.createObjectURL(blob);
      return new OrigShared(blobURL, options);
    }, 'SharedWorker', null, true);
    window.SharedWorker.prototype = OrigShared.prototype;
  }
})();
