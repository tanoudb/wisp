// PointerEvent hardening : getCoalescedEvents(), getPredictedEvents(), pressure/tilt.
// Les WAF modernes (DataDome, Akamai, PerimeterX) vérifient que les événements pointeur
// contiennent des événements coalescés — seul le hardware réel en produit. Playwright/Patchright
// envoie des PointerEvent synthétiques dont getCoalescedEvents() retourne un tableau VIDE.
// Ce script intercepte les listeners de pointermove et injecte des événements coalescés
// réalistes entre les positions successives, avec pression, taille et timing crédibles.
(() => {
  const natif = window.__WISP_NATIF__ || (fn => fn);

  // ── État : dernière position connue du pointeur ──────────────────
  let _lastX = -1, _lastY = -1, _lastT = 0;

  // ── PRNG léger pour le jitter ────────────────────────────────────
  const P = window.__WISP_PROFIL__;
  let _seed = ((P && P.canvas_seed) || 31337) >>> 0;
  function _xr() {
    _seed ^= _seed << 13;
    _seed ^= _seed >>> 17;
    _seed ^= _seed << 5;
    return (_seed >>> 0) / 0xFFFFFFFF;
  }

  // ── Génération d'événements coalescés réalistes ──────────────────
  // Un vrai mouvement de souris à 1000 Hz produit 8-16 points coalescés
  // entre deux rafraîchissements écran (60 Hz → ~16.7ms entre frames).
  // On interpole entre la position précédente et l'actuelle.
  function _genererCoalesced(evt) {
    const dx = evt.clientX - _lastX;
    const dy = evt.clientY - _lastY;
    const dist = Math.sqrt(dx * dx + dy * dy);

    // Pas de coalescence si premier événement ou très petit mouvement
    if (_lastX < 0 || dist < 2) return [evt];

    // Nombre de points proportionnel à la distance (souris 1000 Hz, écran 60 Hz)
    // Typiquement 4-16 points, plafonné à 20
    const dt = evt.timeStamp - _lastT;
    const count = Math.max(2, Math.min(20, Math.round(dist / 3 + _xr() * 3)));
    const coalesced = [];

    for (let i = 1; i <= count; i++) {
      const t = i / (count + 1);
      // Interpolation linéaire + micro-jitter (±0.3px)
      const cx = _lastX + dx * t + (_xr() - 0.5) * 0.6;
      const cy = _lastY + dy * t + (_xr() - 0.5) * 0.6;
      const ct = evt.timeStamp - dt * (1 - t);

      coalesced.push(new PointerEvent('pointermove', {
        clientX: cx,
        clientY: cy,
        screenX: cx + (window.screenX || 0),
        screenY: cy + (window.screenY || 0),
        pageX: cx + window.scrollX,
        pageY: cy + window.scrollY,
        movementX: i === 1 ? (cx - _lastX) : (cx - coalesced[i - 2].clientX),
        movementY: i === 1 ? (cy - _lastY) : (cy - coalesced[i - 2].clientY),
        pointerId: evt.pointerId,
        pointerType: evt.pointerType || 'mouse',
        pressure: 0.5,
        width: 1,
        height: 1,
        tiltX: 0,
        tiltY: 0,
        isPrimary: true,
        bubbles: true,
        cancelable: true,
      }));
    }

    return coalesced;
  }

  // ── Override getCoalescedEvents / getPredictedEvents ──────────────
  // Stratégie : on stocke les événements coalescés générés dans une WeakMap
  // indexée par l'événement original, et on remplace les méthodes sur le prototype.
  const _coalescedMap = new WeakMap();
  const _predictedMap = new WeakMap();

  // Préparer les coalescés pour chaque pointermove entrant
  const _origAddEventListener = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = natif(function addEventListener(type, listener, opts) {
    if (type === 'pointermove' && typeof listener === 'function') {
      const wrappedListener = function(evt) {
        if (!_coalescedMap.has(evt)) {
          const coalesced = _genererCoalesced(evt);
          _coalescedMap.set(evt, coalesced);

          // Prédiction : 1-2 points extrapolés au-delà de la position actuelle
          const predicted = [];
          if (_lastX >= 0) {
            const vx = evt.clientX - _lastX;
            const vy = evt.clientY - _lastY;
            const pCount = 1 + Math.round(_xr());
            for (let i = 1; i <= pCount; i++) {
              predicted.push(new PointerEvent('pointermove', {
                clientX: evt.clientX + vx * i * 0.3,
                clientY: evt.clientY + vy * i * 0.3,
                pointerId: evt.pointerId,
                pointerType: evt.pointerType || 'mouse',
                pressure: 0.5,
                width: 1,
                height: 1,
                isPrimary: true,
                bubbles: true,
              }));
            }
          }
          _predictedMap.set(evt, predicted);

          // Mettre à jour l'état
          _lastX = evt.clientX;
          _lastY = evt.clientY;
          _lastT = evt.timeStamp;
        }
        return listener.call(this, evt);
      };
      return _origAddEventListener.call(this, type, wrappedListener, opts);
    }
    return _origAddEventListener.call(this, type, listener, opts);
  }, 'addEventListener');

  // Intercepter aussi onpointermove (affectation directe)
  const _origOnPointerMove = Object.getOwnPropertyDescriptor(
    HTMLElement.prototype, 'onpointermove'
  ) || Object.getOwnPropertyDescriptor(Element.prototype, 'onpointermove')
    || Object.getOwnPropertyDescriptor(Document.prototype, 'onpointermove');

  // ── Override des méthodes sur PointerEvent.prototype ─────────────
  if (typeof PointerEvent !== 'undefined') {
    const origGetCoalesced = PointerEvent.prototype.getCoalescedEvents;
    const origGetPredicted = PointerEvent.prototype.getPredictedEvents;

    PointerEvent.prototype.getCoalescedEvents = natif(function getCoalescedEvents() {
      const stored = _coalescedMap.get(this);
      if (stored && stored.length > 0) return stored;
      // Fallback : retourner l'événement lui-même (mieux qu'un tableau vide)
      if (origGetCoalesced) {
        const orig = origGetCoalesced.call(this);
        if (orig && orig.length > 0) return orig;
      }
      return [this];
    }, 'getCoalescedEvents');

    PointerEvent.prototype.getPredictedEvents = natif(function getPredictedEvents() {
      const stored = _predictedMap.get(this);
      if (stored) return stored;
      if (origGetPredicted) return origGetPredicted.call(this);
      return [];
    }, 'getPredictedEvents');
  }

  // ── Patch des propriétés PointerEvent par défaut ─────────────────
  // Les événements synthétiques de Playwright ont pressure=0, width=0, height=0.
  // Un vrai clic souris : pressure=0.5, width=1, height=1, tiltX/Y=0.
  // On intercepte le constructeur pour forcer les bonnes valeurs par défaut.
  if (typeof PointerEvent !== 'undefined') {
    const OrigPE = PointerEvent;
    const PatchedPE = natif(function PointerEvent(type, init) {
      if (init && (init.pointerType === 'mouse' || !init.pointerType)) {
        // Ne forcer que si les valeurs sont les défauts synthétiques
        if (init.pressure === undefined || init.pressure === 0) {
          init = Object.assign({}, init, {
            pressure: (type === 'pointerdown' || type === 'pointermove') ? 0.5 : 0,
          });
        }
        if (init.width === undefined || init.width === 0) {
          init = Object.assign({}, init, {width: 1});
        }
        if (init.height === undefined || init.height === 0) {
          init = Object.assign({}, init, {height: 1});
        }
      }
      return new OrigPE(type, init);
    }, 'PointerEvent', null, true);
    PatchedPE.prototype = OrigPE.prototype;
    window.PointerEvent = PatchedPE;
  }

  // ── Capturer les mouvements via document pour maintenir l'état ────
  // Même si aucun listener spécifique n'est attaché, on track la position
  // pour que les coalescés soient prêts pour le prochain listener.
  _origAddEventListener.call(document, 'pointermove', function(evt) {
    if (!_coalescedMap.has(evt)) {
      const coalesced = _genererCoalesced(evt);
      _coalescedMap.set(evt, coalesced);
      _lastX = evt.clientX;
      _lastY = evt.clientY;
      _lastT = evt.timeStamp;
    }
  }, true); // capture phase
})();
