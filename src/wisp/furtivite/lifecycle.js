// Simulation du cycle de vie de page réaliste.
// Les WAFs (Kasada, Akamai) enregistrent les événements focus/blur/visibilitychange
// et vérifient qu'ils se produisent naturellement. Un vrai utilisateur :
// - change d'onglet de temps en temps
// - perd le focus de la fenêtre (notification, autre app)
// - a des événements pagehide/pageshow lors de bfcache
// Un bot n'a JAMAIS ces événements → signal de détection fort.
//
// Ce script simule des pertes de focus occasionnelles, déclenchées par
// le moteur Python via __WISP_LIFECYCLE__.blur() / .focus().
// Il expose aussi des compteurs pour que le sensor collector les lise.
(() => {
  const P = window.__WISP_PROFIL__;
  if (!P) return;
  const natif = window.__WISP_NATIF__ || (fn => fn);

  let focusState = true;
  let visibilityState = 'visible';
  let focusCount = 0;
  let blurCount = 0;

  // ─── API de contrôle pour le moteur Python ───
  window.__WISP_LIFECYCLE__ = {
    blur() {
      if (!focusState) return;
      focusState = false;
      visibilityState = 'hidden';
      blurCount++;

      // Émettre les événements dans le bon ordre (Chrome)
      window.dispatchEvent(new Event('blur'));
      window.dispatchEvent(new FocusEvent('blur'));
      document.dispatchEvent(new Event('visibilitychange'));
      document.dispatchEvent(new Event('freeze'));
    },
    focus() {
      if (focusState) return;
      focusState = true;
      visibilityState = 'visible';
      focusCount++;

      document.dispatchEvent(new Event('resume'));
      document.dispatchEvent(new Event('visibilitychange'));
      window.dispatchEvent(new Event('focus'));
      window.dispatchEvent(new FocusEvent('focus'));
    },
    stats() {
      return { focusCount, blurCount, hasFocus: focusState };
    },
  };

  // ─── Surcharger document.visibilityState et document.hidden ───
  // On remplace les getters de headless.js pour être dynamiques
  Object.defineProperty(Document.prototype, 'visibilityState', {
    get: natif(() => visibilityState, 'get visibilityState', Document),
    configurable: true,
  });
  Object.defineProperty(Document.prototype, 'hidden', {
    get: natif(() => visibilityState === 'hidden', 'get hidden', Document),
    configurable: true,
  });

  // ─── document.hasFocus() dynamique ───
  Document.prototype.hasFocus = natif(function hasFocus() {
    return focusState;
  }, 'hasFocus');

  // ─── window.onfocus / onblur callbacks WAF ───
  // Certains WAFs assignent directement window.onfocus/onblur et vérifient
  // qu'ils sont appelés. Notre dispatchEvent les déclenche déjà.

  // ─── Performance entries pour pageshow ───
  // Un vrai navigateur a un PerformanceNavigationTiming avec type 'navigate'
  // et activationStart. Les WAFs le vérifient rarement mais c'est un signal.

  // Nettoyage : supprimer __WISP_LIFECYCLE__ juste avant automation.js
  // (qui nettoie __WISP_PROFIL__). Le moteur l'appelle avant que la page
  // ne soit prête pour le scraping.
})();
