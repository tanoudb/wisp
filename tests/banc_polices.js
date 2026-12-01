
globalThis.window = globalThis;
const HOTE = {arial: 8.5, menlo: 7.3, zapfino: 11, monospace: 7, 'sans-serif': 8, serif: 9};
const largeur = (pile, texte) => {
  for (const n of pile.split(',').map(x => x.trim().replace(/^["']|["']$/g, '').toLowerCase())) {
    if (n in HOTE) return HOTE[n] * texte.length;
  }
  return 9 * texte.length;
};
const natif = (f) => f;
window.__WISP_NATIF__ = natif;
window.__WISP_PROFIL__ = {canvas_seed: 7, platform_name: 'Windows', fonts: ['Arial', 'Calibri', 'Segoe UI']};
class DOMRect {}
class Element {
  constructor() { this.style = {fontFamily: ''}; this.texte = 'mmmmmmmmmmlli'; this.nodeType = 1; }
  getBoundingClientRect() { const w = largeur(this.style.fontFamily, this.texte); return {x:0,y:0,width:w,height:16,top:0,left:0,right:w,bottom:16}; }
  getClientRects() { return [this.getBoundingClientRect()]; }
}
class HTMLElement extends Element { get offsetWidth() { return largeur(this.style.fontFamily, this.texte); } }
class Range { getBoundingClientRect() { return {x:0,y:0,width:1,height:1,top:0,left:0,right:1,bottom:1}; } getClientRects() { return []; } }
class CanvasRenderingContext2D {
  constructor() { this._font = '10px sans-serif'; }
  get font() { return this._font; } set font(v) { this._font = v; }
  measureText(t) { return {width: largeur(this._font.replace(/^.*?\d+px\s+/, ''), t)}; }
}
Object.assign(globalThis, {DOMRect, Element, HTMLElement, Range, CanvasRenderingContext2D});
globalThis.getComputedStyle = (el) => ({fontFamily: el.style.fontFamily});
globalThis.document = {fonts: {forEach() {}, check: () => true}};
/*SCRIPT*/
const detecteur = (nom) => {   // la méthode classique : la police est « installée » si la largeur diffère du repli seul
  const el = new HTMLElement();
  el.style.fontFamily = 'monospace'; const base = el.offsetWidth;
  el.style.fontFamily = '"' + nom + '", monospace';
  const par_dom = el.offsetWidth !== base;
  const par_rect = el.getBoundingClientRect().width - base > 0.5 || base - el.getBoundingClientRect().width > 0.5;
  const ctx = new CanvasRenderingContext2D();
  ctx.font = '72px monospace'; const b = ctx.measureText('mmmmmmmmmmlli').width;
  ctx.font = '72px "' + nom + '", monospace'; const par_canvas = Math.abs(ctx.measureText('mmmmmmmmmmlli').width - b) > 1;
  return {dom: par_dom, rect: par_rect, canvas: par_canvas, check: document.fonts.check('12px "' + nom + '"')};
};
console.log(JSON.stringify(Object.fromEntries(['Arial', 'Calibri', 'Segoe UI', 'Menlo', 'Zapfino', 'Inconnue'].map(n => [n, detecteur(n)]))));
