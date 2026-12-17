// Day player: draws one day on Queensland's grid at a chosen moment.
//
// Streamlit calls the exported function every time the component is drawn, passing
// `component`. We use two things from it:
//   data          = the payload from src/player.py build_payload() (288 rows as lists)
//   parentElement = the shadow root holding day_player.html (so our CSS stays private)
//
// The whole picture comes from ONE number: t, the minute of the day (0 to 1440).
// render(t) works out every value at that minute and updates the scene, chips and chart.
// Task 3 draws a still picture at the day's lowest demand. Task 4 makes t move.

// ---------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------
const SVG_NS = "http://www.w3.org/2000/svg";
const DAY_MINUTES = 1440;
const SCENE_H = 375;       // scene height in SVG units; must match the viewBox in day_player.html

// Same meaning colours as app/common.py.
const COLOURS = {
  solar: "#e3b21b",
  rooftopFill: "rgba(246, 221, 107, 0.5)",
  sun: "#f0c23a",
  windHydro: "#2fa39a",
  coalGas: "#8c7b6b",
  neutral: "#6b7c92",
  store: "#b39ddb",        // batteries charging (light purple)
  release: "#6a3fb5",      // batteries discharging (dark purple)
  red: "#c0392b",          // ONLY for "at or below $0"
  nightSky: "#16243a",     // the site banner's colour
  daySky: "#2a4d78",
  wire: "#3a4d68",
};

// Scene layout, in SVG units (viewBox 0 0 400 SCENE_H). Sources on the left, the grid hub
// in the middle, where the power goes on the right.
const NODES = {
  solar:     { x: 75,  y: 125, r: 20, icon: "solar_power",           name: "Solar",          colour: COLOURS.solar },
  windHydro: { x: 75,  y: 212, r: 20, icon: "air",                   name: "Wind and hydro", colour: COLOURS.windHydro },
  coalGas:   { x: 75,  y: 299, r: 20, icon: "factory",               name: "Coal and gas",   colour: COLOURS.coalGas },
  grid:      { x: 200, y: 212, r: 26, icon: "bolt",                  name: "The grid",       colour: "#8a9ab0" },
  battery:   { x: 325, y: 170, r: 20, icon: "battery_charging_full", name: "Big batteries",  colour: COLOURS.store },
  homes:     { x: 325, y: 285, r: 20, icon: "home",                  name: "Homes and business", colour: "#8a9ab0" },
};
const LINKS = ["solar", "windHydro", "coalGas", "battery", "homes"];   // each one joins the grid hub
const SUN_ARC = { x0: 20, y0: 90, cx: 200, cy: -20, x1: 380, y1: 90 }; // a curve like the banner's

// Chart plot area, in SVG units (viewBox 0 0 400 168).
const CHART = { left: 40, right: 394, top: 8, bottom: 150 };

const ACTIVE_MW = 50;      // same threshold as src/player.py: above this, batteries count as busy
const SUN_MW = 100;        // same as src/player.py: night-time solar noise reads up to ~30 MW
const SPEED = 90;          // minutes of the day per real second: 1440 / 90 = a 16-second day
const STORY_FADE_MS = 200; // matches the 0.2s transition on .dp-story in day_player.css
const TOUCH_DEADBAND_PX = 6; // a finger must move this far sideways before it scrubs

// Flowing dots (plan, Task 4 Step 4). Counts and speeds are illustrative, not to scale.
const DOT = {
  max: 14,            // most dots on one wire
  mwPerDot: 450,      // one dot per 450 MW
  minMw: 40,          // no dots below this
  baseSpeed: 0.12,    // wire lengths per second, plus...
  mwPerSpeed: 9000,   // ...one more wire length per second for every 9,000 MW
  fade: 0.15,         // fade in over the first 15% of the wire, out over the last 15%
  radius: 2.2,
};
const DOT_COLOURS = {
  solar: COLOURS.solar, windHydro: COLOURS.windHydro, coalGas: "#b8a998",
  homes: "#dfe6ef", store: COLOURS.store, release: "#9b7be0",
};

// True when the visitor asked their device for less motion (an accessibility setting).
const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------
function svg(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}

function mw(value) {
  return `${(Math.round(value / 10) * 10).toLocaleString("en-AU")} MW`;
}

function clock(minute) {
  const m = Math.round(minute / 5) * 5;             // show whole 5-minute steps
  const hours = Math.floor(m / 60) % 24;
  const mins = String(m % 60).padStart(2, "0");
  const h12 = hours % 12 === 0 ? 12 : hours % 12;
  return `${h12}:${mins} ${hours < 12 ? "am" : "pm"}`;
}

function batteryText(v) {
  if (v.charge > ACTIVE_MW) return `Storing ${mw(v.charge)}`;
  if (v.discharge > ACTIVE_MW) return `Releasing ${mw(v.discharge)}`;
  return "Resting";
}

// Blend two "#rrggbb" colours: u = 0 gives a, u = 1 gives b.
function mixColour(a, b, u) {
  const pa = a.match(/\w\w/g).map((h) => parseInt(h, 16));
  const pb = b.match(/\w\w/g).map((h) => parseInt(h, 16));
  return "#" + pa.map((v, i) => Math.round(v + (pb[i] - v) * u).toString(16).padStart(2, "0")).join("");
}

// ---------------------------------------------------------------------------
// valuesAt(t): every number at minute t of the day.
// The data has one row per 5-minute interval END (minute 5, 10, ..., 1440), so a
// moment between two rows is a straight-line blend of them (linear interpolation).
// The story sentence doesn't blend: it's whichever interval t falls in.
// ---------------------------------------------------------------------------
const NUMERIC = ["demand", "price", "rooftop", "solar", "wind_hydro", "coal_gas", "charge", "discharge", "battery"];

function valuesAt(data, t) {
  const last = data.minute.length - 1;
  const i = Math.min(last, Math.max(0, Math.ceil(t / 5) - 1));   // the interval t falls in
  const out = { story: data.story[i] };
  if (i === 0) {                                                  // before 00:05: hold the first value
    for (const key of NUMERIC) out[key] = data[key][0];
    return out;
  }
  const frac = Math.min(1, Math.max(0, (t - data.minute[i - 1]) / 5));
  for (const key of NUMERIC) out[key] = data[key][i - 1] + (data[key][i] - data[key][i - 1]) * frac;
  return out;
}

// ---------------------------------------------------------------------------
// Build: create the drawings once for this day. Returns `ui`, the handles render() updates.
// ---------------------------------------------------------------------------
function buildScene(root, data) {
  const sceneSvg = root.querySelector(".dp-scene-svg");
  const overlay = root.querySelector(".dp-overlay");
  sceneSvg.replaceChildren();
  overlay.replaceChildren();
  const ui = { root, overlay, sceneBox: root.querySelector(".dp-scene"), nodeValue: {}, links: {}, linkEnds: {} };

  // Sky, stars and moon (they fade out by day).
  ui.sky = sceneSvg.appendChild(svg("rect", { x: 0, y: 0, width: 400, height: SCENE_H, fill: COLOURS.nightSky }));
  ui.stars = sceneSvg.appendChild(svg("g", { fill: "#eef2f7" }));
  [[40, 30], [120, 18], [210, 48], [300, 22], [360, 56], [160, 66], [262, 70], [90, 76]].forEach(([x, y], k) =>
    ui.stars.appendChild(svg("circle", { cx: x, cy: y, r: 0.8 + (k % 3) * 0.2 })));
  ui.moon = sceneSvg.appendChild(svg("g"));
  ui.moon.appendChild(svg("circle", { cx: 350, cy: 36, r: 9, fill: "#dfe6ef" }));
  ui.moonShadow = ui.moon.appendChild(svg("circle", { cx: 355, cy: 32, r: 8, fill: COLOURS.nightSky }));

  // The sun's path (dotted) and the sun with a soft halo.
  const a = SUN_ARC;
  sceneSvg.appendChild(svg("path", {
    d: `M${a.x0} ${a.y0} Q${a.cx} ${a.cy} ${a.x1} ${a.y1}`,
    fill: "none", stroke: COLOURS.sun, "stroke-opacity": 0.35, "stroke-dasharray": "2 4",
  }));
  ui.sunHalo = sceneSvg.appendChild(svg("circle", { r: 20, fill: COLOURS.sun, opacity: 0 }));
  ui.sun = sceneSvg.appendChild(svg("circle", { r: 11, fill: COLOURS.sun, opacity: 0 }));

  // Wires from each node's edge to the hub's edge. Task 4 sends dots along them.
  const hub = NODES.grid;
  for (const name of LINKS) {
    const n = NODES[name];
    const len = Math.hypot(hub.x - n.x, hub.y - n.y);
    const ux = (hub.x - n.x) / len, uy = (hub.y - n.y) / len;     // unit vector node -> hub
    const x1 = n.x + ux * (n.r + 3), y1 = n.y + uy * (n.r + 3);
    const x2 = hub.x - ux * (hub.r + 3), y2 = hub.y - uy * (hub.r + 3);
    // Sources flow node -> hub. Homes and (charging) batteries flow hub -> node.
    const outward = name === "homes" || name === "battery";
    const d = outward ? `M${x2} ${y2} L${x1} ${y1}` : `M${x1} ${y1} L${x2} ${y2}`;
    ui.links[name] = sceneSvg.appendChild(svg("path", { d, stroke: COLOURS.wire, "stroke-width": 1.5, fill: "none" }));
    ui.linkEnds[name] = outward ? { x1: x2, y1: y2, x2: x1, y2: y1 } : { x1, y1, x2, y2 };
  }

  // Dots: DOT.max circles per wire, made once. moveDots() places or hides them each frame.
  ui.dots = sceneSvg.appendChild(svg("g"));
  ui.dotPool = {};
  ui.phase = {};
  for (const name of LINKS) {
    ui.dotPool[name] = Array.from({ length: DOT.max }, () =>
      ui.dots.appendChild(svg("circle", { r: DOT.radius, opacity: 0 })));
    ui.phase[name] = 0;
  }

  // Node circles, a ring that shows how full the batteries are, then icons and labels.
  for (const [key, n] of Object.entries(NODES)) {
    sceneSvg.appendChild(svg("circle", {
      cx: n.x, cy: n.y, r: n.r, fill: n.colour, "fill-opacity": 0.2, stroke: n.colour, "stroke-width": 1,
    }));
    placeOverlay(overlay, "dp-icon dp-mi", n.x, n.y).textContent = n.icon;
    const label = placeOverlay(overlay, "dp-label", n.x, n.y + n.r + 4);
    label.innerHTML = `<b>${n.name}</b>`;
    if (key !== "grid") ui.nodeValue[key] = label.appendChild(document.createElement("span"));
  }
  const b = NODES.battery;
  ui.ringLength = 2 * Math.PI * (b.r + 4);
  ui.ring = sceneSvg.appendChild(svg("circle", {
    cx: b.x, cy: b.y, r: b.r + 4, fill: "none", stroke: COLOURS.store, "stroke-width": 3,
    "stroke-linecap": "round", "stroke-dasharray": `0 ${ui.ringLength}`, transform: `rotate(-90 ${b.x} ${b.y})`,
  }));

  // "Power is free" pill, just above the hub. Shown only while price <= $0.
  ui.pill = placeOverlay(overlay, "dp-pill", hub.x, hub.y - hub.r - 16);
  ui.pill.textContent = "Power is free";

  // Sunrise and sunset for THIS day: the first and last minute with real solar output.
  const sunny = data.minute.filter((m, i) => data.solar[i] > SUN_MW);
  ui.sunrise = sunny.length ? sunny[0] - 15 : 360;
  ui.sunset = sunny.length ? sunny[sunny.length - 1] + 15 : 1110;
  ui.maxSolar = Math.max(1, ...data.solar);

  buildChart(root, data, ui);
  return ui;
}

// An absolutely positioned HTML element over the scene, at SVG coordinates (x, y).
function placeOverlay(overlay, className, x, y) {
  const el = overlay.appendChild(document.createElement("div"));
  el.className = className;
  el.style.left = `${(x / 400) * 100}%`;
  el.style.top = `${(y / SCENE_H) * 100}%`;
  return el;
}

// ---------------------------------------------------------------------------
// Chart: the whole day's lines, drawn once. render() moves the cursor.
// ---------------------------------------------------------------------------
function buildChart(root, data, ui) {
  const chartSvg = root.querySelector(".dp-chart-svg");
  const axis = root.querySelector(".dp-chart-overlay");
  chartSvg.replaceChildren();
  axis.replaceChildren();
  const axisLabel = (className, sx, sy, text) => {
    const el = axis.appendChild(document.createElement("div"));
    el.className = className;
    el.style.left = `${(sx / 400) * 100}%`;
    el.style.top = `${(sy / 168) * 100}%`;
    el.textContent = text;
  };

  // y range from the day's own data, with a little headroom. Charging is drawn below zero.
  const top = Math.max(...data.demand, ...data.rooftop, ...data.discharge) * 1.08;
  const bottom = -Math.max(500, ...data.charge) * 1.15;
  const c = CHART;
  const x = (minute) => c.left + ((c.right - c.left) * minute) / DAY_MINUTES;
  const y = (value) => c.bottom - ((c.bottom - c.top) * (value - bottom)) / (top - bottom);
  ui.chartX = x;
  ui.chartY = y;

  // Gridlines every 2,000 MW (every 1,000 on a small day), labelled in thousands.
  const step = top > 6000 ? 2000 : 1000;
  for (let v = Math.ceil(bottom / step) * step; v <= top; v += step) {
    chartSvg.appendChild(svg("line", {
      x1: c.left, x2: c.right, y1: y(v), y2: y(v),
      stroke: "currentColor", "stroke-opacity": v === 0 ? 0.35 : 0.12,
    }));
    axisLabel("dp-axis dp-axis-y", c.left, y(v), v === 0 ? "0" : `${v / 1000}k`);
  }
  [[0, "12am"], [360, "6am"], [720, "noon"], [1080, "6pm"], [1440, "12am"]].forEach(([m, text]) => {
    const end = m === 0 ? " first" : m === DAY_MINUTES ? " last" : "";
    axisLabel("dp-axis dp-axis-x" + end, x(m), c.bottom, text);
  });

  // One SVG path per series. An "area" path runs along the values and back along zero.
  const line = (key, sign = 1) => data.minute.map((m, i) => `${i ? "L" : "M"}${x(m)} ${y(sign * data[key][i])}`).join(" ");
  const area = (key, sign = 1) => `M${x(data.minute[0])} ${y(0)} ` + line(key, sign).replace(/^M/, "L") +
    ` L${x(data.minute[data.minute.length - 1])} ${y(0)} Z`;

  chartSvg.appendChild(svg("path", { d: area("rooftop"), fill: COLOURS.rooftopFill, stroke: COLOURS.solar, "stroke-width": 1 }));
  chartSvg.appendChild(svg("path", { d: area("charge", -1), fill: COLOURS.store }));
  chartSvg.appendChild(svg("path", { d: area("discharge"), fill: COLOURS.release }));
  chartSvg.appendChild(svg("path", { d: line("demand"), fill: "none", stroke: COLOURS.neutral, "stroke-width": 2.2 }));

  // Cursor (where we are in the day) and a dot on the demand line.
  ui.cursor = chartSvg.appendChild(svg("line", { y1: c.top, y2: c.bottom, stroke: COLOURS.release, "stroke-width": 1.2 }));
  ui.cursorDot = chartSvg.appendChild(svg("circle", { r: 5, fill: COLOURS.neutral, stroke: "#fff", "stroke-width": 2 }));
}

// ---------------------------------------------------------------------------
// render(t): update everything for minute t.
// ---------------------------------------------------------------------------
function render(ui, data, t) {
  const v = valuesAt(data, t);
  const root = ui.root;

  // Sky: brighter with more solar (a cloudy day stays dimmer).
  const daylight = Math.min(1, v.solar / (0.5 * ui.maxSolar));
  const sky = mixColour(COLOURS.nightSky, COLOURS.daySky, daylight);
  ui.sky.setAttribute("fill", sky);
  ui.sceneBox.style.background = sky;               // the bands either side of the drawing match
  ui.moonShadow.setAttribute("fill", sky);
  ui.stars.setAttribute("opacity", 1 - daylight);
  ui.moon.setAttribute("opacity", 1 - daylight);

  // Sun: travels the arc from this day's sunrise to sunset (a quadratic Bezier curve).
  const up = t > ui.sunrise && t < ui.sunset;
  const u = Math.min(1, Math.max(0, (t - ui.sunrise) / (ui.sunset - ui.sunrise)));
  const a = SUN_ARC;
  const sx = (1 - u) ** 2 * a.x0 + 2 * (1 - u) * u * a.cx + u ** 2 * a.x1;
  const sy = (1 - u) ** 2 * a.y0 + 2 * (1 - u) * u * a.cy + u ** 2 * a.y1;
  for (const el of [ui.sun, ui.sunHalo]) { el.setAttribute("cx", sx); el.setAttribute("cy", sy); }
  ui.sun.setAttribute("opacity", up ? 0.35 + 0.65 * Math.min(1, v.solar / (0.5 * ui.maxSolar)) : 0);
  ui.sunHalo.setAttribute("opacity", up ? 0.25 * daylight : 0);

  // Node values. "Homes and business" use grid power plus their own rooftop solar.
  ui.nodeValue.solar.textContent = mw(v.solar);
  ui.nodeValue.windHydro.textContent = mw(v.wind_hydro);
  ui.nodeValue.coalGas.textContent = mw(v.coal_gas);
  ui.nodeValue.homes.textContent = mw(v.demand + v.rooftop);
  ui.nodeValue.battery.textContent = batteryText(v);

  // Wires glow a little with the power on them (Task 4 adds moving dots).
  const flows = { solar: v.solar, windHydro: v.wind_hydro, coalGas: v.coal_gas,
                  homes: v.demand + v.rooftop, battery: Math.max(v.charge, v.discharge) };
  for (const name of LINKS) {
    ui.links[name].setAttribute("stroke-width", flows[name] > 40 ? 1.5 + flows[name] / 2500 : 1.5);
  }

  // Battery ring: how full the batteries are (illustrative, see src/player.py battery_level).
  ui.ring.setAttribute("stroke-dasharray", `${(ui.ringLength * v.battery).toFixed(1)} ${ui.ringLength}`);

  // Free-power pill and the red price.
  const free = v.price <= 0;
  ui.pill.style.opacity = free ? 1 : 0;
  root.querySelector('[data-chip="time"]').textContent = clock(t);
  root.querySelector('[data-chip="solar"]').textContent = mw(v.solar);
  root.querySelector('[data-chip="battery"]').textContent = batteryText(v);
  const price = root.querySelector('[data-chip="price"]');
  price.textContent = `${v.price < 0 ? "−$" : "$"}${Math.abs(Math.round(v.price))}`;
  price.style.color = free ? COLOURS.red : "";

  // Story sentence for this moment (rules decided in src/player.py).
  setStory(ui, data.stories, v.story);

  // Chart cursor and timeline.
  const cx = ui.chartX(t);
  ui.cursor.setAttribute("x1", cx);
  ui.cursor.setAttribute("x2", cx);
  ui.cursorDot.setAttribute("cx", cx);
  ui.cursorDot.setAttribute("cy", ui.chartY(v.demand));
  root.querySelector(".dp-timeline").value = Math.round(t / 5) * 5;
}

// Move the dots on every wire by dt seconds (dt = 0 holds them still).
// Each wire has one phase (0 to 1) that keeps turning, like a rotating phasor. Its n
// dots sit 1/n apart around that cycle, like the phases of a polyphase system, so
// moving the one number moves them all and the spacing never drifts.
function moveDots(ui, v, dt) {
  const releasing = v.discharge > v.charge;        // same rule as the battery chip
  const flows = {
    solar: v.solar, windHydro: v.wind_hydro, coalGas: v.coal_gas,
    homes: v.demand + v.rooftop, battery: Math.max(v.charge, v.discharge),
  };
  for (const name of LINKS) {
    const mwNow = flows[name];
    const n = mwNow < DOT.minMw ? 0 : Math.min(DOT.max, Math.ceil(mwNow / DOT.mwPerDot));
    const speed = DOT.baseSpeed + mwNow / DOT.mwPerSpeed;
    ui.phase[name] = (ui.phase[name] + speed * dt) % 1;
    const e = ui.linkEnds[name];
    const reverse = name === "battery" && releasing;  // releasing: out of the batteries
    const colour = name === "battery" ? DOT_COLOURS[releasing ? "release" : "store"] : DOT_COLOURS[name];

    ui.dotPool[name].forEach((dot, k) => {
      if (k >= n) { dot.setAttribute("opacity", 0); return; }       // spare dot: hidden
      let f = (ui.phase[name] + (k + 0.5) / n) % 1;                 // how far along the wire
      if (reverse) f = 1 - f;
      const edge = Math.min(f, 1 - f) / DOT.fade;                   // fade near both ends
      dot.setAttribute("cx", e.x1 + (e.x2 - e.x1) * f);
      dot.setAttribute("cy", e.y1 + (e.y2 - e.y1) * f);
      dot.setAttribute("fill", colour);
      dot.setAttribute("opacity", Math.min(1, edge).toFixed(2));
    });
  }
}

// Change the story sentence only when it's a different one: fade out, swap, fade in.
// render() runs about 60 times a second while playing, so without the index check the
// sentence would restart its fade every frame.
function setStory(ui, stories, index) {
  if (index === ui.storyIndex) return;
  const first = ui.storyIndex === undefined;
  ui.storyIndex = index;
  const el = ui.root.querySelector(".dp-story");
  clearTimeout(ui.storyTimer);                     // a newer change cancels a half-done one
  if (first || reducedMotion()) {                  // first draw, or less motion asked for: no fade
    el.textContent = stories[index];
    el.classList.remove("dp-fading");
    return;
  }
  el.classList.add("dp-fading");                   // CSS fades it out over 200 ms
  ui.storyTimer = setTimeout(() => {
    el.textContent = stories[index];
    el.classList.remove("dp-fading");              // ...and back in with the new text
  }, STORY_FADE_MS);
}

// Drag to scrub on an element (the scene or the chart), with mouse, finger or pen.
//   on        = the entry point's listener helper (so clean-up removes these too)
//   toMinute  = turns a pointer event into a minute of the day
//   scrubTo   = jumps the player to that minute
// A mouse scrubs as soon as it's pressed. A finger scrubs only after moving
// TOUCH_DEADBAND_PX sideways, so starting a page scroll on the scene doesn't jump the
// clock. A finger tap that doesn't move jumps to that time when it lifts.
// CSS touch-action: pan-y leaves up/down swipes to the browser, which then sends
// pointercancel, and we let go.
function makeScrubbable(on, el, toMinute, scrubTo) {
  let drag = null;                                 // { id, startX, active } while pressed

  on(el, "pointerdown", (e) => {
    if (e.button !== 0) return;                    // left mouse button or a touch only
    drag = { id: e.pointerId, startX: e.clientX, active: e.pointerType === "mouse" };
    el.setPointerCapture(e.pointerId);             // keep getting moves even off the element
    if (drag.active) scrubTo(toMinute(e));
  });

  on(el, "pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.active && Math.abs(e.clientX - drag.startX) > TOUCH_DEADBAND_PX) drag.active = true;
    if (drag.active) scrubTo(toMinute(e));
  });

  on(el, "pointerup", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.active) scrubTo(toMinute(e));        // a tap: jump there
    drag = null;
  });

  on(el, "pointercancel", () => { drag = null; }); // the browser took it for scrolling
}

// ---------------------------------------------------------------------------
// Entry point, called by Streamlit.
// ---------------------------------------------------------------------------
export default function (component) {
  const { data, parentElement } = component;

  // When the date changes, Streamlit calls this function again on the SAME element with
  // the new day's data, without running the previous clean-up first (seen in testing:
  // two loops ran at once and the old one kept playing). So stop the old player
  // ourselves before starting this one. Only one loop ever runs.
  parentElement.dayPlayerStop?.();

  const root = parentElement.querySelector(".day-player");
  const ui = buildScene(root, data);
  const playButton = root.querySelector(".dp-play");
  const timeline = root.querySelector(".dp-timeline");

  // Player state. t is the only clock: everything on screen is drawn from it.
  let t = data.start_minute;                       // open paused at the day's lowest demand
  let playing = false;
  let frame = null;                                // id of the next animation frame we asked for
  let lastTime = null;                             // when the previous frame ran, in ms

  // One animation frame. The browser calls this once per screen refresh (about 60 a
  // second) with the current time. dt = real seconds since the last frame, so the day
  // plays at the same speed on a fast laptop and a slow phone.
  // The loop always runs, because the dots keep flowing while paused. Play only decides
  // whether the clock moves. (The browser stops calling it while the tab is hidden.)
  function tick(now) {
    const dt = lastTime === null ? 0 : Math.min(0.1, (now - lastTime) / 1000);  // capped: a tab
    lastTime = now;                                                           // coming back mustn't jump hours
    if (playing) {
      t = Math.min(DAY_MINUTES, t + dt * SPEED);
      render(ui, data, t);
      if (t >= DAY_MINUTES) setPlaying(false);     // midnight: stop at the end of the day
    }
    moveDots(ui, valuesAt(data, t), reducedMotion() ? 0 : dt);   // less motion: dots stay still
    frame = requestAnimationFrame(tick);           // ask for the next frame
  }

  function setPlaying(on) {
    playing = on;
    playButton.querySelector(".dp-mi").textContent = on ? "pause" : "play_arrow";
    playButton.setAttribute("aria-label", on ? "Pause" : "Play");
  }

  // Event listeners. Streamlit may call this function again on the same page (for
  // example after a rerun), so every listener is tied to one AbortController and
  // removed in the clean-up below. Otherwise each redraw would add another copy.
  const listeners = new AbortController();
  const on = (el, type, fn) => el.addEventListener(type, fn, { signal: listeners.signal });

  on(playButton, "click", () => {
    if (!playing && t >= DAY_MINUTES) t = 0;       // play at midnight starts the day again
    setPlaying(!playing);
  });

  // Dragging the timeline pauses and jumps to that time.
  on(timeline, "input", () => {
    setPlaying(false);
    t = Number(timeline.value);
    render(ui, data, t);
  });

  // Jump to a minute: pause, clamp to the day, redraw.
  function scrubTo(minute) {
    setPlaying(false);
    t = Math.min(DAY_MINUTES, Math.max(0, minute));
    render(ui, data, t);
  }

  // Scene: its whole width is the whole day.
  const scene = root.querySelector(".dp-scene");
  makeScrubbable(on, scene, (e) => {
    const box = scene.getBoundingClientRect();
    return ((e.clientX - box.left) / box.width) * DAY_MINUTES;
  }, scrubTo);

  // Chart: the screen point in the SVG's own units, then the plot area's x maps to minutes,
  // so the cursor lands right under the pointer.
  const chartSvg = root.querySelector(".dp-chart-svg");
  makeScrubbable(on, chartSvg, (e) => {
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(chartSvg.getScreenCTM().inverse());
    return ((p.x - CHART.left) / (CHART.right - CHART.left)) * DAY_MINUTES;
  }, scrubTo);

  setPlaying(false);                               // the button may still show the old day's pause icon
  render(ui, data, t);
  frame = requestAnimationFrame(tick);             // start the loop (dots flow from the start)

  // Stop this player: the animation loop, the story fade and the listeners.
  // Kept on the element, so the next call (a new date) can stop it first.
  function stop() {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
    clearTimeout(ui.storyTimer);
    listeners.abort();
    if (parentElement.dayPlayerStop === stop) delete parentElement.dayPlayerStop;
  }
  parentElement.dayPlayerStop = stop;

  // Returned function = clean-up, run by Streamlit when it removes the component
  // (for example, leaving the page).
  return stop;
}
