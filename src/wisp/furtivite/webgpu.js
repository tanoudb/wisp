// Évasion WebGPU — deux modes selon le profil :
// - `webgpu_mode === 'sans_gpu'` : `requestAdapter()` → null (Linux sans carte, comme Chrome réel).
// - `webgpu_mode === 'spoofie'` : l'adaptateur existe mais `GPUAdapterInfo` retourne le GPU du profil,
//   pas celui de l'hôte. Sans ça, un site qui corrèle WebGL (patchée) et WebGPU (non patchée) voit
//   deux GPU différents.
(() => {
  const P = window.__WISP_PROFIL__;
  const natif = (typeof window !== 'undefined' && window.__WISP_NATIF__) || ((f) => f);
  if (typeof GPU === 'undefined' || !GPU.prototype || !GPU.prototype.requestAdapter) return;

  if (P && P.webgpu_mode === 'sans_gpu') {
    Object.defineProperty(GPU.prototype, 'requestAdapter', {
      value: natif(function requestAdapter() {
        return Promise.resolve(null);
      }, 'requestAdapter'),
      writable: true, configurable: true, enumerable: true,
    });
    return;
  }

  if (!P || !P.webgpu_gpu) return;

  const origRequestAdapter = GPU.prototype.requestAdapter;
  GPU.prototype.requestAdapter = natif(async function requestAdapter(options) {
    const adapter = await origRequestAdapter.call(this, options);
    if (!adapter) return adapter;

    const gpu = P.webgpu_gpu;
    const spoofInfo = {};
    if (gpu.vendor) spoofInfo.vendor = gpu.vendor;
    if (gpu.architecture) spoofInfo.architecture = gpu.architecture;
    if (gpu.device) spoofInfo.device = gpu.device;
    if (gpu.description) spoofInfo.description = gpu.description;

    if (typeof GPUAdapterInfo !== 'undefined' && adapter.info) {
      const origInfo = adapter.info;
      const fakeInfo = Object.create(GPUAdapterInfo.prototype);
      for (const [cle, valeur] of Object.entries(spoofInfo)) {
        Object.defineProperty(fakeInfo, cle, {
          get: natif(() => valeur, 'get ' + cle),
          configurable: true, enumerable: true,
        });
      }
      // Propriétés non spoofées : valeur réelle
      for (const cle of ['vendor', 'architecture', 'device', 'description']) {
        if (!(cle in spoofInfo)) {
          try {
            const val = origInfo[cle];
            Object.defineProperty(fakeInfo, cle, {
              get: natif(() => val, 'get ' + cle),
              configurable: true, enumerable: true,
            });
          } catch (e) {}
        }
      }
      Object.defineProperty(adapter, 'info', {
        get: natif(() => fakeInfo, 'get info'),
        configurable: true, enumerable: true,
      });
    }

    return adapter;
  }, 'requestAdapter');
})();
