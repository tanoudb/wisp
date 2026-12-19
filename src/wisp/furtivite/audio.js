// AudioContext fingerprint noise : bruit paramétré par le seed audio du profil.
(() => {
  const P = window.__WISP_PROFIL__;
  if (!P || !P.audio_seed) return;
  const natif = window.__WISP_NATIF__ || (fn => fn);

  // PRNG indépendant du canvas (seed différent)
  let state = P.audio_seed >>> 0;
  function xorshift() {
    state ^= state << 13;
    state ^= state >>> 17;
    state ^= state << 5;
    return (state >>> 0) / 0xFFFFFFFF;
  }

  // ─── Timing GPU réaliste pour le rendu audio ───
  const gpu = (P.gpu_renderer || '').toLowerCase();
  let audioMinMs = 8, audioMaxMs = 20; // laptop moyen
  if (/m[1-4]|a1[4-7]|rtx\s*[34]0|rx\s*[67]/.test(gpu)) { audioMinMs = 4; audioMaxMs = 12; }
  else if (/intel.*uhd|intel.*hd|mesa|swiftshader|llvmpipe/.test(gpu)) { audioMinMs = 12; audioMaxMs = 35; }

  if (typeof OfflineAudioContext !== 'undefined') {
    const origSR = OfflineAudioContext.prototype.startRendering;
    OfflineAudioContext.prototype.startRendering = natif(function startRendering() {
      const delay = audioMinMs + xorshift() * (audioMaxMs - audioMinMs);
      return origSR.call(this).then(buf => {
        try {
          const d = buf.getChannelData(0);
          state = P.audio_seed >>> 0;
          for (let i = 0; i < d.length; i++) {
            d[i] += (xorshift() - 0.5) * 1e-7;
          }
        } catch(e) {}
        // Retarder la résolution pour simuler le temps de rendu réel
        return new Promise(resolve => setTimeout(() => resolve(buf), delay));
      });
    }, 'startRendering');
  }

  // AudioContext.prototype.getOutputTimestamp — certains détecteurs l'utilisent
  if (typeof AudioContext !== 'undefined' && AudioContext.prototype.getOutputTimestamp) {
    const origTS = AudioContext.prototype.getOutputTimestamp;
    AudioContext.prototype.getOutputTimestamp = natif(function getOutputTimestamp() {
      const ts = origTS.call(this);
      // Micro-décalage basé sur le seed
      state = P.audio_seed >>> 0;
      xorshift(); // avancer le PRNG
      ts.contextTime += (xorshift() - 0.5) * 1e-8;
      return ts;
    }, 'getOutputTimestamp');
  }
})();
