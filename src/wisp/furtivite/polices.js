// Évasion font fingerprinting — défense contre l'énumération de polices.
// Les détecteurs mesurent la largeur de texte rendu dans différentes polices pour déduire
// lesquelles sont installées. Ce script normalise les résultats pour correspondre au profil.
// Technique : brouillage des mesures de texte (measureText, getBoundingClientRect sur spans).
(() => {
  const P = window.__WISP_PROFIL__;
  const natif = window.__WISP_NATIF__;
  if (!P || !natif) return;


  // PRNG déterministe (même seed que canvas)
  let seed = P.canvas_seed || 42;
  function rand() {
    seed = (seed * 1664525 + 1013904223) & 0xffffffff;
    return (seed >>> 0) / 0xffffffff;
  }

  // Polices système par OS
  const POLICES_OS = {
    macOS: ['Arial', 'Helvetica Neue', 'Helvetica', 'Times New Roman', 'Courier New', 'Georgia',
            'Trebuchet MS', 'Verdana', 'Menlo', 'SF Pro', 'San Francisco', 'Lucida Grande',
            'Palatino', 'Futura', 'Avenir', 'Didot', 'Optima', 'Gill Sans'],
    Windows: ['Arial', 'Calibri', 'Cambria', 'Consolas', 'Courier New', 'Georgia',
              'Segoe UI', 'Tahoma', 'Times New Roman', 'Trebuchet MS', 'Verdana',
              'Comic Sans MS', 'Impact', 'Lucida Console', 'Palatino Linotype'],
    Linux: ['Arial', 'DejaVu Sans', 'DejaVu Serif', 'DejaVu Sans Mono', 'Liberation Sans',
            'Liberation Serif', 'Liberation Mono', 'Noto Sans', 'Noto Serif',
            'Ubuntu', 'Cantarell', 'Droid Sans', 'FreeSans'],
  };

  // Jeu de polices de l'appareil PRÉTENDU : celui du profil (déjà tiré selon l'OS simulé), à défaut la liste de l'OS.
  const declarees = new Set(
    ((Array.isArray(P.fonts) && P.fonts.length ? P.fonts : POLICES_OS[P.platform_name]) || POLICES_OS.Windows)
      .map((n) => String(n).toLowerCase())
  );
  const GENERIQUES = new Set(['serif', 'sans-serif', 'monospace', 'cursive', 'fantasy', 'system-ui', 'ui-serif',
    'ui-sans-serif', 'ui-monospace', 'ui-rounded', 'emoji', 'math', 'fangsong', 'inherit', 'initial', 'unset']);

  // Substitution des mesures. Un détecteur de polices compare la taille d'un texte rendu avec « X, <repli> » à celle
  // du repli seul : différente = X installée. On refait donc la mesure avec le repli seul (la pile sans X) :
  //  - X déclarée mais absente de l'hôte : on rend une taille légèrement différente du repli (présente) ;
  //  - X hors du jeu déclaré mais présente sur l'hôte : on rend la taille du repli (absente) ;
  //  - sinon (générique, police de la page chargée par @font-face, cas cohérent) : mesure native.
  function _decouper(pile) {
    const noms = [];
    let cur = '', q = null;
    for (const c of String(pile)) {
      if (q) { if (c === q) q = null; else cur += c; }
      else if (c === '"' || c === "'") q = c;
      else if (c === ',') { noms.push(cur.trim()); cur = ''; }
      else cur += c;
    }
    noms.push(cur.trim());
    return noms.filter(Boolean);
  }
  function _quote(n) { return GENERIQUES.has(n.toLowerCase()) ? n : '"' + n.replace(/"/g, '') + '"'; }
  function _policeDePage(nom) {
    try {
      if (!document.fonts || !document.fonts.forEach) return false;
      let trouve = false;
      document.fonts.forEach((f) => {
        if (String(f.family).replace(/^["']|["']$/g, '').toLowerCase() === nom) trouve = true;
      });
      return trouve;
    } catch (e) { return false; }
  }
  function _delta(nom) {  // écart relatif stable par nom : +1,5 % à +6 %
    let h = 2166136261;
    for (let i = 0; i < nom.length; i++) { h ^= nom.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
    return 0.015 + ((h % 1000) / 1000) * 0.045;
  }
  // `pile` : valeur CSS de font-family ; `mesurer(pileSansPremiere)` rend la mesure avec ce repli ; `brute` = mesure native.
  function _corriger(pile, brute, mesurerAvec) {
    const noms = _decouper(pile);
    if (noms.length < 2) return brute;
    const premiere = noms[0].toLowerCase();
    if (GENERIQUES.has(premiere) || _policeDePage(premiere)) return brute;
    const repli = noms.slice(1).map(_quote).join(', ');
    let base;
    try { base = mesurerAvec(repli); } catch (e) { return brute; }
    if (!(base > 0)) return brute;
    const presente = Math.abs(brute - base) > 0.01;
    const declaree = declarees.has(premiere);
    if (declaree && !presente) return base * (1 + _delta(premiere));
    if (!declaree && presente) return base;
    return brute;
  }
  function _elementDe(noeud) { return noeud && noeud.nodeType === 3 ? noeud.parentElement : noeud; }
  const origGCS = window.getComputedStyle ? window.getComputedStyle.bind(window) : null;
  function _largeurElement(el, brute, mesurer) {
    el = _elementDe(el);
    if (!el || !el.style || !origGCS) return brute;
    let pile;
    try { pile = origGCS(el).fontFamily; } catch (e) { return brute; }
    if (!pile) return brute;
    return _corriger(pile, brute, (repli) => {
      const avant = el.style.fontFamily;
      el.style.fontFamily = repli;
      try { return mesurer(); } finally { el.style.fontFamily = avant; }
    });
  }

  // Brouiller légèrement measureText pour que l'empreinte soit stable par profil
  const origMeasureText = CanvasRenderingContext2D.prototype.measureText;
  CanvasRenderingContext2D.prototype.measureText = natif(function measureText(text) {
    const result = origMeasureText.call(this, text);
    // Micro-bruit déterministe sur la largeur (±0.1px)
    const noise = (rand() - 0.5) * 0.2;
    let origWidth = result.width;
    const m = /^(.*?(?:^|\s)\d+(?:\.\d+)?(?:px|pt|em|rem|%)(?:\/\S+)?\s+)(.+)$/.exec(this.font || '');
    if (m) {
      const ctx = this, police = ctx.font;
      origWidth = _corriger(m[2], origWidth, (repli) => {
        ctx.font = m[1] + repli;
        try { return origMeasureText.call(ctx, text).width; } finally { ctx.font = police; }
      });
    }
    try {
      Object.defineProperty(result, 'width', {
        get() { return origWidth + noise; },
        configurable: true,
      });
    } catch(e) {}
    return result;
  }, 'measureText');

  // Brouillage des DOMRect (getBoundingClientRect, getClientRects)
  // CreepJS et d'autres utilisent les dimensions exactes de spans de texte
  // pour fingerprinter les polices rendues. Un bruit déterministe par profil
  // rend l'empreinte unique mais stable pour la session.
  function _noiseRect(rect) {
    // Bruit déterministe dérivé des valeurs du rect + seed profil.
    // Garantit la stabilité : même rect → même bruit à chaque appel.
    let ls = (Math.round(rect.x * 1e3) ^ Math.round(rect.y * 1e3) ^
              Math.round(rect.width * 1e3) ^ Math.round(rect.height * 1e3) ^
              (P.canvas_seed || 42)) >>> 0;
    function lr() { ls = (ls * 1664525 + 1013904223) & 0xffffffff; return (ls >>> 0) / 0xffffffff; }
    const n = () => (lr() - 0.5) * 0.15;
    const nx = n(), ny = n(), nw = n(), nh = n();
    return Object.create(DOMRect.prototype, {
      x:      {get: natif(() => rect.x + nx, 'get x'), configurable: true, enumerable: true},
      y:      {get: natif(() => rect.y + ny, 'get y'), configurable: true, enumerable: true},
      width:  {get: natif(() => rect.width + nw, 'get width'), configurable: true, enumerable: true},
      height: {get: natif(() => rect.height + nh, 'get height'), configurable: true, enumerable: true},
      top:    {get: natif(() => rect.top + ny, 'get top'), configurable: true, enumerable: true},
      right:  {get: natif(() => rect.right + nx + nw, 'get right'), configurable: true, enumerable: true},
      bottom: {get: natif(() => rect.bottom + ny + nh, 'get bottom'), configurable: true, enumerable: true},
      left:   {get: natif(() => rect.left + nx, 'get left'), configurable: true, enumerable: true},
      toJSON: {value: natif(function toJSON() {
        return {x: this.x, y: this.y, width: this.width, height: this.height,
                top: this.top, right: this.right, bottom: this.bottom, left: this.left};
      }, 'toJSON')},
    });
  }

  function _rectCorrige(rect, el, mesurer) {
    const w = _largeurElement(el, rect.width, mesurer);
    if (w === rect.width) return rect;
    return {x: rect.x, y: rect.y, width: w, height: rect.height, top: rect.top, left: rect.left,
            right: rect.left + w, bottom: rect.bottom};
  }

  // offsetWidth : la mesure la plus courante des détecteurs de polices.
  const dOW = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetWidth');
  if (dOW && dOW.get) {
    const origOW = dOW.get;
    Object.defineProperty(HTMLElement.prototype, 'offsetWidth', {
      get: natif(function () {
        const el = this;
        return _largeurElement(el, origOW.call(el), () => origOW.call(el));
      }, 'get offsetWidth'),
      set: dOW.set, configurable: true, enumerable: dOW.enumerable,
    });
  }

  const origGetBCR = Element.prototype.getBoundingClientRect;
  Element.prototype.getBoundingClientRect = natif(function getBoundingClientRect() {
    return _noiseRect(_rectCorrige(origGetBCR.call(this), this, () => origGetBCR.call(this).width));
  }, 'getBoundingClientRect');

  const origGetCR = Element.prototype.getClientRects;
  Element.prototype.getClientRects = natif(function getClientRects() {
    const rects = origGetCR.call(this);
    const result = [];
    for (let i = 0; i < rects.length; i++) result.push(_noiseRect(rects[i]));
    // DOMRectList-like
    Object.defineProperty(result, 'item', {
      value: natif(function item(idx) { return result[idx] || null; }, 'item'),
    });
    return result;
  }, 'getClientRects');

  // Range.getClientRects/getBoundingClientRect — même bruit que Element
  // Les détecteurs CreepJS utilisent Range au lieu de Element pour contourner les patches.
  const origRangeBCR = Range.prototype.getBoundingClientRect;
  Range.prototype.getBoundingClientRect = natif(function getBoundingClientRect() {
    const r = this;
    return _noiseRect(_rectCorrige(origRangeBCR.call(this), r.commonAncestorContainer,
      () => origRangeBCR.call(r).width));
  }, 'getBoundingClientRect');

  const origRangeGCR = Range.prototype.getClientRects;
  Range.prototype.getClientRects = natif(function getClientRects() {
    const rects = origRangeGCR.call(this);
    const result = [];
    for (let i = 0; i < rects.length; i++) result.push(_noiseRect(rects[i]));
    Object.defineProperty(result, 'item', {
      value: natif(function item(idx) { return result[idx] || null; }, 'item'),
    });
    return result;
  }, 'getClientRects');

  // SVGTextContentElement.getComputedTextLength — fingerprint via SVG
  if (typeof SVGTextContentElement !== 'undefined') {
    const origGCTL = SVGTextContentElement.prototype.getComputedTextLength;
    if (origGCTL) {
      SVGTextContentElement.prototype.getComputedTextLength = natif(function getComputedTextLength() {
        return origGCTL.call(this) + (rand() - 0.5) * 0.2;
      }, 'getComputedTextLength');
    }
  }

  // FontFaceSet.check() : seules les polices du jeu déclaré sont « disponibles » (déclarée absente de l'hôte : vraie).
  if (document.fonts && document.fonts.check) {
    const origCheck = document.fonts.check.bind(document.fonts);
    document.fonts.check = natif(function check(font, text) {
      const m = /(?:^|\s)\d+(?:\.\d+)?(?:px|pt|em|rem|%)(?:\/\S+)?\s+(.+)$/.exec(String(font));
      const noms = _decouper(m ? m[1] : font);
      const premiere = (noms[0] || '').toLowerCase();
      if (premiere && !GENERIQUES.has(premiere) && !_policeDePage(premiere)) {
        return declarees.has(premiere);
      }
      return origCheck(font, text);
    }, 'check');
  }
})();
