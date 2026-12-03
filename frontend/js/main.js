// UI state and event wiring. All maths happens on the backend; this file
// keeps the inputs, sends requests (debounced, newest-wins) and renders results.

import { api, latestOnly } from "./api.js";
import { drawHeatmap, drawMessage, drawPaths, drawPnlChart, drawPnlHistogram, resizeCharts } from "./charts.js";

// ---------------------------------------------------------------- formatting

const MINUS = "−";
const fmt = {
  num(v, dp = 2) {
    const s = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
    return (v < 0 && Number(s.replace(/,/g, "")) !== 0 ? MINUS : "") + s;
  },
  money(v, dp = 2) {
    const s = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
    return (v < 0 && Number(s.replace(/,/g, "")) !== 0 ? MINUS : "") + "$" + s;
  },
  signedMoney(v, dp = 2) {
    const s = fmt.money(v, dp);
    return v > 0 && s !== fmt.money(0, dp) ? "+" + s : s;
  },
  pct(v, dp = 1) { return `${(v * 100).toFixed(dp)}%`; },
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function setValue(id, text, sign = 0) {
  const el = document.getElementById(id);
  el.textContent = text;
  el.classList.toggle("pos", sign > 0);
  el.classList.toggle("neg", sign < 0);
}

function debounce(fn, ms) {
  let timer;
  const debounced = (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
  debounced.now = (...args) => { clearTimeout(timer); return fn(...args); };
  return debounced;
}

// --------------------------------------------------------------------- state

// Display units: $, days, % p.a. Converted to API units (years, decimals) in payloads.
const DEFAULTS = {
  pricer: { spot: 100, strike: 100, days: 90, vol: 20, rate: 5, chartType: "call" },
  market: { spot: 100, days: 90, vol: 20, rate: 5 },
  strategy: { preset: "bull_call_spread", width: 5, contracts: 1, multiplier: 100 },
  mc: { driftMode: "risk_neutral", drift: 8, paths: 2000, steps: 63, seed: 42 },
};

const state = {
  ...structuredClone(DEFAULTS),
  legs: [],          // {option_type, position, strike, quantity, premium|null}; premium is per share
  legsVersion: 0,    // bumped on every leg edit, so late responses never overwrite newer edits
  modelPrices: [],
  activeView: "pricer",
  mcDirty: true,
  ready: false,      // true once the server answered and the default strategy is requested
};

const invalid = new Set(); // keys of fields currently holding invalid input
const hasInvalid = (...groups) => [...invalid].some((k) => groups.some((g) => k.startsWith(g + ".")));

const marketPayload = (m) => ({ S: m.spot, T: m.days / 365, r: m.rate / 100, sigma: m.vol / 100 });
const legsPayload = () => state.legs.map(({ option_type, position, strike, quantity, premium }) =>
  ({ option_type, position, strike, quantity, premium }));

// -------------------------------------------------------------- input fields

const FIELDS = {
  spot: { label: "Spot price", unit: "$", min: 0.01, max: 1e6, step: 0.5, slider: [1, 500] },
  strike: { label: "Strike price", unit: "$", min: 0.01, max: 1e6, step: 0.5, slider: [1, 500] },
  days: { label: "Days to expiry", unit: "calendar days", min: 0, max: 1825, step: 1, slider: [0, 730], integer: true },
  vol: { label: "Volatility σ", unit: "% p.a.", min: 0.1, max: 500, step: 0.5, slider: [1, 150] },
  rate: { label: "Risk-free rate r", unit: "% p.a.", min: -10, max: 50, step: 0.05, slider: [-5, 15] },
  drift: { label: "Expected return μ", unit: "% p.a.", min: -10, max: 50, step: 0.5, slider: [-10, 30] },
  paths: { label: "Paths", unit: "", min: 100, max: 10000, step: 100, slider: [100, 10000], integer: true },
  steps: { label: "Time steps", unit: "per path", min: 1, max: 365, step: 1, slider: [1, 365], integer: true },
};

const controls = []; // every rendered field, so shared values stay in sync across panels

function validateNumber(def, value) {
  if (!Number.isFinite(value)) return "Enter a number";
  if (def.integer && !Number.isInteger(value)) return "Enter a whole number";
  if (value < def.min || value > def.max) return `Must be between ${def.min} and ${def.max.toLocaleString("en-US")}`;
  return null;
}

function renderField(container, group, key) {
  const def = FIELDS[key];
  const id = `${container.dataset.fields}-${key}`;
  const wrapper = document.createElement("div");
  wrapper.className = "field";
  wrapper.dataset.key = key;
  wrapper.innerHTML = `
    <div class="field-top">
      <label for="${id}">${def.label}<span class="unit">${def.unit}</span></label>
      <input class="num-input" id="${id}" type="number" inputmode="decimal"
             min="${def.min}" max="${def.max}" step="${def.step}">
    </div>
    <input type="range" min="${def.slider[0]}" max="${def.slider[1]}" step="${def.step}" aria-label="${def.label} slider">
    <div class="field-error hidden"></div>`;
  container.appendChild(wrapper);

  const control = {
    id, group, key, def, wrapper,
    input: $("input.num-input", wrapper),
    slider: $("input[type=range]", wrapper),
    error: $(".field-error", wrapper),
  };
  control.input.addEventListener("input", () => onFieldInput(control, control.input.value, "input"));
  control.slider.addEventListener("input", () => onFieldInput(control, control.slider.value, "slider"));
  controls.push(control);
  return control;
}

function setFieldError(control, message) {
  control.error.textContent = message ?? "";
  control.error.classList.toggle("hidden", !message);
  control.input.classList.toggle("invalid", !!message);
  control.input.setAttribute("aria-invalid", message ? "true" : "false");
  const key = `${control.group}.${control.key}.${control.id}`;
  if (message) invalid.add(key); else invalid.delete(key);
}

function onFieldInput(control, raw, source) {
  const value = raw.trim() === "" ? NaN : Number(raw);
  const message = validateNumber(control.def, value);
  setFieldError(control, message);
  if (message) return;
  state[control.group][control.key] = value;
  syncControls(source === "input" ? control : null);
  onStateChange(control.group);
}

/** Copy state into every field, except the number box the user is typing in. */
function syncControls(skipInputOf = null) {
  for (const c of controls) {
    const value = state[c.group][c.key];
    if (c !== skipInputOf) {
      c.input.value = String(value);
      setFieldError(c, null);
    }
    c.slider.value = String(Math.min(Math.max(value, c.def.slider[0]), c.def.slider[1]));
  }
  $("#preset-width").value = state.strategy.width;
  $("#preset-contracts").value = state.strategy.contracts;
  $("#multiplier").value = state.strategy.multiplier;
  $("#mc-seed").value = state.mc.seed ?? "";
  setPressed($("#pricer-chart-type"), state.pricer.chartType);
  setPressed($("#drift-mode"), state.mc.driftMode);
  for (const c of controls) {
    if (c.key === "drift") c.wrapper.classList.toggle("hidden", state.mc.driftMode !== "user_drift");
  }
}

function setPressed(group, value) {
  $$("button", group).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.value === value)));
}

function onStateChange(group) {
  if (group === "pricer") refreshPricer();
  if (group === "market" || group === "strategy") {
    refreshStrategy();
    markMcDirty();
  }
  if (group === "mc") markMcDirty();
}

// ------------------------------------------------------- loading and errors

const pending = {};
function setLoading(group, delta) {
  pending[group] = Math.max(0, (pending[group] ?? 0) + delta);
  $(`[data-loading-root="${group}"]`).classList.toggle("is-loading", pending[group] > 0);
}

function showError(group, err) {
  const box = $(`[data-error="${group}"]`);
  box.textContent = err ? err.message : "";
  box.classList.toggle("hidden", !err);
}

function stamp() {
  $("#status-last-update").textContent = `Updated ${new Date().toLocaleTimeString()}`;
}

/** Run a request on a newest-wins channel with loading and error handling. */
async function tracked(group, channel, makeRequest) {
  setLoading(group, +1);
  try {
    const data = await channel(makeRequest);
    if (data) {
      showError(group, null);
      stamp();
    }
    return data; // null when superseded by a newer request
  } catch (err) {
    showError(group, err);
    return null;
  } finally {
    setLoading(group, -1);
  }
}

// -------------------------------------------------------------------- pricer

const pricerChannel = latestOnly();
const GREEK_ROWS = [
  ["Delta", "delta", "per $1 spot", 4],
  ["Gamma", "gamma", "Δ per $1 spot", 4],
  ["Theta", "theta", "$ per calendar day", 4],
  ["Vega", "vega", "$ per 1 vol point", 4],
  ["Rho", "rho", "$ per 1% rate", 4],
];

const refreshPricer = debounce(async () => {
  if (hasInvalid("pricer")) return;
  const p = state.pricer;
  const body = { ...marketPayload(p), K: p.strike, chart_option_type: p.chartType };
  const data = await tracked("pricer", pricerChannel, (signal) => api.price(body, { signal }));
  if (!data) return;

  setValue("pricer-call", fmt.money(data.call.price, 4));
  setValue("pricer-put", fmt.money(data.put.price, 4));
  setValue("pricer-T", (p.days / 365).toFixed(4));
  $("#greeks-table tbody").innerHTML = GREEK_ROWS.map(([label, key, unit, dp]) => `
    <tr><td class="label">${label}</td><td>${fmt.num(data.call.greeks[key], dp)}</td>
        <td>${fmt.num(data.put.greeks[key], dp)}</td><td class="unit">${unit}</td></tr>`).join("");

  const chart = data.chart;
  drawPnlChart($("#pricer-chart"), {
    spots: chart.spot_grid, expiry: chart.pnl_expiry, today: chart.pnl_today,
    spot: p.spot, strikes: [p.strike], breakevens: chart.breakevens,
    yTitle: `P&L per share, long ${chart.option_type} @ ${fmt.money(chart.premium)} ($)`,
  });
}, 150);

// ------------------------------------------------------------------ strategy

const presetChannel = latestOnly();
const payoffChannel = latestOnly();
const heatmapChannel = latestOnly();
const MAX_LEGS = 8;

function strategySettingsValid() {
  const checks = [
    ["#preset-width", 1, 45, false],
    ["#preset-contracts", 1, 100, true],
    ["#multiplier", 1, 10000, false],
  ];
  let ok = true;
  for (const [sel, min, max, integer] of checks) {
    const el = $(sel);
    const v = Number(el.value);
    const bad = el.value.trim() === "" || !Number.isFinite(v) || v < min || v > max || (integer && !Number.isInteger(v));
    el.classList.toggle("invalid", bad);
    ok &&= !bad;
  }
  $("#preset-error").textContent = ok ? "" : "Width 1–45%, contracts 1–100 (whole), multiplier 1–10,000.";
  $("#preset-error").classList.toggle("hidden", ok);
  return ok;
}

async function loadPreset(name) {
  if (hasInvalid("market") || !strategySettingsValid()) return;
  const s = state.strategy;
  const body = { ...marketPayload(state.market), name, width: s.width / 100, quantity: s.contracts, multiplier: s.multiplier };
  const data = await tracked("strategy", presetChannel, (signal) => api.buildPreset(body, { signal }));
  if (!data) return;
  s.preset = name;
  state.legs = data.legs;
  state.legsVersion++;
  renderPresetButtons();
  renderLegs();
  refreshStrategy.now();
  markMcDirty();
}

let presetList = [];
function renderPresetButtons() {
  $("#preset-list").innerHTML = presetList.map((p) => `
    <button type="button" data-preset="${p.name}" title="${p.description}"
            aria-pressed="${p.name === state.strategy.preset}">${p.label}</button>`).join("");
}

function legRowHtml(leg, i) {
  const opt = (value, current, text) => `<option value="${value}" ${value === current ? "selected" : ""}>${text}</option>`;
  return `
    <tr data-index="${i}">
      <td><select class="select" data-leg="position" aria-label="Leg ${i + 1} side">
        ${opt("long", leg.position, "Long")}${opt("short", leg.position, "Short")}</select></td>
      <td><select class="select" data-leg="option_type" aria-label="Leg ${i + 1} type">
        ${opt("call", leg.option_type, "Call")}${opt("put", leg.option_type, "Put")}</select></td>
      <td><input class="num-input" data-leg="strike" type="number" min="0.01" step="0.5" value="${leg.strike}" aria-label="Leg ${i + 1} strike"></td>
      <td><input class="num-input qty" data-leg="quantity" type="number" min="1" max="100" step="1" value="${leg.quantity}" aria-label="Leg ${i + 1} quantity"></td>
      <td><input class="num-input" data-leg="premium" type="number" min="0" step="0.01" placeholder="model"
                 value="${leg.premium == null ? "" : leg.premium.toFixed(4)}" aria-label="Leg ${i + 1} entry premium"></td>
      <td class="model" data-model>—</td>
      <td><button class="btn btn-ghost remove" type="button" data-remove aria-label="Remove leg ${i + 1}">✕</button></td>
    </tr>`;
}

/** Full table re-render: only on structural changes (preset, add, remove, reprice). */
function renderLegs() {
  $("#legs-table tbody").innerHTML = state.legs.map(legRowHtml).join("");
  for (const key of [...invalid]) if (key.startsWith("legs.")) invalid.delete(key);
  $("#legs-empty").classList.toggle("hidden", state.legs.length > 0);
  $("#legs-table").classList.toggle("hidden", state.legs.length === 0);
  $("#add-leg").disabled = state.legs.length >= MAX_LEGS;
  $("#reprice-legs").disabled = state.legs.length === 0;
  updateLegCells();
}

/** Refresh premium and model-price cells in place, without disturbing a focused input. */
function updateLegCells() {
  $$("#legs-table tbody tr").forEach((row, i) => {
    const leg = state.legs[i];
    const premiumInput = $('[data-leg="premium"]', row);
    if (document.activeElement !== premiumInput && !premiumInput.classList.contains("invalid")) {
      premiumInput.value = leg.premium == null ? "" : leg.premium.toFixed(4);
    }
    const model = state.modelPrices[i];
    $("[data-model]", row).textContent = model == null ? "—" : model.toFixed(4);
  });
}

const LEG_LIMITS = { strike: [0.01, 1e6, false], quantity: [1, 100, true], premium: [0, 1e6, false] };

function onLegEdit(event) {
  const row = event.target.closest("tr[data-index]");
  const field = event.target.dataset.leg;
  if (!row || !field) return;
  const i = Number(row.dataset.index);
  const leg = state.legs[i];

  if (field === "position" || field === "option_type") {
    leg[field] = event.target.value;
    leg.premium = null; // a different contract: entry premium is re-priced at current inputs
  } else {
    const el = event.target;
    const [min, max, integer] = LEG_LIMITS[field];
    const v = Number(el.value);
    const bad = el.value.trim() === "" || !Number.isFinite(v) || v < min || v > max || (integer && !Number.isInteger(v));
    el.classList.toggle("invalid", bad);
    const key = `legs.${i}.${field}`;
    if (bad) {
      invalid.add(key);
      showLegsError(`Leg ${i + 1}: ${field} must be between ${min} and ${max.toLocaleString("en-US")}${integer ? " (whole number)" : ""}.`);
      return;
    }
    invalid.delete(key);
    if (!hasInvalid("legs")) showLegsError(null);
    leg[field] = v;
    if (field === "strike") {
      leg.premium = null;
      $('[data-leg="premium"]', row).value = "";
    }
  }
  state.legsVersion++;
  state.strategy.preset = null;
  renderPresetButtons();
  refreshStrategy();
  markMcDirty();
}

function showLegsError(message) {
  $("#legs-error").textContent = message ?? "";
  $("#legs-error").classList.toggle("hidden", !message);
}

function clearStrategyOutputs(message) {
  for (const id of ["sum-premium", "sum-maxp", "sum-maxl", "sum-be", "sum-now", "g-delta", "g-gamma", "g-theta", "g-vega", "g-rho"]) {
    setValue(id, "—");
  }
  $("#sum-premium-sub").textContent = "$ position";
  drawMessage($("#strategy-chart"), message);
  drawMessage($("#heatmap-chart"), message);
}

function describeBreakevens(summary) {
  const parts = summary.breakevens.map((b) => fmt.money(b));
  for (const [lo, hi] of summary.breakeven_ranges) {
    parts.push(`${fmt.money(lo)}–${hi == null ? "∞" : fmt.money(hi)}`);
  }
  return parts.length ? parts.join(", ") : "None";
}

const refreshStrategy = debounce(async () => {
  if (state.legs.length === 0) {
    clearStrategyOutputs("Choose a preset or add a leg");
    return;
  }
  if (hasInvalid("market", "legs") || !strategySettingsValid()) return;

  const version = state.legsVersion;
  const body = { ...marketPayload(state.market), multiplier: state.strategy.multiplier, legs: legsPayload() };
  const heatmapRequest = tracked("strategy", heatmapChannel, (signal) => api.scenario(body, { signal }));
  const data = await tracked("strategy", payoffChannel, (signal) => api.payoff(body, { signal }));

  if (data) {
    // Store premiums the server filled in for new legs, unless legs changed meanwhile.
    if (version === state.legsVersion) {
      data.legs.forEach((leg, i) => {
        if (state.legs[i].premium == null) state.legs[i].premium = leg.premium;
      });
      state.modelPrices = data.model_prices;
      updateLegCells();
    }
    renderStrategy(data);
  }
  const heat = await heatmapRequest;
  if (heat) {
    drawHeatmap($("#heatmap-chart"), { ...heat, spot: state.market.spot, sigma: state.market.vol / 100 });
  }
}, 150);

function renderStrategy(data) {
  const s = data.summary;
  const net = s.net_premium;
  setValue("sum-premium", fmt.signedMoney(net), Math.sign(net));
  $("#sum-premium-sub").textContent = net < 0 ? "net debit paid, $" : net > 0 ? "net credit received, $" : "$ position";
  if (s.max_profit_unlimited) setValue("sum-maxp", "Unlimited", 1);
  else setValue("sum-maxp", fmt.signedMoney(s.max_profit), Math.sign(s.max_profit));
  if (s.max_loss_unlimited) setValue("sum-maxl", "Unlimited", -1);
  else setValue("sum-maxl", fmt.signedMoney(s.max_loss), Math.sign(s.max_loss));
  setValue("sum-be", describeBreakevens(s));
  setValue("sum-now", fmt.signedMoney(data.current.pnl_today), Math.sign(Math.round(data.current.pnl_today * 100)));

  const g = data.greeks;
  setValue("g-delta", fmt.num(g.delta, 2));
  setValue("g-gamma", fmt.num(g.gamma, 3));
  setValue("g-theta", fmt.signedMoney(g.theta), Math.sign(g.theta));
  setValue("g-vega", fmt.num(g.vega, 2));
  setValue("g-rho", fmt.num(g.rho, 2));

  drawPnlChart($("#strategy-chart"), {
    spots: data.spot_grid, expiry: data.pnl_expiry, today: data.pnl_today,
    spot: state.market.spot, strikes: data.legs.map((l) => l.strike), breakevens: s.breakevens,
    yTitle: `Position P&L ($, × ${data.multiplier})`,
  });
}

// --------------------------------------------------------------- monte carlo

const mcChannel = latestOnly();
const MAX_PATH_POINTS = 2_000_000;

function markMcDirty() {
  state.mcDirty = true;
  if (state.ready && state.activeView === "montecarlo") runMonteCarlo();
}

function seedValid() {
  const el = $("#mc-seed");
  const raw = el.value.trim();
  const v = Number(raw);
  const ok = raw === "" || (Number.isInteger(v) && v >= 0 && v <= 2 ** 32 - 1);
  el.classList.toggle("invalid", !ok);
  $("#mc-seed-error").textContent = ok ? "" : "Seed must be a whole number from 0 to 4,294,967,295, or blank for random.";
  $("#mc-seed-error").classList.toggle("hidden", ok);
  if (ok) state.mc.seed = raw === "" ? null : v;
  return ok;
}

const runMonteCarlo = debounce(async () => {
  if (hasInvalid("market", "mc", "legs") || !seedValid()) return;
  const m = state.mc;
  if (state.market.days < 1) {
    showError("mc", new Error("Days to expiry must be at least 1 to simulate price paths."));
    return;
  }
  if (m.paths * m.steps > MAX_PATH_POINTS) {
    showError("mc", new Error(`Paths × steps must be at most ${MAX_PATH_POINTS.toLocaleString("en-US")}. Reduce one of them.`));
    return;
  }
  const body = {
    ...marketPayload(state.market),
    n_paths: m.paths,
    n_steps: m.steps,
    seed: m.seed,
    drift: m.driftMode === "user_drift" ? m.drift / 100 : null,
    multiplier: state.strategy.multiplier,
  };
  if (state.legs.length) body.legs = legsPayload();

  const data = await tracked("mc", mcChannel, (signal) => api.simulate(body, { signal }));
  if (!data) return;
  state.mcDirty = false;
  renderMonteCarlo(data);
}, 300);

function renderMonteCarlo(data) {
  const mu = fmt.pct(data.drift, 2);
  const run = `${data.n_paths.toLocaleString("en-US")} paths × ${data.n_steps} steps, seed ${data.seed ?? "random"}.`;
  $("#mc-assumption").innerHTML = data.drift_assumption === "risk_neutral"
    ? `<strong>Risk-neutral drift</strong> (μ = r = ${mu} p.a.). Probabilities are under the pricing (risk-neutral) measure. They are model outputs under GBM, not forecasts of real-world outcomes. ${run}`
    : `<strong>Custom drift</strong> (μ = ${mu} p.a., your assumption). Probabilities are conditional on this expected return under GBM. They are model outputs, not guaranteed outcomes. ${run}`;

  const t = data.terminal;
  setValue("mc-terminal", fmt.money(t.mean));
  $("#mc-terminal-sub").textContent = `mean · 5–95th: ${fmt.money(t.p5)} – ${fmt.money(t.p95)}`;

  drawPaths($("#mc-paths-chart"), { days: data.time_days, samplePaths: data.sample_paths, percentiles: data.percentiles });

  const st = data.strategy;
  if (!st) {
    for (const id of ["mc-pop", "mc-exp", "mc-var", "mc-cvar"]) setValue(id, "—");
    $("#mc-exp-sub").textContent = "$ at expiry, ± std. error";
    $("#mc-pop-sub").textContent = "P&L at expiry > 0, ± std. error";
    $("#mc-strategy-note").textContent = "";
    drawMessage($("#mc-hist-chart"), "No strategy legs. Build a position in Strategy Builder to see its P&L distribution.");
    return;
  }
  setValue("mc-pop", fmt.pct(st.prob_profit, 1));
  $("#mc-pop-sub").textContent = `P&L at expiry > 0, ± ${fmt.pct(st.prob_profit_std_error, 1)} std. error`;
  setValue("mc-exp", fmt.signedMoney(st.expected_pnl), Math.sign(st.expected_pnl));
  $("#mc-exp-sub").textContent = `$ at expiry, ± ${fmt.money(st.expected_pnl_std_error)} std. error`;
  setValue("mc-var", fmt.signedMoney(st.var), Math.sign(st.var));
  setValue("mc-cvar", fmt.signedMoney(st.cvar), Math.sign(st.cvar));
  $("#mc-strategy-note").textContent =
    `Position from Strategy Builder: ${st.legs.length} leg${st.legs.length > 1 ? "s" : ""}, × ${st.multiplier} multiplier`;
  drawPnlHistogram($("#mc-hist-chart"), {
    edges: st.histogram.edges, counts: st.histogram.counts, total: data.n_paths,
    expected: st.expected_pnl, varValue: st.var, cvar: st.cvar,
  });
}

// ---------------------------------------------------------------- navigation

const VIEWS = ["pricer", "strategy", "montecarlo", "notes"];

function showView(name) {
  state.activeView = name;
  for (const tab of $$(".tab")) tab.setAttribute("aria-selected", String(tab.dataset.view === name));
  for (const view of $$(".view")) view.hidden = view.id !== `view-${name}`;
  history.replaceState(null, "", `#${name}`);
  const view = $(`#view-${name}`);
  requestAnimationFrame(() => resizeCharts(view)); // charts drawn while hidden need their real size
  if (name === "montecarlo" && state.mcDirty && state.ready) runMonteCarlo.now();
}

// ---------------------------------------------------------------- api status

async function checkHealth() {
  const status = $("#api-status");
  const setStatus = (s, text) => { status.dataset.state = s; $(".label", status).textContent = text; };
  const slow = setTimeout(() => setStatus("waking", "Waking server…"), 1500);
  try {
    await api.health();
    setStatus("ok", "Model server connected");
    return true;
  } catch {
    setStatus("error", "Backend unreachable, retrying");
    setTimeout(async () => {
      if (await checkHealth()) {
        state.ready = true;
        if (!presetList.length) {
          presetList = (await api.presets().catch(() => ({ presets: [] }))).presets;
          renderPresetButtons();
        }
        refreshAll();
      }
    }, 5000);
    return false;
  } finally {
    clearTimeout(slow);
  }
}

function refreshAll() {
  refreshPricer.now();
  if (state.legs.length) refreshStrategy.now(); else loadPreset(state.strategy.preset ?? DEFAULTS.strategy.preset);
  markMcDirty();
}

// ------------------------------------------------------------------- wiring

function wire() {
  // Generated input fields
  const groups = {
    pricer: ["pricer", ["spot", "strike", "days", "vol", "rate"]],
    "market-strategy": ["market", ["spot", "days", "vol", "rate"]],
    "market-mc": ["market", ["spot", "days", "vol", "rate"]],
    mc: ["mc", ["drift", "paths", "steps"]],
  };
  for (const container of $$("[data-fields]")) {
    const [group, keys] = groups[container.dataset.fields];
    keys.forEach((key) => renderField(container, group, key));
  }

  $$(".tab").forEach((tab) => tab.addEventListener("click", () => showView(tab.dataset.view)));

  $("#pricer-chart-type").addEventListener("click", (e) => {
    const value = e.target.dataset?.value;
    if (!value) return;
    state.pricer.chartType = value;
    setPressed($("#pricer-chart-type"), value);
    refreshPricer.now();
  });

  $("#preset-list").addEventListener("click", (e) => {
    const name = e.target.closest("[data-preset]")?.dataset.preset;
    if (name) loadPreset(name);
  });

  // Width/contracts apply when a preset is (re)loaded; multiplier applies immediately.
  for (const [sel, key] of [["#preset-width", "width"], ["#preset-contracts", "contracts"], ["#multiplier", "multiplier"]]) {
    $(sel).addEventListener("input", () => {
      if (!strategySettingsValid()) return;
      state.strategy[key] = Number($(sel).value);
      if (key === "multiplier") onStateChange("strategy");
      else if (state.strategy.preset) debouncedPresetReload();
    });
  }

  const legsBody = $("#legs-table tbody");
  legsBody.addEventListener("change", (e) => { if (e.target.tagName === "SELECT") onLegEdit(e); });
  legsBody.addEventListener("input", (e) => { if (e.target.tagName === "INPUT") onLegEdit(e); });
  legsBody.addEventListener("click", (e) => {
    const row = e.target.closest("[data-remove]")?.closest("tr");
    if (!row) return;
    state.legs.splice(Number(row.dataset.index), 1);
    state.modelPrices = [];
    state.legsVersion++;
    state.strategy.preset = null;
    renderPresetButtons();
    renderLegs();
    showLegsError(null);
    refreshStrategy.now();
    markMcDirty();
  });

  $("#add-leg").addEventListener("click", () => {
    if (state.legs.length >= MAX_LEGS) return;
    state.legs.push({ option_type: "call", position: "long", strike: Math.round(state.market.spot), quantity: 1, premium: null });
    state.legsVersion++;
    state.strategy.preset = null;
    renderPresetButtons();
    renderLegs();
    refreshStrategy.now();
    markMcDirty();
  });

  $("#reprice-legs").addEventListener("click", () => {
    state.legs.forEach((leg) => { leg.premium = null; });
    state.legsVersion++;
    renderLegs();
    refreshStrategy.now();
    markMcDirty();
  });

  $("#drift-mode").addEventListener("click", (e) => {
    const value = e.target.dataset?.value;
    if (!value) return;
    state.mc.driftMode = value;
    syncControls();
    markMcDirty();
  });
  $("#mc-seed").addEventListener("input", () => { if (seedValid()) markMcDirty(); });
  $("#mc-new-seed").addEventListener("click", () => {
    state.mc.seed = Math.floor(Math.random() * 1_000_000);
    $("#mc-seed").value = state.mc.seed;
    seedValid();
    runMonteCarlo.now();
  });
  $("#mc-run").addEventListener("click", () => runMonteCarlo.now());

  // Reset buttons restore the defaults of their own panel.
  $$("[data-reset]").forEach((btn) => btn.addEventListener("click", () => {
    const target = btn.dataset.reset;
    if (target === "pricer") {
      state.pricer = structuredClone(DEFAULTS.pricer);
      syncControls();
      refreshPricer.now();
    } else if (target === "strategy") {
      state.market = structuredClone(DEFAULTS.market);
      state.strategy = structuredClone(DEFAULTS.strategy);
      syncControls();
      strategySettingsValid();
      loadPreset(DEFAULTS.strategy.preset);
    } else if (target === "mc") {
      state.mc = structuredClone(DEFAULTS.mc);
      syncControls();
      seedValid();
      markMcDirty();
    }
  }));

  window.addEventListener("hashchange", () => {
    const name = location.hash.slice(1);
    if (VIEWS.includes(name) && name !== state.activeView) showView(name);
  });
  window.addEventListener("resize", debounce(() => resizeCharts($(`#view-${state.activeView}`)), 100));
}

const debouncedPresetReload = debounce(() => loadPreset(state.strategy.preset), 250);

async function init() {
  wire();
  syncControls();
  renderLegs();
  const initialView = location.hash.slice(1);
  showView(VIEWS.includes(initialView) ? initialView : "pricer");

  const healthy = await checkHealth();
  if (!healthy) return; // checkHealth retries and refreshes once the server answers
  try {
    presetList = (await api.presets()).presets;
    renderPresetButtons();
  } catch (err) {
    showError("strategy", err);
  }
  state.ready = true;
  refreshAll();
}

// Plotly is loaded with `defer`; module scripts also run after parsing, in order.
if (window.Plotly) init();
else window.addEventListener("load", init);
