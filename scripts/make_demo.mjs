// Gera dados SIMULADOS (só para pré-visualização) e cria preview.html com esses dados embutidos.
// Uso: node scripts/make_demo.mjs
import fs from "node:fs";
let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const gauss = () => Math.sqrt(-2 * Math.log(rnd())) * Math.cos(2 * Math.PI * rnd());

const dates = []; let d = new Date(Date.UTC(2026, 10, 20)); // termina na última sexta-feira
while (dates.length < 500) { const w = d.getUTCDay(); if (w && w < 6) dates.unshift(d.toISOString().slice(0, 10)); d = new Date(d.getTime() - 864e5); }
const N = dates.length;
// regime: subida lenta, depois correção nas últimas ~25 sessões
const drift = i => (i < N - 25 ? 0.0005 : -0.0035);
const vol = i => (i < N - 25 ? 0.009 : 0.017);
function walk(start, beta) {
  const c = [start], h = [], l = [];
  for (let i = 1; i < N; i++) c.push(c[i - 1] * (1 + beta * drift(i) + beta * vol(i) * gauss()));
  for (let i = 0; i < N; i++) { const r = c[i] * vol(i) * 0.6 * beta; h.push(+(c[i] + Math.abs(gauss()) * r).toFixed(2)); l.push(+(c[i] - Math.abs(gauss()) * r).toFixed(2)); }
  return { dates, high: h, low: l, close: c.map(v => +v.toFixed(2)) };
}
const SPX = { name: "S&P 500", ...walk(4800, 1) };
const NDX = { name: "Nasdaq 100", ...walk(17000, 1.3) };
const vixC = dates.map((_, i) => +(i < N - 25 ? 14 + 2 * Math.sin(i / 17) + rnd() * 2 : 21 + (i - (N - 25)) * 0.35 + rnd() * 2).toFixed(2));
const v3C = vixC.map((v, i) => +(i < N - 25 ? v + 2.2 : v - 0.8).toFixed(2));
const mk = (name, c) => ({ name, dates, high: c, low: c, close: c });
const data = { demo: true, updated: new Date().toISOString(), source: "dados simulados (demonstração)",
  series: { SPX, NDX, VIX: mk("VIX", vixC), VIX3M: mk("VIX 3 meses", v3C) } };

const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8")
  .replace("<script>\n/* ====== EVENTOS", `<script type="application/json" id="embedded-data">${JSON.stringify(data)}</script>\n<script>\n/* ====== EVENTOS`);
fs.writeFileSync(new URL("../preview.html", import.meta.url), html);
console.log("preview.html criado");
