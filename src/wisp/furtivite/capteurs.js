// Spoofing des API capteurs (DeviceMotion, DeviceOrientation, Generic Sensor API).
// Les WAFs Kasada et Imperva collectent ces données pour détecter les bots.
// Sur desktop, les événements ne se déclenchent PAS (c'est normal).
// Sur mobile, ils doivent produire des valeurs crédibles de micro-mouvements.
// Dépend de __WISP_PROFIL__ (platform_name) et __WISP_NATIF__.
(() => {
  const P = window.__WISP_PROFIL__;
  if (!P) return;
  const natif = window.__WISP_NATIF__ || (fn => fn);

  const isMobile = (P.platform_name || '').toLowerCase().includes('android') ||
                   /iPhone|iPad|iPod/.test(P.platform || '');

  // ─── Desktop : ne rien émettre (comportement normal) ───
  // Sur desktop, les capteurs ne sont pas disponibles. Les WAFs le savent.
  // On s'assure juste que les API existent mais ne déclenchent rien.
  if (!isMobile) {
    // Generic Sensor API : les constructeurs existent mais throw sur start()
    // C'est le comportement normal d'un desktop sans capteurs.
    for (const SensorClass of ['Accelerometer', 'Gyroscope', 'Magnetometer',
                                'LinearAccelerationSensor', 'GravitySensor',
                                'AbsoluteOrientationSensor', 'RelativeOrientationSensor']) {
      if (typeof window[SensorClass] === 'undefined') {
        // Créer un constructeur factice qui échoue proprement
        window[SensorClass] = natif(function() {
          throw new DOMException(
            'Could not connect to a sensor',
            'NotReadableError'
          );
        }, SensorClass);
        window[SensorClass].prototype = Object.create(EventTarget.prototype);
      }
    }
    return;
  }

  // ─── Mobile : simuler des micro-mouvements réalistes ───
  // Un téléphone posé sur une table a encore des micro-vibrations
  // (Brownian motion, vibrations du bâtiment, etc.)

  // PRNG déterministe (même seed que canvas pour cohérence)
  let _s = (P.canvas_seed || 42) ^ 0x6D2B79F5;
  function rand() {
    _s = Math.imul(_s ^ (_s >>> 15), _s | 1);
    _s ^= _s + Math.imul(_s ^ (_s >>> 7), _s | 61);
    return ((_s ^ (_s >>> 14)) >>> 0) / 4294967296;
  }
  function gauss(mu, sigma) {
    const u1 = rand(), u2 = rand();
    return mu + sigma * Math.sqrt(-2 * Math.log(u1 || 1e-10)) * Math.cos(2 * Math.PI * u2);
  }

  // ─── DeviceMotionEvent ───
  // Un téléphone au repos : accélération ~0, gravity ~9.81 (axe z)
  // Micro-bruit : ±0.02 m/s² sur chaque axe
  const motionListeners = new Set();
  const origAddMotion = EventTarget.prototype.addEventListener;

  let motionInterval = null;
  function startMotionEmission() {
    if (motionInterval) return;
    motionInterval = setInterval(() => {
      const evt = new DeviceMotionEvent('devicemotion', {
        acceleration: {
          x: gauss(0, 0.015),
          y: gauss(0, 0.015),
          z: gauss(0, 0.015),
        },
        accelerationIncludingGravity: {
          x: gauss(0, 0.02),
          y: gauss(0, 0.02),
          z: gauss(9.81, 0.02),
        },
        rotationRate: {
          alpha: gauss(0, 0.08),
          beta: gauss(0, 0.08),
          gamma: gauss(0, 0.08),
        },
        interval: 16.67,
      });
      for (const cb of motionListeners) {
        try { cb(evt); } catch(e) {}
      }
    }, 60); // ~16Hz, fréquence typique
  }

  // Intercepter addEventListener pour 'devicemotion'
  EventTarget.prototype.addEventListener = natif(function(type, cb, opts) {
    if (type === 'devicemotion' && typeof cb === 'function') {
      motionListeners.add(cb);
      startMotionEmission();
    }
    return origAddMotion.call(this, type, cb, opts);
  }, 'addEventListener', EventTarget);

  const origRemoveMotion = EventTarget.prototype.removeEventListener;
  EventTarget.prototype.removeEventListener = natif(function(type, cb, opts) {
    if (type === 'devicemotion') {
      motionListeners.delete(cb);
      if (motionListeners.size === 0 && motionInterval) {
        clearInterval(motionInterval);
        motionInterval = null;
      }
    }
    return origRemoveMotion.call(this, type, cb, opts);
  }, 'removeEventListener', EventTarget);

  // ─── DeviceOrientationEvent ───
  // Téléphone à plat : alpha ~0-360 (boussole), beta ~0 (inclinaison), gamma ~0
  // Micro-drift lent
  let baseAlpha = rand() * 360;
  let baseBeta = gauss(2, 3);   // légèrement incliné
  let baseGamma = gauss(0, 2);

  const orientListeners = new Set();
  let orientInterval = null;

  function startOrientEmission() {
    if (orientInterval) return;
    orientInterval = setInterval(() => {
      // Drift lent de la boussole
      baseAlpha = (baseAlpha + gauss(0, 0.05)) % 360;
      baseBeta += gauss(0, 0.03);
      baseGamma += gauss(0, 0.03);
      // Borner beta/gamma
      baseBeta = Math.max(-10, Math.min(10, baseBeta));
      baseGamma = Math.max(-10, Math.min(10, baseGamma));

      const evt = new DeviceOrientationEvent('deviceorientation', {
        alpha: baseAlpha + gauss(0, 0.1),
        beta: baseBeta + gauss(0, 0.08),
        gamma: baseGamma + gauss(0, 0.08),
        absolute: false,
      });
      for (const cb of orientListeners) {
        try { cb(evt); } catch(e) {}
      }
    }, 60);
  }

  const origAdd = origAddMotion; // already saved
  // Re-patch addEventListener for orientation (it was already patched for motion)
  const motionPatched = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = natif(function(type, cb, opts) {
    if (type === 'deviceorientation' && typeof cb === 'function') {
      orientListeners.add(cb);
      startOrientEmission();
    }
    return motionPatched.call(this, type, cb, opts);
  }, 'addEventListener', EventTarget);

  const motionRemovedPatched = EventTarget.prototype.removeEventListener;
  EventTarget.prototype.removeEventListener = natif(function(type, cb, opts) {
    if (type === 'deviceorientation') {
      orientListeners.delete(cb);
      if (orientListeners.size === 0 && orientInterval) {
        clearInterval(orientInterval);
        orientInterval = null;
      }
    }
    return motionRemovedPatched.call(this, type, cb, opts);
  }, 'removeEventListener', EventTarget);

  // ─── Generic Sensor API (Accelerometer, Gyroscope) ───
  // Les WAFs avancés utilisent aussi ces API (plus modernes que DeviceMotion)
  for (const [SensorName, genFn] of [
    ['Accelerometer', () => ({ x: gauss(0, 0.015), y: gauss(0, 0.015), z: gauss(9.81, 0.02), timestamp: performance.now() })],
    ['Gyroscope', () => ({ x: gauss(0, 0.08), y: gauss(0, 0.08), z: gauss(0, 0.08), timestamp: performance.now() })],
    ['LinearAccelerationSensor', () => ({ x: gauss(0, 0.015), y: gauss(0, 0.015), z: gauss(0, 0.015), timestamp: performance.now() })],
    ['GravitySensor', () => ({ x: gauss(0, 0.005), y: gauss(0, 0.005), z: gauss(9.81, 0.005), timestamp: performance.now() })],
  ]) {
    try {
      const OrigSensor = window[SensorName];
      const sensorProto = (OrigSensor && OrigSensor.prototype) || Object.create(EventTarget.prototype);

      window[SensorName] = natif(function(options) {
        const target = new EventTarget();
        let interval = null;
        let activated = false;

        Object.defineProperties(target, {
          activated: { get: () => activated },
          hasReading: { get: () => activated },
          timestamp: { get: () => activated ? performance.now() : null },
        });

        // Données dynamiques
        const data = genFn();
        for (const key of ['x', 'y', 'z']) {
          if (key in data) {
            Object.defineProperty(target, key, {
              get: () => activated ? genFn()[key] : null,
              configurable: true,
            });
          }
        }

        target.start = natif(function() {
          activated = true;
          interval = setInterval(() => {
            const readingEvt = new Event('reading');
            target.dispatchEvent(readingEvt);
          }, (options && options.frequency) ? (1000 / options.frequency) : 60);
          setTimeout(() => {
            target.dispatchEvent(new Event('activate'));
          }, 10);
        }, 'start');

        target.stop = natif(function() {
          activated = false;
          if (interval) { clearInterval(interval); interval = null; }
        }, 'stop');

        return target;
      }, SensorName);

      window[SensorName].prototype = sensorProto;
    } catch(e) {}
  }
})();
