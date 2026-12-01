// WebGPU sous Linux sans carte graphique : `navigator.gpu` reste présent, mais `requestAdapter()` répond `null`.
// C'est ce que fait Chrome sur une machine Linux sans GPU : l'interface existe, aucun adaptateur n'est disponible.
// Sans ce correctif, l'adaptateur de l'hôte (vendeur, architecture, limites) fuit à travers `GPUAdapter.info`.
// Injecté seulement si Python a constaté l'absence de carte (`sans_carte_graphique`).
(() => {
  if (typeof GPU === 'undefined' || !GPU.prototype || !GPU.prototype.requestAdapter) return;
  const natif = (typeof window !== 'undefined' && window.__WISP_NATIF__) || ((f) => f);
  const remplacant = natif(function requestAdapter() {
    return Promise.resolve(null);
  }, 'requestAdapter');
  Object.defineProperty(GPU.prototype, 'requestAdapter', {
    value: remplacant, writable: true, configurable: true, enumerable: true,
  });
})();
