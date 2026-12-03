// Plotly chart helpers. Each function draws (or redraws in place with
// Plotly.react) one chart from data the API returned. No maths here.

const COLORS = {
  text: "#d4dae3",
  muted: "#8a94a6",
  faint: "#76819a",
  grid: "#19202b",
  rule: "#2a3444",
  plot: "#0b1018",
  accent: "#4d8eff",
  pos: "#2fbf71",
  neg: "#ef5350",
};
const FONT_NUM = '"JetBrains Mono", "SF Mono", ui-monospace, Menlo, Consolas, monospace';

const CONFIG = {
  displaylogo: false,
  responsive: true,
  modeBarButtonsToRemove: ["select2d", "lasso2d", "autoScale2d", "toggleSpikelines"],
};

function axis(title, extra = {}) {
  return {
    title: { text: title, font: { size: 11, color: COLORS.muted }, standoff: 8 },
    gridcolor: COLORS.grid,
    zerolinecolor: COLORS.rule,
    linecolor: COLORS.rule,
    tickfont: { family: FONT_NUM, size: 10.5, color: COLORS.muted },
    automargin: true,
    ...extra,
  };
}

function baseLayout(xTitle, yTitle, extra = {}) {
  return {
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: COLORS.plot,
    font: { family: FONT_NUM, size: 11, color: COLORS.text },
    margin: { l: 64, r: 18, t: 14, b: 44 },
    xaxis: axis(xTitle),
    yaxis: axis(yTitle),
    showlegend: false,
    hovermode: "x unified",
    hoverlabel: { bgcolor: "#131a25", bordercolor: COLORS.rule, font: { family: FONT_NUM, size: 11 } },
    ...extra,
  };
}

function vline(x, color, dash = "dot", width = 1) {
  return { type: "line", xref: "x", yref: "paper", x0: x, x1: x, y0: 0, y1: 1, line: { color, width, dash } };
}

function label(x, text, color, y = 1, xanchor = "center", opaque = false) {
  // opaque: draw on a background so the text stays readable over bars.
  // Off by default so labels never hide a P&L line underneath them.
  return {
    x, y, xref: "x", yref: "paper", yanchor: "bottom", xanchor, text, showarrow: false,
    font: { size: 10, color, family: FONT_NUM },
    ...(opaque ? { bgcolor: COLORS.plot, borderpad: 2 } : {}),
  };
}

const MONEY_TICKS = "$,.2~f";
const money = (v) => `${v < 0 ? "−" : ""}$${Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 2, minimumFractionDigits: 2 })}`;

/**
 * Expiry P&L (solid, filled green above / red below zero) and model P&L
 * today (dashed blue) against spot.
 */
export function drawPnlChart(el, { spots, expiry, today, spot, strikes = [], breakevens = [], yTitle }) {
  const positive = expiry.map((v) => Math.max(v, 0));
  const negative = expiry.map((v) => Math.min(v, 0));
  const traces = [
    { x: spots, y: positive, type: "scatter", mode: "lines", line: { width: 0 }, fill: "tozeroy",
      fillcolor: "rgba(47,191,113,0.12)", hoverinfo: "skip" },
    { x: spots, y: negative, type: "scatter", mode: "lines", line: { width: 0 }, fill: "tozeroy",
      fillcolor: "rgba(239,83,80,0.12)", hoverinfo: "skip" },
    { x: spots, y: expiry, name: "At expiry", type: "scatter", mode: "lines",
      line: { color: COLORS.text, width: 2 }, hovertemplate: "%{y:$,.2f}<extra>At expiry</extra>" },
    { x: spots, y: today, name: "Today", type: "scatter", mode: "lines",
      line: { color: COLORS.accent, width: 1.6, dash: "dash" }, hovertemplate: "%{y:$,.2f}<extra>Today</extra>" },
  ];
  if (breakevens.length) {
    traces.push({
      x: breakevens, y: breakevens.map(() => 0), type: "scatter", mode: "markers", name: "Breakeven",
      marker: { color: COLORS.plot, size: 7, line: { color: COLORS.text, width: 1.5 } },
      hovertemplate: "Breakeven %{x:$,.2f}<extra></extra>",
    });
  }
  const shapes = [vline(spot, COLORS.accent, "dot")];
  const annotations = [label(spot, `S ${spot.toFixed(2)}`, COLORS.accent)];
  for (const k of [...new Set(strikes)]) {
    shapes.push(vline(k, COLORS.faint, "dot"));
    annotations.push(label(k, `K ${k}`, COLORS.faint, 0));
  }
  const layout = baseLayout("Spot price at evaluation ($)", yTitle, {
    shapes,
    annotations,
    xaxis: axis("Spot price at evaluation ($)", { hoverformat: "$,.2f" }),
    yaxis: axis(yTitle, { tickformat: MONEY_TICKS, zeroline: true, zerolinecolor: COLORS.muted, zerolinewidth: 1 }),
    margin: { l: 64, r: 18, t: 22, b: 44 },
  });
  return Plotly.react(el, traces, layout, CONFIG);
}

/** Spot-by-volatility heatmap of model P&L today, centred so 0 is neutral. */
export function drawHeatmap(el, { spots, vols, pnl, spot, sigma }) {
  const absMax = Math.max(1e-9, ...pnl.flat().map(Math.abs));
  const trace = {
    type: "heatmap",
    x: spots,
    y: vols.map((v) => v * 100),
    z: pnl,
    zmin: -absMax,
    zmax: absMax,
    colorscale: [[0, COLORS.neg], [0.5, "#121826"], [1, COLORS.pos]],
    colorbar: { thickness: 10, outlinewidth: 0, tickfont: { family: FONT_NUM, size: 10, color: COLORS.muted }, tickformat: MONEY_TICKS },
    hovertemplate: "Spot %{x:$,.2f}<br>Vol %{y:.1f}%<br>P&L %{z:$,.2f}<extra></extra>",
    xgap: 1,
    ygap: 1,
  };
  const marker = {
    x: [spot], y: [sigma * 100], type: "scatter", mode: "markers", hoverinfo: "skip",
    marker: { symbol: "x-thin", size: 10, line: { color: COLORS.text, width: 2 } },
  };
  const layout = baseLayout("Spot ($)", "Volatility (% p.a.)", {
    hovermode: "closest",
    xaxis: axis("Spot ($)", { tickprefix: "$" }),
    yaxis: axis("Volatility (% p.a.)", { ticksuffix: "%" }),
    margin: { l: 64, r: 10, t: 14, b: 44 },
  });
  return Plotly.react(el, [trace, marker], layout, CONFIG);
}

/** Percentile bands, median and a sample of simulated price paths. */
export function drawPaths(el, { days, samplePaths, percentiles }) {
  const traces = samplePaths.map((path) => ({
    x: days, y: path, type: "scatter", mode: "lines", hoverinfo: "skip",
    line: { color: "rgba(124,134,150,0.22)", width: 0.8 },
  }));
  const band = (lo, hi, alpha, name) => [
    { x: days, y: percentiles[lo], type: "scatter", mode: "lines", line: { width: 0 }, hoverinfo: "skip" },
    { x: days, y: percentiles[hi], type: "scatter", mode: "lines", line: { width: 0 }, fill: "tonexty",
      fillcolor: `rgba(77,142,255,${alpha})`, name, hoverinfo: "skip" },
  ];
  traces.push(...band("p5", "p95", 0.1, "5–95th"), ...band("p25", "p75", 0.18, "25–75th"));
  traces.push(
    { x: days, y: percentiles.p95, type: "scatter", mode: "lines", line: { width: 0 }, name: "95th",
      hovertemplate: "%{y:$,.2f}<extra>95th pct</extra>" },
    { x: days, y: percentiles.p50, type: "scatter", mode: "lines", name: "Median",
      line: { color: COLORS.accent, width: 2 }, hovertemplate: "%{y:$,.2f}<extra>Median</extra>" },
    { x: days, y: percentiles.p5, type: "scatter", mode: "lines", line: { width: 0 }, name: "5th",
      hovertemplate: "%{y:$,.2f}<extra>5th pct</extra>" },
  );
  const layout = baseLayout("Days from today", "Spot ($)", {
    xaxis: axis("Days from today", { hoverformat: ".1f" }),
    yaxis: axis("Spot ($)", { tickprefix: "$" }),
  });
  return Plotly.react(el, traces, layout, CONFIG);
}

/** Histogram of simulated P&L, bars coloured by sign, with mean / VaR / CVaR lines. */
export function drawPnlHistogram(el, { edges, counts, expected, varValue, cvar, total }) {
  const centers = counts.map((_, i) => (edges[i] + edges[i + 1]) / 2);
  const widths = counts.map((_, i) => edges[i + 1] - edges[i]);
  const trace = {
    type: "bar",
    x: centers,
    y: counts.map((c) => (100 * c) / total),
    width: widths,
    marker: { color: centers.map((c) => (c >= 0 ? "rgba(47,191,113,0.7)" : "rgba(239,83,80,0.7)")), line: { width: 0 } },
    customdata: counts.map((c, i) => [edges[i], edges[i + 1], c]),
    hovertemplate: "%{customdata[0]:$,.0f} to %{customdata[1]:$,.0f}<br>%{y:.2f}% of paths (%{customdata[2]})<extra></extra>",
  };
  const layout = baseLayout("P&L at expiry ($)", "Share of paths (%)", {
    hovermode: "closest",
    bargap: 0,
    xaxis: axis("P&L at expiry ($)", { tickformat: MONEY_TICKS }),
    yaxis: axis("Share of paths (%)", { ticksuffix: "%" }),
    margin: { l: 64, r: 18, t: 22, b: 44 },
    shapes: [vline(expected, COLORS.accent, "solid", 1.5), vline(varValue, COLORS.neg, "dash", 1.5), vline(cvar, COLORS.neg, "dot", 1.5)],
    annotations: [label(expected, `Mean ${money(expected)}`, COLORS.accent, 1)].concat(
      Math.abs(varValue - cvar) <= 0.005 * Math.max(1, edges[edges.length - 1] - edges[0])
        ? [label(varValue, `VaR = CVaR ${money(varValue)}`, COLORS.neg, 0.88, "left", true)]
        : [label(varValue, `VaR ${money(varValue)}`, COLORS.neg, 0.88, "left", true),
           label(cvar, `CVaR ${money(cvar)}`, COLORS.neg, 0.76, "right", true)],
    ),
  });
  return Plotly.react(el, [trace], layout, CONFIG);
}

/** Empty chart with a centred message (e.g. no strategy legs). */
export function drawMessage(el, text) {
  return Plotly.react(el, [], {
    paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: COLORS.plot,
    xaxis: { visible: false }, yaxis: { visible: false }, margin: { l: 0, r: 0, t: 0, b: 0 },
    annotations: [{ text, showarrow: false, font: { color: COLORS.muted, size: 12 }, xref: "paper", yref: "paper", x: 0.5, y: 0.5 }],
  }, CONFIG);
}

export function resizeCharts(root) {
  root.querySelectorAll(".js-plotly-plot").forEach((el) => Plotly.Plots.resize(el));
}
