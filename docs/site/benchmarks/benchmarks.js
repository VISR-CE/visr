// Draws the benchmark charts in the browser from results.csv. The model and the Mermaid text mirror
// tools/perf_compare/charts.py; tools/test_perf_compare_sheet.py checks that both give the same chart text.
"use strict";

const SUITES = ["campaign", "combat", "cutscenes", "multiplayer", "co-op"];
const SUITE_NAMES = { campaign: "Campaign", combat: "Combat", cutscenes: "Cutscenes", multiplayer: "Multiplayer", "co-op": "Split-screen co-op", overall: "Overall" };
const DEFAULT_SUITE = "campaign";

function parseCsv(text) {
  const records = [];
  let row = [], field = "", quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { field += '"'; i++; }
      else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") { row.push(field); field = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(field); field = "";
      if (row.length > 1 || row[0] !== "") records.push(row);
      row = [];
    } else field += c;
  }
  if (field !== "" || row.length) { row.push(field); records.push(row); }
  const [header, ...body] = records;
  return body.map((values) => Object.fromEntries(header.map((name, i) => [name, values[i] ?? ""])));
}

const mean = (values) => values.reduce((a, b) => a + b, 0) / values.length;
// Snapped to 12 significant digits so `exp(log(x))` noise (it differs between engines) cannot decide the last shown digit of a tie. Mirrors _geometric_mean in charts.py.
const geometricMean = (values) => Number(Math.exp(mean(values.map(Math.log))).toPrecision(12));
function matches(row, filters) {
  return Object.entries(filters).every(([column, wanted]) =>
    (Array.isArray(wanted) ? wanted : [wanted]).map(String).includes(row[column] ?? ""));
}
function niceCeiling(value) {
  if (value <= 0) return 1;
  const magnitude = 10 ** Math.floor(Math.log10(value));
  for (const step of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (step * magnitude >= value) return step * magnitude;
  return 10 * magnitude;
}
const number = (value) => value.toFixed(1).replace(/\.0$/, "");
// Orders a port's builds: the numbers in the version (0.6.1, v1.0.2, build-314), then the date, then the build id; a version
// with no numbers sorts first. Positive when `a` is newer. Mirrors version_key in charts.py.
function compareBuilds(a, b) {
  const numbers = (e) => (e.version.match(/\d+/g) || []).map(Number);
  const [x, y] = [numbers(a), numbers(b)];
  for (let i = 0; i < Math.min(x.length, y.length); i++) if (x[i] !== y[i]) return x[i] - y[i];
  if (x.length !== y.length) return x.length - y.length;
  return a.date < b.date ? -1 : a.date > b.date ? 1 : a.build < b.build ? -1 : a.build > b.build ? 1 : 0;
}
const entryKey = (entry) => [entry.port, entry.version, entry.build].join("@");

// Extra per-build figures a chart spec lists under `query.details`; mirrors DETAILS in charts.py.
const DETAILS = { p95_ms: { unit: " ms", text: "95th-percentile frame time", geometric: true, places: 1 },
  on_time_pct: { unit: "%", text: "of frames on time", geometric: false, places: 1 },
  gpu_p50_ms: { unit: " ms", text: "median GPU time per rendered frame", geometric: true, places: 2 },
  gpu_p90_ms: { unit: " ms", text: "90th-percentile GPU time per rendered frame", geometric: true, places: 2 },
  cpu_p50_ms: { unit: " ms", text: "median CPU time per frame", geometric: true, places: 2 } };
// How a suite's windows (or an Overall's suites) combine for a details column. Mirrors _summarize in charts.py.
const summarize = (column, values) => (DETAILS[column].geometric ? geometricMean : mean)(values);

// Whether the row reports what the chart draws: its first metric, or for a `pair` chart (CPU and GPU time, two independent
// bars) either metric. Mirrors _has_value in charts.py.
const hasValue = (row, query) => (query.pair ? query.metrics : query.metrics.slice(0, 1)).some((name) => row[name] !== "");

// The device a row was measured on: its machine and chip (one device's hosts can differ in spelling), or the host when it
// has neither. Mirrors device_id in charts.py.
const deviceId = (row) => (row.machine || row.chip ? `${row.machine ?? ""}|${row.chip ?? ""}` : row.host ?? "");

// The row's label without a trailing " (host)": a build not measured on the device shown is named for the port and version, not
// for another device. Mirrors _without_device in charts.py.
const withoutDevice = (row, group) => {
  const names = new Set(group.flatMap((r) => [r.host, r.machine, r.platform]).filter(Boolean));
  const match = /^(.*) \((.+)\)$/.exec(row.label);
  return match && names.has(match[2]) ? match[1] : row.label;
};

// The platform's devices as {id, label}, the one named `first` (a label or an id) leading and the rest by label. A device's
// label is its host name that starts with its chip ("M6 Mac mini") when it has one, else the first host by name.
// Mirrors _all_devices in charts.py.
function allDevices(platformRows, first = "", deviceText = {}) {
  const hosts = new Map();
  for (const row of platformRows) {
    const id = deviceId(row);
    if (!hosts.has(id)) hosts.set(id, new Set());
    hosts.get(id).add(row.host);
  }
  const byText = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const found = [...hosts].map(([id, names]) => {
    const chip = id.slice(id.indexOf("|") + 1);
    const all = [...names].sort(byText);
    const named = chip ? all.filter((name) => name.startsWith(chip + " ")) : [];
    const label = (named.length ? named : all)[0];
    return { id, label, name: ((deviceText || {})[label] || {}).display || label };
  });
  const lead = (d) => (d.id === first || d.label === first ? 0 : 1);
  return found.sort((a, b) => lead(a) - lead(b) || byText(a.name, b.name));
}

// The devices a platform's charts can show: those with a result in a suite the page shows. Mirrors devices in charts.py.
function devices(platformRows, first = "", deviceText = {}) {
  const charted = new Set(platformRows.filter((row) => row.status === "ok" && SUITES.includes(row.suite)).map(deviceId));
  return allDevices(platformRows, first, deviceText).filter((d) => charted.has(d.id));
}

// The device a chart shows: the one `wanted` names (a label or an id), else the platform's reference device (the rows
// flagged reference_box), else none. Mirrors pick_device in charts.py.
function pickDevice(platformRows, wanted, deviceText = {}) {
  const found = devices(platformRows, "", deviceText);
  if (wanted) return found.find((d) => d.id === wanted || d.label === wanted || d.name === wanted) || null;
  const flagged = platformRows.find((row) => String(row.reference_box).toLowerCase() === "true");
  return (flagged && found.find((d) => d.id === deviceId(flagged))) || null;
}

// "a Mac mini", "an M1 iPad Pro": M, N, F, H, L, R, S and X before a digit are read as letters. Mirrors with_article.
const withArticle = (name) => (/^([AEIOUaeiou]|[MNFHLRSXmnfhlrsx]\d)/.test(name) ? "an " : "a ") + name;

// A paragraph's {device} and {pace} placeholders for the device shown. Mirrors fill_device_text in charts.py.
function fillDeviceText(text, label, deviceText, defaultPace = "the display rate") {
  const info = (deviceText || {})[label] || {};
  return text.replaceAll("{device}", info.name || withArticle(info.display || label)).replaceAll("{pace}", info.pace || defaultPace);
}

// The spec's paragraph with the device it is showing named in it. Mirrors section_paragraph in charts.py.
const sectionParagraph = (spec, built, deviceText) => fillDeviceText(spec.paragraph.trim(), built.box || spec.box || "", deviceText);

// The platform's rows without those of a device that devices.toml marks `hidden` (merged into a similar device): such a device
// has no picker entry and its builds do not appear. Mirrors visible_rows in charts.py.
function visibleRows(platformRows, deviceText) {
  const hidden = new Set(allDevices(platformRows).filter((d) => ((deviceText || {})[d.label] || {}).hidden).map((d) => d.id));
  return platformRows.filter((row) => !hidden.has(deviceId(row)));
}

// How a fallback build's runs were taken: the display rate (else the frame cap), the settings preset and the table's note.
// Mirrors _fallback in charts.py.
function fallbackInfo(rows, query) {
  const found = (column, skip) => (rows.find((r) => r[column] && !skip.includes(r[column])) || {})[column] || "";
  const raw = found("display_hz", []) || found("cap_fps", ["0"]);
  const cap = raw ? number(parseFloat(raw)) : "";
  const presets = [...new Set(rows.map((r) => r.quality_preset).filter(Boolean))].sort();
  const matched = query.filter.quality_preset || "";
  let note = cap ? `${cap} Hz display (presents once per refresh)` : "presents once per display refresh";
  if (presets.length && !(presets.length === 1 && presets[0] === matched)) note += matched ? `; ${presets.join(", ")} settings, not ${matched}` : `; ${presets.join(", ")} settings`;
  return { cap, preset: presets.join(", "), note };
}

function suiteValue(group, query, suite, device) {
  const box = group.filter((row) => deviceId(row) === device);
  const unsupported = group.filter((row) => row.suite === suite && row.status === "not_supported");
  if (unsupported.length) return [null, unsupported[0].notes || "not supported", "not_supported"];
  if (!box.length) {
    const measuredElsewhere = group.some((row) => row.status === "ok");
    const gone = measuredElsewhere ? [] : group.filter((row) => row.status === "unavailable" && row.notes).map((row) => row.notes);
    return [null, gone.length ? gone[0] : "not measured on this device", "not_measured"];
  }
  const mine = box.filter((row) => row.suite === suite);
  if (!mine.length) return [null, `no ${suite} measurements yet`, "not_measured"];
  const usable = new Map();
  // A port with no run on the device that meets `filter` (an app that cannot run uncapped) is drawn from the runs that meet
  // `fallback_filter`, marked as such. Mirrors _suite_value in charts.py.
  const fallback = query.fallback_filter;
  const useFallback = Boolean(fallback) && !box.some((row) => matches(row, query.filter) && hasValue(row, query));
  const wanted = useFallback ? fallback : query.filter;
  const candidates = mine.filter((row) => matches(row, wanted) && hasValue(row, query));
  candidates.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  for (const row of candidates) usable.set(row.window, row);
  if (!usable.size) {
    const skipped = mine.filter((row) => (row.status === "not_measured" || row.status === "unavailable") && row.notes);
    if (skipped.length) return [null, skipped[0].notes, "not_measured"];
    return [null, query.no_data_reason || "no matching measurement", "not_measured"];
  }
  // A suite bar covers the same windows for every port: a build with only some of them is listed, not drawn.
  const missing = ((query.suite_windows || {})[suite] || []).filter((name) => !usable.has(name));
  if (missing.length) return [null, `not measured in ${SUITE_NAMES[suite]}: ${missing.join(", ")}`, "not_measured"];
  const rows = [...usable.values()];
  const details = {};
  for (const column of query.details || []) {
    const values = rows.map((r) => r[column] ?? "");
    details[column] = values.some((v) => v === "") ? null
      : summarize(column, values.map(parseFloat));
  }
  // The first metric is the main bar series and the optional second one (a 1% low, or a 90th percentile) the next.
  const second = query.metrics.length > 1 ? query.metrics[1] : null;
  const main = query.metrics[0];
  // A `pair` chart's two values are independent: each is null unless every window reports it.
  const value = { avg: !query.pair || rows.every((r) => r[main] !== "") ? geometricMean(rows.map((r) => parseFloat(r[main]))) : null, details, windows: [...usable.keys()].sort(), low: second && rows.every((r) => r[second] !== "") ? geometricMean(rows.map((r) => parseFloat(r[second]))) : null, rows };
  if (value.avg === null && value.low === null) return [null, query.no_data_reason || "no matching measurement", "not_measured"];
  if (useFallback) value.fallback = fallbackInfo(rows, query);
  return [value, "", ""];
}

// The build each port draws by default: its newest version with data for the suite. For Overall, each port draws its
// newest version that has every suite of the set overallSuites picks with older versions allowed, and keeps its newest when
// none has them or the drawn set still leaves its pick out. Mirrors _default_builds in charts.py.
function defaultBuilds(entries, overall) {
  const candidates = new Map();
  for (const entry of [...entries].sort((a, b) => compareBuilds(b, a))) {
    if (entry.value === null) continue;
    if (!candidates.has(entry.port)) candidates.set(entry.port, []);
    candidates.get(entry.port).push(entry);
  }
  const chosen = new Map([...candidates].map(([port, items]) => [port, items[0]]));
  if (overall) {
    const { fits } = overallSuites([...candidates.values()]);
    [...candidates.keys()].forEach((port, i) => { if (fits[i]) chosen.set(port, fits[i]); });
    for (const e of overallSplit(entries.filter((x) => chosen.get(x.port) === x)).left) chosen.set(e.port, candidates.get(e.port)[0]);
  }
  return chosen;
}

function model(rows, query, suite, device = null, deviceText = {}, reasons = null) {
  const platformRows = visibleRows(rows.filter((row) => row.platform === query.platform), deviceText);
  const shownDevice = pickDevice(platformRows, device, deviceText);
  const deviceKey = shownDevice ? shownDevice.id : "\0";
  const groups = new Map();
  for (const row of platformRows) {
    const key = JSON.stringify([row.port, row.version, row.build]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  const entries = [];
  for (const group of groups.values()) {
    const first = group[0];
    // A build measured on several devices is named and dated by its rows on the one shown; the label loses a trailing "(device)".
    const here = group.filter((row) => deviceId(row) === deviceKey);
    const mine = here.length ? here : group;
    const entry = { port: first.port, port_name: first.port_name, version: first.version, build: first.build,
      label: withoutDevice((here.length ? here : group)[0], group), date: mine.map((r) => r.date).reduce((a, b) => (a > b ? a : b)),
      url: (group.find((r) => r.release_url) || {}).release_url || "",
      gpu_note: (query.no_gpu_notes || {})[first.port] || noGpuSentence(here.length ? here : group, reasons), port_note: (query.build_notes || {})[first.port] || "" };
    if (suite === "overall") {
      // Which suites count is decided per chart, from the builds drawn (see drawn()); here each build keeps its own suite values.
      const parts = SUITES.map((name) => suiteValue(group, query, name, deviceKey));
      entry.suites = {};
      SUITES.forEach((name, i) => { if (parts[i][0] !== null) entry.suites[name] = parts[i][0]; });
      if (Object.keys(entry.suites).length) { entry.value = { avg: 0, low: null, details: {}, rows: [] }; entry.reason = ""; entry.kind = ""; }
      else {
        entry.value = null; entry.reason = parts[0][1];
        entry.kind = new Set(parts.map((p) => p[2])).size === 1 && parts[0][2] === "not_supported" ? "not_supported" : "not_measured";
      }
    } else [entry.value, entry.reason, entry.kind] = suiteValue(group, query, suite, deviceKey);
    entries.push(entry);
  }
  const order = query.port_order || [];
  const rank = (e) => (order.includes(e.port) ? order.indexOf(e.port) : order.length);
  entries.sort((a, b) => rank(a) - rank(b) || (a.port < b.port ? -1 : a.port > b.port ? 1 : 0)
    || (a.date < b.date ? 1 : a.date > b.date ? -1 : 0) || (a.version < b.version ? -1 : a.version > b.version ? 1 : 0)
    || (a.build < b.build ? -1 : a.build > b.build ? 1 : 0));
  const chosen = defaultBuilds(entries, suite === "overall");
  for (const entry of entries) entry.default = chosen.get(entry.port) === entry;
  const built = { overall: suite === "overall", pair: Boolean(query.pair), entries, box: shownDevice ? shownDevice.label : "", name: shownDevice ? shownDevice.name : "", device: shownDevice ? shownDevice.id : "" };
  if (query.budget) built.budget_ms = budgetMs(platformRows, query, deviceKey, ((deviceText || {})[built.box] || {}).play_fps);
  return built;
}

// The frame budget in milliseconds for a per-frame-cost chart: 1000 divided by the lowest rate the charted runs on the device
// that report the metric were held to (the frame cap, else the display rate). Mirrors _budget_ms in charts.py.
function budgetMs(platformRows, query, device, playFps) {
  const rates = [];
  for (const row of platformRows) {
    if (deviceId(row) !== device || !matches(row, query.filter) || !hasValue(row, query)) continue;
    for (const column of ["cap_fps", "display_hz"]) {
      const rate = row[column] === "" || row[column] === undefined ? NaN : Number(row[column]);
      if (Number.isFinite(rate) && rate > 0) { rates.push(Math.round(rate)); break; }  // a 60 Hz display can report 59.8
    }
  }
  if (playFps && rates.length) return 1000 / playFps;
  return rates.length ? 1000 / Math.min(...rates) : null;
}
const round1 = (value) => Math.floor(value * 10 + 0.5) / 10;
const lowerIsBetter = (column) => column.endsWith("_ms") || /^(gpu_|cpu_|frame_cost)/.test(column);

// The builds list: one group per port in the model's order. `primary` is the build drawn by default (the newest version with
// data for the suite), or the newest version when none has data; `others` are the rest, newest first. Mirrors build_groups in charts.py.
function buildGroups(built) {
  const groups = new Map();
  for (const entry of built.entries) {
    if (!groups.has(entry.port)) groups.set(entry.port, []);
    groups.get(entry.port).push(entry);
  }
  return [...groups.values()].map((items) => {
    const ordered = [...items].sort((a, b) => compareBuilds(b, a));
    const primary = ordered.find((e) => e.default) || ordered[0];
    return { port: items[0].port, port_name: items[0].port_name, primary, others: ordered.filter((e) => e !== primary) };
  });
}

function pool(built, selected) {
  return built.entries.filter((e) => e.value !== null && (selected ? selected.has(entryKey(e)) : e.default));
}

const OVERALL_MIN_SUITES = 2;
// Every non-empty set of suites, smallest first, each in SUITES order: the order ties are broken in.
const SUITE_SETS = (() => {
  const sets = [];
  const pick = (start, size, chosen) => {
    if (chosen.length === size) { sets.push(chosen); return; }
    for (let i = start; i < SUITES.length; i++) pick(i + 1, size, [...chosen, SUITES[i]]);
  };
  for (let size = 1; size <= SUITES.length; size++) pick(0, size, []);
  return sets;
})();

// The suites Overall covers for groups of candidate builds, and for each group its first build that has all of them (null
// when none does). The set keeps the most groups among sets of at least OVERALL_MIN_SUITES suites (any set only when no build
// has that many), then keeps the most groups at their first (newest) build, then has the most suites, then comes first in
// suite order. Mirrors overall_suites in charts.py.
function overallSuites(groups) {
  let best = null;
  for (const names of SUITE_SETS) {
    const fits = groups.map((group) => group.find((e) => names.every((n) => e.suites[n])) || null);
    const key = [names.length >= OVERALL_MIN_SUITES ? 1 : 0, fits.filter(Boolean).length, fits.filter((e, i) => e && e === groups[i][0]).length, names.length];
    if (!key[1]) continue;
    const better = () => { for (let i = 0; i < key.length; i++) if (key[i] !== best.key[i]) return key[i] > best.key[i]; return false; };
    if (!best || better()) best = { key, suites: names, fits };
  }
  return best ? { suites: best.suites, fits: best.fits } : { suites: [], fits: groups.map(() => null) };
}

// Overall covers a set of at least two suites (fewer only when no build has two) and draws the builds that have all of them;
// of those sets it takes the one that draws the most builds, then the largest, then the first in suite order.
// Mirrors overall_split in charts.py.
function overallSplit(shown) {
  const { suites, fits } = overallSuites(shown.map((e) => [e]));
  const kept = fits.filter(Boolean);
  return { suites, kept, left: shown.filter((e) => !kept.includes(e)) };
}

function overallValue(entry, covered) {
  const parts = covered.map((name) => entry.suites[name]);
  const details = {};
  for (const column of new Set(parts.flatMap((p) => Object.keys(p.details || {})))) {
    const values = parts.map((p) => (p.details || {})[column]);
    details[column] = values.some((v) => v === null || v === undefined) ? null
      : summarize(column, values);
  }
  return { avg: parts.every((p) => p.avg !== null) ? geometricMean(parts.map((p) => p.avg)) : null, details, low: parts.every((p) => p.low !== null) ? geometricMean(parts.map((p) => p.low)) : null, rows: parts.flatMap((p) => p.rows) };
}

// The builds a chart draws. For Overall the geometric mean runs over the suites above, for the builds that have all of them.
function drawn(built, selected) {
  const shown = pool(built, selected);
  if (!built.overall) return shown;
  const { suites, kept } = overallSplit(shown);
  if (!suites.length) return [];
  return kept.map((e) => ({ ...e, value: overallValue(e, suites) }));
}

function joinNames(items) {
  return items.length === 1 ? items[0] : items.slice(0, -1).join(", ") + " and " + items[items.length - 1];
}

function overallNote(built, selected) {
  if (!built.overall) return "";
  const { suites, kept, left } = overallSplit(pool(built, selected));
  if (!kept.length) return "";
  let note = "Overall covers " + joinNames(suites.map((name) => SUITE_NAMES[name])) + ".";
  for (const e of left) {
    note += ` ${e.label}: not enough data for overall score. It lacks a suite the other builds share.`;
  }
  return note;
}

const NOT_IN_OVERALL = "not enough data for overall score";

// Why each build the chart does not draw is unavailable, by entry key: {kind, tag, reason}. A build with no data for the
// suite carries its own reason; for Overall, a build that lacks a suite the other builds cover is unavailable too, and so
// is an unticked build that ticking would leave out. The available ticked builds are exactly the ones drawn.
// Mirrors list_status in charts.py.
function listStatus(built, selected) {
  const status = {};
  const shown = pool(built, selected);
  const keys = new Set(shown.map(entryKey));
  for (const entry of built.entries) {
    const key = entryKey(entry);
    if (entry.value === null) {
      status[key] = { kind: entry.kind, tag: entry.kind === "not_supported" ? "not supported" : "not measured here", reason: entry.reason };
    } else if (built.overall) {
      const { suites, kept } = overallSplit(keys.has(key) ? shown : [...shown, entry]);
      if (!kept.includes(entry)) {
        status[key] = { kind: "not_in_overall", tag: NOT_IN_OVERALL, reason: "Overall averages at least two suites that the most drawn builds share, and this build lacks one of them." };
      }
    }
  }
  return status;
}

// Mermaid xychart reserves `plotReservedSpacePercent` (default 50, min 30) of chart width for the plot area; when
// a horizontal chart's left axis (title, ticks, padding, and widest label) exceeds the remaining share, Mermaid drops
// every label on that axis. Mirrors the matching constants and helpers in charts.py.
const PLOT_RESERVED_SPACE_PERCENT = 30;
const LEFT_AXIS_MAX_SHARE = 0.62; // stays below (100 - PLOT_RESERVED_SPACE_PERCENT)% with margin for wide glyphs
const DEFAULT_CANVAS_WIDTH = 520;
const DEFAULT_X_LABEL_FONT = 14;
const MIN_X_LABEL_FONT = 9;
const LEFT_AXIS_TITLE_OVERHEAD = 48;
const LEFT_AXIS_PLAIN_OVERHEAD = 20;
const GLYPH_EXTRA_WIDE_CENTS = 85;
const GLYPH_WIDE_CENTS = 75;
const GLYPH_NORMAL_CENTS = 58;
const WRAP_MAX_EM = 13.5;
const WRAP_LINE_HEIGHT_FACTOR = 1.15;
const WRAP_LINE_PAD = 8;
const ROW_BAND_HEIGHT = 26;
const BASE_CHART_HEIGHT = 120;

const X_AXIS_RE = /^\s*x-axis\s+"([^"]*)"\s+\[((?:"[^"]*"(?:,\s*)?)*)\][ \t]*$/m;
const VERSION_TOKEN_RE = /^(?:v\d.*|[a-z]+-v?\d.*|\d+(?:\.\d+)+.*|\d+|b(?=.*\d)[0-9a-f]{6,}|(?=.*\d)[0-9a-f]{7,})$/;
const FRONTMATTER_RE = /^---\r?\n([\s\S]*?)\r?\n---(\r?\n|$)/;
const TIER_COST = { 1: 1, 2: 10, 3: 100, 4: 1000 };

function glyphCents(text) {
  let total = 0;
  for (const ch of text) {
    if ("MWmw@%&+=".includes(ch)) total += GLYPH_EXTRA_WIDE_CENTS;
    else if (ch >= "A" && ch <= "Z") total += GLYPH_WIDE_CENTS;
    else total += GLYPH_NORMAL_CENTS;
  }
  return total;
}

const glyphEm = (text) => glyphCents(text) / 100;
const isVersionToken = (token) => VERSION_TOKEN_RE.test(token);

function wrapLabel(label, maxEm = WRAP_MAX_EM) {
  const tokens = label.trim() ? label.trim().split(/\s+/) : [];
  if (tokens.length <= 1) return [label];
  const maxCents = Math.round(maxEm * 100);
  if (glyphCents(tokens.join(" ")) <= maxCents) return [label];
  const tiers = [0];
  let parenDepth = 0;
  for (let i = 1; i < tokens.length; i++) {
    const prev = tokens[i - 1];
    parenDepth = Math.max(0, parenDepth + (prev.match(/\(/g) || []).length - (prev.match(/\)/g) || []).length);
    const cur = tokens[i];
    if (isVersionToken(cur) && !isVersionToken(prev)) tiers.push(1);
    else if (cur.startsWith("(")) tiers.push(2);
    else if (parenDepth > 0) tiers.push(4);
    else tiers.push(3);
  }
  const n = tokens.length;
  const dp = [[0, 0, 0, -1], ...Array.from({ length: n }, () => [1e9, 1e9, 1e9, -1])];
  const better = (a, b) => a[0] !== b[0] ? a[0] < b[0] : a[1] !== b[1] ? a[1] < b[1] : a[2] < b[2];
  for (let end = 1; end <= n; end++) {
    for (let start = 0; start < end; start++) {
      const cents = glyphCents(tokens.slice(start, end).join(" "));
      if (cents > maxCents && end - start > 1) continue;
      const cost = start > 0 ? TIER_COST[tiers[start]] : 0;
      const cand = [dp[start][0] + 1, dp[start][1] + cost, Math.max(dp[start][2], cents)];
      if (better(cand, dp[end])) dp[end] = [...cand, start];
    }
  }
  const lines = [];
  for (let idx = n; idx > 0; idx = dp[idx][3]) lines.push(tokens.slice(dp[idx][3], idx).join(" "));
  return lines.reverse();
}

function leftAxisFit(canvasWidth, labels, hasTitle, maxFont = DEFAULT_X_LABEL_FONT) {
  if (!labels.length) return { width: canvasWidth, labelFontSize: maxFont };
  const overhead = hasTitle ? LEFT_AXIS_TITLE_OVERHEAD : LEFT_AXIS_PLAIN_OVERHEAD;
  const widest = Math.max(0, ...labels.flatMap((label) => wrapLabel(label)).map(glyphEm));
  if (!widest) return { width: canvasWidth, labelFontSize: maxFont };
  const font = Math.min(maxFont, Math.floor((canvasWidth * LEFT_AXIS_MAX_SHARE - overhead) / widest));
  if (font >= MIN_X_LABEL_FONT) return { width: canvasWidth, labelFontSize: font };
  const width = Math.max(canvasWidth, Math.ceil((overhead + widest * MIN_X_LABEL_FONT) / LEFT_AXIS_MAX_SHARE));
  return { width, labelFontSize: MIN_X_LABEL_FONT };
}

function parseYamlMapping(block) {
  const root = {};
  const stack = [[-1, root]];
  for (const raw of block.split(/\r?\n/)) {
    if (!raw.trim() || raw.trimStart().startsWith("#")) continue;
    const indent = raw.length - raw.replace(/^ +/, "").length;
    const stripped = raw.trim();
    const colon = stripped.indexOf(":");
    if (colon < 0) continue;
    while (stack.length > 1 && stack[stack.length - 1][0] >= indent) stack.pop();
    const key = stripped.slice(0, colon).trim();
    const rest = stripped.slice(colon + 1).trim();
    const target = stack[stack.length - 1][1];
    if (rest === "{}") target[key] = {};
    else if (rest === "") { const child = {}; target[key] = child; stack.push([indent, child]); }
    else target[key] = rest;
  }
  return root;
}

function dumpYamlMapping(mapping, indent = 0) {
  const lines = [];
  const pad = " ".repeat(indent);
  for (const [key, value] of Object.entries(mapping)) {
    if (value && typeof value === "object" && !Array.isArray(value)) {
      if (!Object.keys(value).length) lines.push(`${pad}${key}: {}`);
      else { lines.push(`${pad}${key}:`); lines.push(...dumpYamlMapping(value, indent + 2)); }
    } else lines.push(`${pad}${key}: ${value}`);
  }
  return lines;
}

function applyXyConfig(text, { width, height, titleFontSize, plotReservedSpacePercent, xLabelFont, yLabelFont } = {}) {
  const match = FRONTMATTER_RE.exec(text);
  const data = match ? parseYamlMapping(match[1]) : {};
  const tail = match ? match[2] + text.slice(match[0].length) : (text ? "\n" + text : "");
  if (!data.config || typeof data.config !== "object") data.config = {};
  if (!data.config.xyChart || typeof data.config.xyChart !== "object") data.config.xyChart = {};
  const xy = data.config.xyChart;
  for (const [key, val] of [["width", width], ["height", height], ["titleFontSize", titleFontSize], ["plotReservedSpacePercent", plotReservedSpacePercent]]) {
    if (val === undefined) continue;
    if (val === null) delete xy[key];
    else xy[key] = String(val);
  }
  for (const [axisKey, font] of [["xAxis", xLabelFont], ["yAxis", yLabelFont]]) {
    if (font === undefined) continue;
    if (font !== null && font < DEFAULT_X_LABEL_FONT) {
      if (!xy[axisKey] || typeof xy[axisKey] !== "object") xy[axisKey] = {};
      xy[axisKey].labelFontSize = String(font);
    } else if (xy[axisKey] && typeof xy[axisKey] === "object") {
      delete xy[axisKey].labelFontSize;
      if (!Object.keys(xy[axisKey]).length) delete xy[axisKey];
    }
  }
  if (!Object.keys(xy).length) delete data.config.xyChart;
  return `---\n${dumpYamlMapping(data).join("\n")}\n---${tail}`;
}

function headerText(chart, palette, rows = 0, labels = [], hasTitle = true) {
  const colors = [...(palette || chart.palette || [])];
  const text = chart.header.trim().replace("__PALETTE__", colors.join(", "));
  const match = FRONTMATTER_RE.exec(text);
  const xy = (match ? parseYamlMapping(match[1]).config?.xyChart : null) || {};
  const baseWidth = /^\d+$/.test(String(xy.width ?? "")) ? Number(xy.width) : DEFAULT_CANVAS_WIDTH;
  const baseHeight = /^\d+$/.test(String(xy.height ?? "")) ? Number(xy.height) : BASE_CHART_HEIGHT;
  if (chart.horizontal && labels.length) {
    const { width, labelFontSize } = leftAxisFit(baseWidth, labels, hasTitle);
    const maxLines = Math.max(1, ...labels.map((label) => wrapLabel(label).length));
    const bandHeight = maxLines > 1 ? maxLines * Math.ceil(labelFontSize * WRAP_LINE_HEIGHT_FACTOR) + WRAP_LINE_PAD : ROW_BAND_HEIGHT;
    const height = Math.max(baseHeight, ROW_BAND_HEIGHT * rows + BASE_CHART_HEIGHT, labels.length * bandHeight + BASE_CHART_HEIGHT);
    return applyXyConfig(text, {
      width,
      height,
      plotReservedSpacePercent: PLOT_RESERVED_SPACE_PERCENT,
      xLabelFont: labelFontSize,
    });
  }
  const height = Math.max(baseHeight, ROW_BAND_HEIGHT * rows + BASE_CHART_HEIGHT);
  return rows > 0 || Object.hasOwn(xy, "height") ? applyXyConfig(text, { height }) : text;
}

// `rows`, for a chart that shares its plot geometry with its platform's other charts, replaces the drawn builds: every
// chart of the platform lists the same builds in the same order, a build without a value here drawn as an empty band.
function chartSource(spec, built, suite, selected, palette, rows = null) {
  const shown = rows || drawn(built, selected);
  if (!shown.length) return null;
  const chart = spec.chart, rename = spec.rename || {};
  const labels = shown.map((e) => (`${rename[e.port_name] || e.port_name} ${e.version}`
    + (e.label.endsWith("(pre-release)") ? " (pre-release)" : "")).replaceAll('"', "'"));
  // A pair chart's missing value is a bar that is not drawn: Mermaid gets 0 and a zero-length bar is hidden.
  const averages = shown.map((e) => (e.value.avg === null ? 0 : e.value.avg));
  const known = shown.map((e) => e.value.low).filter((low) => low !== null);
  // The 1% low never exceeds the average, so a low that rounds above it (a capped run) is drawn at the average.
  // A time series has no such ceiling: the 90th percentile is above the median by definition.
  const lower = lowerIsBetter(spec.query.metrics[0]);
  const withLows = known.length > 0 || Boolean(built.pair);
  // A frame-cost axis spans the frame budget, so a bar's length is its share of the budget; a bar over budget stretches it.
  const yMax = chart.y_max ?? (built.budget_ms
    ? Math.max(round1(built.budget_ms), Math.ceil(Math.max(...averages, ...known) * 1.05 * 10) / 10)
    : niceCeiling(Math.max(...averages, ...known) * 1.25));
  const head = chart.horizontal ? "xychart-beta horizontal" : "xychart-beta";
  // A chart sharing a frame keeps a short title, so it fits the same width as its siblings' titles.
  const unit = (chart.title_unit || "uncapped fps") + (built.budget_ms && !rows ? ` against the ${number(built.budget_ms)} ms frame budget` : "");
  const title = `${SUITE_NAMES[suite]}: ${unit}, ${built.name || built.box || spec.box || ""}`.replaceAll('"', "'");
  // Both series share one band per build; `groupBars` splits each band between the two bars. Mirrors `source` in charts.py.
  const lows = shown.map((e) => (e.value.low === null ? 0 : lower ? e.value.low : Math.min(e.value.low, e.value.avg)));
  return [headerText(chart, palette, shown.length * (withLows || rows ? 2 : 1), chart.horizontal ? labels : [], Boolean(chart.x_label)), head, `    title "${title}"`,
    `    x-axis "${chart.x_label || ""}" [${labels.map((l) => `"${l}"`).join(", ")}]`,
    `    y-axis "${chart.y_label || ""}" ${number(chart.y_min ?? 0)} --> ${number(yMax)}`,
    `    bar [${averages.map(number).join(", ")}]`,
    withLows ? `    bar [${lows.map(number).join(", ")}]` : ""].filter(Boolean).join("\n");
}

function legendText(spec) {
  const marks = spec.chart.marks || [];
  return spec.series_labels.map((name, i) => `${marks[i % marks.length]} ${name}`).join(" ");
}

function detailText(entry, columns) {
  const parts = [];
  for (const column of columns) {
    const value = (entry.value.details || {})[column];
    if (value !== null && value !== undefined) {
      let text = value.toFixed(DETAILS[column].places);
      if (text.includes(".")) text = text.replace(/\.?0+$/, "");
      parts.push(`${text}${DETAILS[column].unit === "%" ? "%" : " ms"} ${DETAILS[column].text}`);
    }
  }
  if (parts.length) return parts.join(", ");
  if (entry.gpu_note && columns.every((c) => c.startsWith("gpu_"))) return entry.gpu_note;
  const what = columns.length === 1 && columns[0] === "on_time_pct" ? "on-time share"
    : columns.every((c) => c.startsWith("gpu_")) ? "GPU times" : "frame times";
  return `no ${what} reported`;
}

// The caption as [text, url] pieces; a piece with a url is a build's label, linked to its release page.
function missingWindows(entry, windows) {
  const have = entry.value.windows;
  const missing = (windows || []).filter((name) => have && !have.includes(name));
  return missing.length ? `; ${missing.join(", ")} not measured yet` : "";
}

function captionParts(built, selected, columns, windows) {
  const shown = drawn(built, selected);
  if (!shown.length) return [];
  columns = columns || [];
  // With no windows listed in the spec, a build that lacks a window another drawn build has is flagged.
  if (!windows || !windows.length) windows = [...new Set(shown.flatMap((e) => e.value.windows || []))].sort();
  const note = overallNote(built, selected);
  const parts = [[note ? note + " " : "", ""]];
  shown.forEach((e, i) => {
    parts.push([e.label, e.url || ""]);
    parts.push([` (build ${e.build || "unknown"}, measured ${e.date}` + (columns.length ? `; ${detailText(e, columns)}` : "") + missingWindows(e, windows)
      + ")" + (i < shown.length - 1 ? "; " : "."), ""]);
  });
  return parts;
}

function captionText(built, selected, columns, windows) {
  return captionParts(built, selected, columns, windows).map(([text]) => text).join("");
}

// The per-build figures under a chart as a table; mirrors caption_table in charts.py.
const DETAIL_HEADINGS = { p95_ms: "95th-percentile frame time (ms)", on_time_pct: "On time", gpu_p50_ms: "Median GPU time (ms)",
  gpu_p90_ms: "90th-percentile GPU time (ms)", cpu_p50_ms: "Median CPU time (ms)" };

function captionTable(built, selected, columns, windows) {
  const shown = drawn(built, selected);
  if (!shown.length) return null;
  columns = columns || [];
  if (!windows || !windows.length) windows = [...new Set(shown.flatMap((e) => e.value.windows || []))].sort();
  const rows = shown.map((e) => {
    const cells = columns.map((column) => {
      const value = (e.value.details || {})[column];
      if (value === null || value === undefined) return "\u2013";
      let text = value.toFixed(DETAILS[column].places);
      if (text.includes(".")) text = text.replace(/\.?0+$/, "");
      return text + (DETAILS[column].unit === "%" ? "%" : "");
    });
    let note = columns.length && cells.every((c) => c === "\u2013") ? detailText(e, columns) : "";
    if (note.endsWith(" reported") && (e.port_note || "").includes(note.slice(0, -" reported".length))) note = "";
    const gaps = missingWindows(e, windows).replace(/^; /, "");
    return { label: e.label, url: e.url || "", build: e.build || "unknown", measured: e.date, cells, notes: [e.port_note, e.value.fallback ? e.value.fallback.note : "", note, gaps].filter(Boolean).map((part) => part.replace(/\.$/, "")).join("; ") };
  });
  return { box: built.box, note: overallNote(built, selected), headings: columns.map((c) => DETAIL_HEADINGS[c]), rows };
}

// The sentence for why a build's ok rows carry no GPU time: the `[no-gpu: code]` tag in their notes, looked up in reasons.toml's
// no_gpu table. Empty when no row is tagged or the code is unknown, so the raw tag never reaches the page. Mirrors no_gpu_sentence in charts.py.
function noGpuSentence(group, reasons) {
  for (const row of group) {
    if (row.status !== "ok" || row.gpu_p50_ms) continue;
    const found = /\[no-gpu: ([^\]]+)\]/.exec(row.notes || "");
    if (found && reasons && reasons.no_gpu && Object.hasOwn(reasons.no_gpu, found[1])) return reasons.no_gpu[found[1]];
  }
  return "";
}

// Plain-language text for reason codes (docs/benchmarks/reasons.toml); unknown codes pass through.
function plainReason(reason, reasons) {
  if (Object.hasOwn(reasons.exact, reason)) return reasons.exact[reason];
  let match = /^no (.+) measurements yet$/.exec(reason);
  if (match) return reasons.patterns.no_suite_data.replace("{suite}", (SUITE_NAMES[match[1]] || match[1]).toLowerCase());
  match = /^not measured in (.+?): (.+)$/.exec(reason);
  if (match) return reasons.patterns.partial_suite.replace("{suite}", match[1]).replace("{windows}", match[2]);
  match = /^missing (.+)$/.exec(reason);
  if (match) return reasons.patterns.missing_suites.replace("{suites}", match[1]);
  return reason;
}

if (typeof module !== "undefined") module.exports = { mean, geometricMean, number, summarize, readHash, writeHash, requestedBuilds, drawList, visibleRows, unionTable, sharedRows, groupByPlatform, devices, pickDevice, deviceId, fillDeviceText, sectionParagraph, captionParts, headerText, leftAxisFit, wrapLabel, glyphEm, applyXyConfig, prepareMermaidSource, wrapAxisLabels, finishChart, fitCanvas, plainReason, noGpuSentence, parseCsv, model, chartSource, legendText, captionText, captionTable, entryKey, buildGroups, listStatus, overallSplit, defaultBuilds, NOT_IN_OVERALL, SUITES };

// ---- Page ----
function readHash() {
  const params = new URLSearchParams(location.hash.slice(1));
  return params;
}

function writeHash(state, groups) {
  const params = new URLSearchParams();
  if (state.suite !== DEFAULT_SUITE) params.set("suite", state.suite);
  for (const [platform, kind] of Object.entries(state.views || {})) if (kind !== "fps") params.set("view." + platform, kind);
  for (const [platform, label] of Object.entries(state.devices || {})) if (label !== state.defaultDevices[platform]) params.set("device." + platform, label);
  for (const group of groups) {
    const platform = group[0].query.platform;
    const list = (keys) => [...keys].sort().join(",");
    const chosen = list(state.selected[platform]);
    if (chosen !== list(requestedBuilds(group, state.models, new URLSearchParams()))) params.set("builds." + platform, chosen);
  }
  const text = params.toString();
  history.replaceState(null, "", text ? "#" + decodeURIComponent(text).replaceAll(" ", "%20") : location.pathname + location.search);
}

// The chart a spec draws: frame rate, or milliseconds per frame (CPU and GPU time).
function metricKind(spec) {
  const metric = spec.query.metrics[0];
  return spec.query.pair || metric.startsWith("gpu_") || metric.startsWith("cpu_") ? "ms" : "fps";
}
const KIND_LABELS = { fps: "FPS", ms: "Frame Time" };
const KIND_ORDER = ["fps", "ms"];

function el(tag, attributes, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes || {})) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

// The site's dark tokens (docs/site/style.css) for the chart screen; the bar colors come from each chart's header.
function mermaidConfig(dark) {
  if (!dark) return { startOnLoad: false };
  const ink = "#e8f6fa", line = "#93adb6";
  return { startOnLoad: false, theme: "base", themeVariables: { xyChart: {
    backgroundColor: "#10232b", titleColor: ink, xAxisTitleColor: ink, xAxisLabelColor: ink, xAxisTickColor: line,
    xAxisLineColor: line, yAxisTitleColor: ink, yAxisLabelColor: ink, yAxisTickColor: line, yAxisLineColor: line } } };
}

// Bar colors come from the site's tokens (`--chart-avg`, `--chart-low` in style.css), so light and dark both work.
function themePalette() {
  const style = getComputedStyle(document.documentElement);
  return ["--chart-avg", "--chart-low"].map((name) => style.getPropertyValue(name).trim());
}

// Mermaid's xychart draws its content flush to the edge of its canvas (the last tick label overhangs it). After
// rendering, this fits the view box to the content plus an even margin on all four sides. `svg` must be in the
// document so `getBBox` works. (Mermaid 11.12 has no gridline option, so the charts have none.)
// Mermaid draws both series across a band's full height, overlapping. This gives the average the band's upper half and the
// second value its lower half, touching, so a build is one pair under one axis label. A build without a second value keeps
// a half-height average bar, centered. Run before `labelBars`, which reads the bars' final geometry.
function groupBars(main, source) {
  const series = [...source.matchAll(/^\s*bar \[([^\]]*)\]/gm)].map((m) => m[1].split(",").map((v) => parseFloat(v)));
  const groups = [...main.querySelectorAll("g[class^='bar-plot-']")];
  if (groups.length !== series.length || series.length < 1 || series.length > 2) return;
  const [upper, lower = []] = groups.map((group) => [...group.querySelectorAll("rect")]);
  upper.forEach((top, i) => {
    const y = parseFloat(top.getAttribute("y")), h = parseFloat(top.getAttribute("height"));
    const hasLow = lower[i] && series[1][i] > 0;
    top.setAttribute("height", h / 2);
    // The millisecond chart pairs CPU above GPU, so a lone value keeps its half of the band; a lone fps average is centered.
    if (!hasLow && !/y-axis "[^"]*(\bms\b|millisecond)/i.test(source)) top.setAttribute("y", y + h / 4);
    if (lower[i]) { lower[i].setAttribute("y", y + h / 2); lower[i].setAttribute("height", h / 2); }
  });
}

// Prints each bar's value after its end: fps to one decimal, milliseconds to two. A zero-length bar (the other series' row)
// is hidden and has no label. The text uses the container's color, so it reads in light and dark.
function labelBars(main, source) {
  const series = [...source.matchAll(/^\s*bar \[([^\]]*)\]/gm)].map((m) => m[1].split(",").map((v) => parseFloat(v)));
  const axis = /y-axis "([^"]*)"/.exec(source);
  const milliseconds = axis && /\bms\b|millisecond/i.test(axis[1]);
  const text = (value) => value.toFixed(1);
  const groups = [...main.querySelectorAll("g[class^='bar-plot-']")];
  if (!series.length || groups.length !== series.length) return;
  const ns = "http://www.w3.org/2000/svg";
  groups.forEach((group, k) => {
    const rects = [...group.querySelectorAll("rect")];
    series[k].forEach((value, i) => {
      const rect = rects[i];
      if (!rect) return;
      if (!(value > 0)) { rect.setAttribute("display", "none"); return; }  // the other series' row: Mermaid draws a stub for a zero
      const label = document.createElementNS(ns, "text");
      label.setAttribute("x", parseFloat(rect.getAttribute("x")) + parseFloat(rect.getAttribute("width")) + 6);
      label.setAttribute("y", parseFloat(rect.getAttribute("y")) + parseFloat(rect.getAttribute("height")) / 2);
      label.setAttribute("dominant-baseline", "middle");
      label.setAttribute("fill", "currentColor");
      label.setAttribute("font-size", "18");
      label.setAttribute("font-weight", k ? "400" : "600");
      label.setAttribute("class", "bar-value");
      label.textContent = text(value);
      groups[0].parentNode.appendChild(label);
    });
  });
}

// Replace each horizontal chart's x-axis category label with a one-line placeholder matching its widest wrapped
// line (kept unique so band scales never collide), then restore the wrapped `<tspan>` lines in `wrapAxisLabels`.
function prepareMermaidSource(source) {
  if (!/^\s*xychart-beta\s+horizontal\b/m.test(source)) return source;
  const match = X_AXIS_RE.exec(source);
  if (!match) return source;
  const labels = [...match[2].matchAll(/"([^"]*)"/g)].map((m) => m[1]);
  const seen = new Set();
  const placeholders = labels.map((label, idx) => {
    const lines = wrapLabel(label);
    let p = lines.reduce((best, line) => (glyphEm(line) > glyphEm(best) ? line : best), lines[0]);
    if (seen.has(p)) {
      let n = idx + 1;
      let candidate;
      do {
        const tag = String(n++);
        candidate = p.length > tag.length ? p.slice(0, -tag.length) + tag : p + tag;
      } while (seen.has(candidate));
      p = candidate;
    }
    seen.add(p);
    return p;
  });
  return source.replace(X_AXIS_RE, (_, title) => `    x-axis "${title}" [${placeholders.map((p) => `"${p}"`).join(", ")}]`);
}

function wrapAxisLabels(svg, source) {
  if (!/^\s*xychart-beta\s+horizontal\b/m.test(source)) return;
  const match = X_AXIS_RE.exec(source);
  if (!match) return;
  const labels = [...match[2].matchAll(/"([^"]*)"/g)].map((m) => m[1]);
  const nodes = [...svg.querySelectorAll("g.left-axis g.label text")];
  if (nodes.length !== labels.length) return;
  const ns = "http://www.w3.org/2000/svg";
  const doc = svg.ownerDocument || document;
  nodes.forEach((node, i) => {
    const label = labels[i];
    const lines = wrapLabel(label);
    if (lines.length <= 1) {
      node.textContent = label;
      return;
    }
    const fontSize = parseFloat(node.getAttribute("font-size")) || DEFAULT_X_LABEL_FONT;
    const lineHeight = fontSize * WRAP_LINE_HEIGHT_FACTOR;
    node.textContent = "";
    lines.forEach((line, k) => {
      const tspan = doc.createElementNS(ns, "tspan");
      tspan.setAttribute("x", "0");
      tspan.setAttribute("y", String(Math.round((k - (lines.length - 1) / 2) * lineHeight * 100) / 100));
      tspan.setAttribute("dominant-baseline", "middle");
      tspan.textContent = line;
      node.appendChild(tspan);
    });
  });
}

function finishChart(svg, source, pad = 22, shared = false) {
  const main = svg.querySelector("g.main");
  if (!main) return svg;
  if (source) { wrapAxisLabels(svg, source); groupBars(main, source); labelBars(main, source); }
  const background = main.querySelector("rect.background");
  if (shared) {
    // Charts that share a frame keep the canvas Mermaid drew (the same size for each), so the axes do not move between them;
    // only the right margin grows, for the value labels.
    const canvas = svg.viewBox.baseVal;
    const view = [Math.floor(canvas.x - pad), Math.floor(canvas.y - pad), Math.ceil(canvas.width + 2 * pad + 40), Math.ceil(canvas.height + 2 * pad)];
    svg.setAttribute("viewBox", view.join(" "));
    svg.style.maxWidth = view[2] + "px";
    if (background) for (const [name, value] of [["x", view[0]], ["y", view[1]], ["width", view[2]], ["height", view[3]]]) background.setAttribute(name, value);
    return svg;
  }
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const child of main.children) {
    if (child === background || !child.getBBox) continue;
    const box = child.getBBox();
    if (!box.width && !box.height) continue;
    x0 = Math.min(x0, box.x); y0 = Math.min(y0, box.y); x1 = Math.max(x1, box.x + box.width); y1 = Math.max(y1, box.y + box.height);
  }
  if (Number.isFinite(x0)) {
    const view = [Math.floor(x0 - pad), Math.floor(y0 - pad), Math.ceil(x1 - x0 + 2 * pad), Math.ceil(y1 - y0 + 2 * pad)];
    svg.setAttribute("viewBox", view.join(" "));
    svg.style.maxWidth = view[2] + "px";
    if (background) for (const [name, value] of [["x", view[0]], ["y", view[1]], ["width", view[2]], ["height", view[3]]]) background.setAttribute(name, value);
  }
  return svg;
}

// For the pre-rendered fallback: mount the SVG text off screen, finish it and give back its markup.

// For the pre-rendered fallback: mount the SVG text off screen, finish it and give back its markup.
function finishChartSvg(text, source) {
  const stage = document.createElement("div");
  stage.style.cssText = "position:absolute;left:-10000px;top:0;width:900px;visibility:hidden";
  stage.innerHTML = text;
  document.body.append(stage);
  const svg = finishChart(stage.querySelector("svg"), source);
  const markup = svg.outerHTML;
  stage.remove();
  return markup;
}

// A build that a shared chart does not draw keeps its band; this says why beside the axis.
function markUnmeasured(svg, rows) {
  const group = svg.querySelector("g[class^='bar-plot-']");
  if (!group) return;
  const rects = [...group.querySelectorAll("rect")];
  rows.forEach((row, i) => {
    if (!row.placeholder || !rects[i]) return;
    const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
    text.setAttribute("x", parseFloat(rects[i].getAttribute("x")) + 8);
    text.setAttribute("y", parseFloat(rects[i].getAttribute("y")) + parseFloat(rects[i].getAttribute("height")) / 2);
    text.setAttribute("dominant-baseline", "middle");
    text.setAttribute("fill", "currentColor");
    text.setAttribute("font-size", "16");
    text.setAttribute("font-style", "italic");
    text.setAttribute("opacity", "0.7");
    text.textContent = row.placeholder;
    group.parentNode.appendChild(text);
  });
}

// The ticked builds a platform's charts share: every chart's own defaults together, or the builds a link names. A link holds
// one `builds.<platform>` list; an older link holds a list per chart (by its slug), and a chart it leaves out keeps its defaults.
// The defaults mirror group_defaults in charts.py.
function requestedBuilds(group, models, params) {
  const keys = (text) => text.split(",").filter(Boolean);
  const all = params.get("builds." + group[0].query.platform);
  if (all !== null) return new Set(keys(all));
  return new Set(group.flatMap((spec) => {
    const own = params.get(spec.slug);
    return own !== null ? keys(own) : models[spec.slug].entries.filter((e) => e.default).map(entryKey);
  }));
}

// One selection per platform: ticking a build in one chart ticks it in every chart of the platform.
const selectedBuilds = (state, spec) => state.selected[spec.query.platform];

// What a band without a bar says: the build has no value in this chart, or it has one that Overall cannot average with the rest.
function placeholderText(entry) {
  return entry && entry.value !== null ? NOT_IN_OVERALL : "not measured";
}

// The builds every chart of a platform draws: the union of what each chart draws, in the first chart's order. A build that this
// chart does not draw keeps its band, and `placeholder` is what the band says.
function sharedRows(group, state) {
  const found = new Map();
  for (const spec of group) {
    for (const e of drawn(state.models[spec.slug], selectedBuilds(state, spec))) if (!found.has(entryKey(e))) found.set(entryKey(e), e);
  }
  const order = group.flatMap((spec) => state.models[spec.slug].entries.map(entryKey));
  const keys = [...found.keys()].sort((a, b) => order.indexOf(a) - order.indexOf(b));
  return Object.fromEntries(group.map((spec) => {
    const mine = new Map(drawn(state.models[spec.slug], selectedBuilds(state, spec)).map((e) => [entryKey(e), e]));
    const own = new Map(state.models[spec.slug].entries.map((e) => [entryKey(e), e]));
    return [spec.slug, keys.map((key) => mine.get(key) || { ...found.get(key), value: { avg: 0, low: null, fallback: found.get(key).value && found.get(key).value.fallback }, placeholder: placeholderText(own.get(key)) })];
  }));
}

// Mermaid lays a chart out on a fixed canvas, so a canvas of the wrong shape leaves bands around the plot once the SVG is
// scaled into its device screen. This resizes the canvas to the screen's own shape: the view box `finishChart` builds adds
// 22 on every side and 40 on the right (for value labels), and the text is drawn at about its natural size (the view is at
// least 400 and at most 620 wide). A hidden screen has no size and keeps the spec's canvas. The title's font shrinks until
// the title fits the canvas.
function fitCanvas(text, container) {
  const style = getComputedStyle(container);
  const width = container.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  const height = container.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
  if (!(width > 0 && height > 0)) return text;
  let view = Math.min(620, Math.max(460, width));
  let canvas = Math.round(view - 84);
  const initialCanvas = canvas;
  const horizontal = /^\s*xychart-beta\s+horizontal\b/m.test(text);
  const xAxisMatch = X_AXIS_RE.exec(text);
  const hasTitle = Boolean(xAxisMatch && xAxisMatch[1]);
  const labels = xAxisMatch ? [...xAxisMatch[2].matchAll(/"([^"]*)"/g)].map((m) => m[1]) : [];
  let xFont = DEFAULT_X_LABEL_FONT;
  if (horizontal && labels.length) {
    const fit = leftAxisFit(canvas, labels, hasTitle, xFont);
    if (fit.width > canvas) {
      canvas = fit.width;
      view = canvas + 84;
    }
    xFont = fit.labelFontSize;
  }
  const yFont = initialCanvas < 440 ? 11 : DEFAULT_X_LABEL_FONT;
  // Each bar needs about 24 units, and multi-line wrapped labels need vertical room per band so adjacent ticks do not touch.
  const bars = /^\s*bar \[([^\]]*)\]/m.exec(text), pair = /^\s*bar \[[^\]]*\]\s*[\r\n]+\s*bar \[/m.test(text);
  const maxLines = horizontal && labels.length ? Math.max(1, ...labels.map((label) => wrapLabel(label).length)) : 1;
  const perBand = Math.max(24 * (pair ? 2 : 1), maxLines > 1 ? maxLines * Math.ceil(xFont * WRAP_LINE_HEIGHT_FACTOR) + WRAP_LINE_PAD : 0);
  const needed = bars ? perBand * bars[1].split(",").length + 110 : 120;
  const tall = Math.max(needed, Math.round(height * view / width - 44));
  const title = /^\s*title "([^"]*)"/m.exec(text);
  const titleSize = title ? Math.max(11, Math.min(16, Math.floor(canvas / (title[1].length * 0.56)))) : 16;
  return applyXyConfig(text, {
    width: canvas,
    height: tall,
    titleFontSize: titleSize,
    plotReservedSpacePercent: horizontal ? PLOT_RESERVED_SPACE_PERCENT : null,
    xLabelFont: xFont,
    yLabelFont: yFont,
  });
}

let renderCount = 0;
async function drawChart(container, spec, built, suite, selected, rows = null) {
  let text = chartSource(spec, built, suite, selected, themePalette(), rows);
  if (text !== null) text = fitCanvas(text, container);
  container.replaceChildren();
  if (text === null) {
    const anyData = built.entries.some((e) => e.value !== null);
    const nothingCommon = built.overall && anyData && pool(built, selected).length;
    container.append(el("p", { class: "bench-empty" }, !built.entries.length ? spec.empty
      : nothingCommon ? "No build in this chart has a suite to average."
      : anyData ? "Nothing is ticked." : "No build has data for this suite yet."));
    return;
  }
  try {
    // Mermaid measures text where it renders, so use a fixed-width off-screen box rather than the phone-width page.
    const stage = el("div", { style: "position:absolute;left:-10000px;top:0;width:900px;visibility:hidden" });
    document.body.append(stage);
    let svg;
    try { ({ svg } = await mermaid.render("bench-chart-" + ++renderCount, prepareMermaidSource(text), stage)); } finally { stage.remove(); }
    container.innerHTML = svg;
    const chart = container.querySelector("svg");
    finishChart(chart, text, 22, Boolean(rows));
    if (rows) markUnmeasured(chart, rows);
  } catch (error) {
    container.append(el("pre", {}, text));
  }
}

// The legend uses swatches in the chart's own colors (CSS tokens), not emoji.
function drawLegend(node, spec, count) {
  node.replaceChildren();
  const names = spec.series_labels.slice(0, count);
  names.forEach((name, i) => {
    node.append(el("span", { class: "swatch " + (i ? "low" : "avg"), "aria-hidden": "true" }), " " + name + (i < names.length - 1 ? "  " : ""));
  });
}

// Screenshot links mirror the thumbnail in build_item in site_page.py. A row links only a frame from its own device, and
// only one of the selected suite's scenes (the first the build has a frame for); no such frame, no thumbnail.
function shotScene(build, shots, suite) {
  const name = SUITE_NAMES[suite];
  if (!build || suite === "overall") return null;
  return (shots.scenes || []).find((scene) => scene.suite === name && build.scenes[scene.key])?.key || null;
}

function buildShot(entry, shots, device, suite) {
  const key = `${entry.port}@${entry.version}@${device}`;
  const build = shots?.builds?.[key];
  const scene = shotScene(build, shots, suite);
  if (!scene) return null;
  const path = "benchmarks/shots/" + build.scenes[scene];
  return el("a", { class: "build-shot", href: path, "data-shot": key, "data-scene": scene,
    "aria-label": `Screenshots of ${build.label}, ${SUITE_NAMES[suite]} suite`, title: "Captured on " + build.device },
  el("img", { src: path, width: "56", height: "42", alt: "", loading: "lazy", decoding: "async" }));
}

// One dialog serves every build row, including rows replaced when a chart or device changes.
function screenshotCarousel(root, shots) {
  let dialog, title, picker, image, missing, caption, strip, live, opener, currentBuild, currentScene;
  // Comparison: a second port's frame of the same scene over the first, revealed from the split to the right edge.
  let comparer, compareImage, compareMissing, splitInput, divider, mainTag, compareTag, compareBuild = "", split = 50, holding = false;
  // The manifest's rev changes whenever frames are re-encoded (aligned), so browsers never show a stale frame.
  const path = (file) => "benchmarks/shots/" + file + (shots.rev ? "?v=" + shots.rev : "");
  const available = () => shots.scenes.filter((scene) => shots.builds[currentBuild].scenes[scene.key]);
  function neighbor(step) {
    const scenes = available();
    const ordered = step > 0 ? shots.scenes : [...shots.scenes].reverse();
    const start = ordered.findIndex((scene) => scene.key === currentScene);
    for (let offset = 1; offset <= ordered.length; offset++) {
      const scene = ordered[(start + offset) % ordered.length];
      if (scenes.some((item) => item.key === scene.key)) return scene.key;
    }
    return currentScene;
  }
  function preload() {
    if (!dialog.open) return;
    const build = shots.builds[currentBuild];
    for (const step of [-1, 1]) {
      const file = build.scenes[neighbor(step)];
      if (file) { const next = new Image(); next.src = path(file); }
    }
  }
  function draw() {
    if (!dialog.open) return;
    const build = shots.builds[currentBuild];
    const scene = shots.scenes.find((item) => item.key === currentScene);
    title.textContent = build.label;
    picker.value = currentBuild;
    const file = build.scenes[currentScene];
    image.hidden = !file;
    missing.hidden = Boolean(file);
    image.removeAttribute("src");
    if (file) {
      const [width, height] = build.size[currentScene];
      image.width = width;
      image.height = height;
      image.alt = `${build.label}: ${scene.suite}, ${scene.label}`;
      image.src = path(file);
    } else {
      missing.textContent = `No screenshot of this scene for ${build.label}.`;
    }
    // A port with no frame of this scene can't be picked in either dropdown.
    const hasScene = (key) => Boolean(shots.builds[key]?.scenes[currentScene]);
    if (compareBuild === currentBuild || (compareBuild && !hasScene(compareBuild))) compareBuild = "";
    for (const option of picker.options) {
      option.disabled = option.value !== currentBuild && !hasScene(option.value);
      option.textContent = shots.builds[option.value].label + (hasScene(option.value) ? "" : " (no screenshot)");
    }
    comparer.value = compareBuild;
    for (const option of comparer.options) {
      if (option.value === "") continue;
      option.disabled = option.value === currentBuild || !hasScene(option.value);
      option.textContent = shots.builds[option.value].label + (hasScene(option.value) ? "" : " (no screenshot)");
    }
    drawCompare(build, scene);
    caption.replaceChildren(el("span", {}, `${scene.suite} · ${scene.label}`), el("span", {}, `Captured on ${build.device}`));
    if (strip.dataset.build !== currentBuild) strip.replaceChildren(...shots.scenes.map((item) => {
      const hasFrame = Boolean(build.scenes[item.key]);
      const button = el("button", { type: "button", "data-scene": item.key,
        title: hasFrame ? `${item.suite} · ${item.label}` : `No screenshot: ${item.suite} · ${item.label}` }, `${item.suite} · ${item.label}`);
      button.disabled = !hasFrame;
      button.addEventListener("click", () => { currentScene = item.key; draw(); });
      return button;
    }));
    strip.dataset.build = currentBuild;
    for (const button of strip.children) button.setAttribute("aria-current", button.dataset.scene === currentScene ? "true" : "false");
    const scenes = available();
    const index = scenes.findIndex((item) => item.key === currentScene);
    live.textContent = `${build.label}: ${scene.suite}, ${scene.label}, ${index < 0 ? "no screenshot" : `${index + 1} of ${scenes.length}`}`;
  }
  function drawCompare(build, scene) {
    const other = compareBuild ? shots.builds[compareBuild] : null;
    const on = Boolean(other);
    for (const node of [compareImage, compareMissing, divider, mainTag, compareTag]) node.hidden = !on;
    splitInput.parentElement.hidden = !on;
    dialog.classList.toggle("comparing", on);
    if (!on) { compareImage.removeAttribute("src"); return; }
    const file = other.scenes[currentScene];
    compareImage.hidden = !file;
    compareMissing.hidden = Boolean(file);
    if (file) {
      const [width, height] = other.size[currentScene];
      compareImage.width = width;
      compareImage.height = height;
      compareImage.alt = `${other.label}: ${scene.suite}, ${scene.label}`;
      if (compareImage.getAttribute("src") !== path(file)) compareImage.src = path(file);
    } else {
      compareImage.removeAttribute("src");
      compareMissing.textContent = `No screenshot of this scene for ${other.label}.`;
    }
    mainTag.textContent = build.label;
    compareTag.textContent = other.label;
    placeSplit();
  }
  // Holding Space shows the comparison across the whole frame; letting go returns to the split.
  function placeSplit() {
    const at = holding ? 0 : split;
    const clip = `inset(0 0 0 ${at}%)`;
    compareImage.style.clipPath = clip;
    compareMissing.style.clipPath = clip;
    divider.style.left = `${at}%`;
    divider.hidden = !compareBuild || holding;
    splitInput.value = String(split);
  }
  function setSplit(value) { split = Math.min(100, Math.max(0, value)); placeSplit(); }
  function move(step) { currentScene = neighbor(step); draw(); }
  // Left and Right step through the ports in the picker's order, keeping the scene, so the same moment can be
  // compared port to port; Up and Down step through the scenes.
  function movePort(step) {
    const values = Array.from(picker.options, (option) => option.value);
    const index = values.indexOf(currentBuild);
    if (index < 0) return;
    for (let offset = 1; offset < values.length; offset++) {
      const key = values[(index + step * offset + values.length * offset) % values.length];
      if (shots.builds[key].scenes[currentScene]) { currentBuild = key; draw(); return; }
    }
  }
  function create() {
    title = el("h2", { id: "shot-title" });
    const close = el("button", { type: "button", "aria-label": "Close", autofocus: "" }, "Close");
    close.addEventListener("click", () => dialog.close());
    picker = el("select", { id: "shot-port" });
    picker.addEventListener("change", () => { currentBuild = picker.value; draw(); });
    image = el("img", { decoding: "async", alt: "", draggable: "false" });
    image.addEventListener("load", preload);
    image.addEventListener("error", () => {
      if (!dialog.open) return;
      image.hidden = true;
      missing.hidden = false;
      missing.textContent = "This screenshot could not be loaded.";
    });
    missing = el("p", { class: "shot-missing" });
    comparer = el("select", { id: "shot-compare" });
    comparer.addEventListener("change", () => { compareBuild = comparer.value; holding = false; draw(); });
    compareImage = el("img", { class: "shot-compare-image", decoding: "async", alt: "", draggable: "false" });
    compareMissing = el("p", { class: "shot-missing shot-compare-missing" });
    divider = el("div", { class: "shot-divider", "aria-hidden": "true" }, el("span", { class: "shot-handle" }));
    mainTag = el("span", { class: "shot-tag shot-tag-main", "aria-hidden": "true" });
    compareTag = el("span", { class: "shot-tag shot-tag-compare", "aria-hidden": "true" });
    splitInput = el("input", { type: "range", min: "0", max: "100", step: "1", value: "50", id: "shot-split",
      "aria-label": "Comparison split: drag left to show more of the comparison" });
    splitInput.addEventListener("input", () => setSplit(Number(splitInput.value)));
    const stage = el("div", { class: "shot-stage" }, image, missing, compareImage, compareMissing, divider, mainTag, compareTag);
    let pointer;
    const splitAt = (event) => {
      const box = stage.getBoundingClientRect();
      setSplit(((event.clientX - box.left) / box.width) * 100);
    };
    let dragging = false;
    // The images would otherwise start the browser's own image drag instead of moving the split.
    stage.addEventListener("dragstart", (event) => event.preventDefault());
    stage.addEventListener("pointerdown", (event) => {
      if (compareBuild && event.isPrimary) {
        event.preventDefault();
        dragging = true;
        stage.setPointerCapture(event.pointerId);
        splitAt(event);
        return;
      }
      if (event.pointerType !== "touch" || !event.isPrimary) return;
      pointer = { id: event.pointerId, x: event.clientX, y: event.clientY };
      stage.setPointerCapture(event.pointerId);
    });
    stage.addEventListener("pointermove", (event) => { if (dragging) splitAt(event); });
    stage.addEventListener("pointercancel", () => { pointer = null; dragging = false; });
    stage.addEventListener("pointerup", (event) => {
      if (dragging) { dragging = false; return; }
      if (!pointer || pointer.id !== event.pointerId) return;
      const dx = event.clientX - pointer.x, dy = event.clientY - pointer.y;
      pointer = null;
      if (Math.abs(dx) >= 40 && Math.abs(dx) > Math.abs(dy)) move(dx < 0 ? 1 : -1);
    });
    const previous = el("button", { type: "button" }, "Previous");
    const next = el("button", { type: "button" }, "Next");
    previous.addEventListener("click", () => move(-1));
    next.addEventListener("click", () => move(1));
    caption = el("p", { class: "shot-caption" });
    strip = el("div", { class: "shot-scenes", role: "group", "aria-label": "Scenes" });
    live = el("p", { class: "shot-live", "aria-live": "polite", "aria-atomic": "true" });
    dialog = el("dialog", { class: "shot-dialog", "aria-labelledby": "shot-title" },
      el("div", { class: "shot-header" }, title, close),
      el("div", { class: "shot-picker" }, el("label", { for: "shot-port" }, "Port"), picker,
        el("label", { for: "shot-compare" }, "Compare"), comparer),
      stage, el("div", { class: "shot-split", hidden: "" }, splitInput,
        el("p", { class: "shot-hint" }, "Hold Space to see the comparison in full.")), caption, el("div", { class: "shot-controls" }, previous, next), strip, live);
    dialog.addEventListener("keydown", (event) => {
      if (event.key === " " && compareBuild && !event.altKey && !event.ctrlKey && !event.metaKey
          && !(event.target instanceof HTMLSelectElement)) {
        event.preventDefault();
        if (!holding) { holding = true; placeSplit(); }
        return;
      }
      if (event.target === picker || event.target === comparer || event.target === splitInput
          || event.altKey || event.ctrlKey || event.metaKey) return;
      const port = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (port) { event.preventDefault(); movePort(port); return; }
      if (event.target.closest(".shot-scenes")) return;
      const scene = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (scene) { event.preventDefault(); move(scene); }
    });
    const release = () => { if (holding) { holding = false; placeSplit(); } };
    dialog.addEventListener("keyup", (event) => { if (event.key === " ") { event.preventDefault(); release(); } });
    window.addEventListener("blur", release);
    dialog.addEventListener("close", () => { release(); image.removeAttribute("src"); compareImage.removeAttribute("src"); opener?.focus(); });
    document.body.append(dialog);
  }
  root.addEventListener("click", (event) => {
    const link = event.target.closest("a.build-shot");
    if (!link || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const build = shots.builds[link.dataset.shot];
    if (!build || typeof HTMLDialogElement === "undefined" || !HTMLDialogElement.prototype.showModal) return;
    event.preventDefault();
    if (!dialog) create();
    opener = link;
    currentBuild = link.dataset.shot;
    currentScene = link.dataset.scene || build.thumb_scene;
    // Only ports with frames from this same device are offered.
    const sameDevice = Object.entries(shots.builds).filter(([, other]) => other.device_id === build.device_id);
    picker.replaceChildren(...sameDevice.map(([key, other]) => el("option", { value: key }, other.label)));
    comparer.replaceChildren(el("option", { value: "" }, "None"),
      ...sameDevice.map(([key, other]) => el("option", { value: key }, other.label)));
    compareBuild = "";
    holding = false;
    dialog.showModal();
    draw();
  });
}

// One build's row. A build with no data for the chart is dimmed and disabled, tagged briefly, with the full reason in the
// row's tooltip and for screen readers. Mirrors build_item in site_page.py.
function buildItem(entry, spec, state, off) {
  const key = entryKey(entry);
  const input = el("input", { type: "checkbox", value: key });
  const name = el("span", { class: "build-name" }, entry.url ? el("a", { href: entry.url, rel: "noopener" }, entry.label) : entry.label);
  const meta = el("span", { class: "build-meta" }, `build ${entry.build || "unknown"}, ${entry.date}`);
  const label = el("label", { class: "build-label" }, input, " ", name, " ", meta);
  // A frame accompanies a measured result: a grayed-out row (not measured here, not supported) has none.
  const shot = off ? null : buildShot(entry, state.shots, state.models[spec.slug].device, state.suite);
  if (off) {
    input.disabled = true;
    const reason = plainReason(off.reason, state.reasons);
    return el("div", { class: "build off", title: reason }, label,
      el("details", { class: "why" }, el("summary", { class: "tag" }, off.tag), el("p", {}, reason)));
  }
  input.checked = selectedBuilds(state, spec).has(key);
  input.addEventListener("change", () => {
    if (input.checked) selectedBuilds(state, spec).add(key); else selectedBuilds(state, spec).delete(key);
    // Overall's suite set follows the ticked builds, so the rows that are drawn can change with a tick.
    state.refresh(spec, state.models[spec.slug].overall, key);
  });
  return el("div", { class: "build" }, label, ...(shot ? [shot] : []));
}

// Built when the suite changes, not on every tick, so keyboard focus and the open disclosures stay where they are.
// Mirrors caption_html in site_page.py.
function drawCaption(node, table) {
  node.replaceChildren();
  if (!table) return;
  const cell = (tag, attributes, ...children) => el(tag, attributes, ...children);
  const head = el("tr", {}, ...["Build", "Measured", ...table.headings, "Notes"].map((text) => cell("th", { scope: "col" }, text)));
  const body = table.rows.map((row) => el("tr", {},
    cell("th", { scope: "row" }, row.url ? el("a", { href: row.url, rel: "noopener" }, row.label) : row.label, " ",
      el("span", { class: "build-meta" }, `build ${row.build}`)),
    cell("td", { "data-label": "Measured" }, row.measured), ...row.cells.map((text, i) => cell("td", { "data-label": table.headings[i] }, text)),
    cell("td", { "data-label": "Notes" }, row.notes)));
  node.append(el("table", { class: "bench-table" }, ...(table.note ? [el("caption", {}, table.note)] : []),
    el("thead", {}, head), el("tbody", {}, ...body)));
}

// The table under a platform's switchable charts: the columns of all its charts in one fixed order, so switching charts
// changes no column's place or width, "\u2013" where a build has no value, and the selected metric's columns marked.
function unionTable(group, spec, shared, table, state) {
  const kindSpec = (kind) => group.find((s) => metricKind(s) === kind);
  const value = (kind, i, read) => {
    const s = kindSpec(kind);
    const e = s && shared[s.slug][i];
    return e && !e.placeholder ? read(e) : null;
  };
  // One decimal everywhere, matching the chart's labels. A 1% low above the average is shown as the average (as the chart draws it).
  const num = (v) => (v === null || v === undefined ? "\u2013" : v.toFixed(1));
  const percent = (v) => (v === null || v === undefined ? "\u2013" : v.toFixed(1) + "%");
  let clamped = false;
  const clampedLow = (e) => {
    if (e.value.low === null) return null;
    if (e.value.low > e.value.avg) { clamped = true; return e.value.avg; }
    return e.value.low;
  };
  const defs = [];
  const add = (kind, head, read, format) => { if (kindSpec(kind)) defs.push({ kind, head, read, format }); };
  add("fps", "Average fps", (e) => e.value.avg, num);
  add("fps", "1% low fps", clampedLow, num);
  const fps = kindSpec("fps");
  const HEADINGS = { p95_ms: "p95 frame time (ms)", on_time_pct: DETAIL_HEADINGS.on_time_pct };
  for (const column of (fps && fps.query.details) || []) {
    if (!HEADINGS[column]) continue;  // the CPU and GPU columns come from the frame-time chart
    add("fps", HEADINGS[column], (e) => (e.value.details || {})[column], column === "on_time_pct" ? percent : num);
  }
  add("ms", "CPU median (ms)", (e) => e.value.avg, num);
  add("ms", "GPU median (ms)", (e) => e.value.low, num);
  add("ms", "GPU 90th percentile (ms)", (e) => (e.value.details || {}).gpu_p90_ms, num);
  const rows = shared[spec.slug];
  if (!rows.length) return null;
  const columns = defs.map((def) => ({ ...def, cells: rows.map((_, i) => def.format(value(def.kind, i, def.read))) }))
    .filter((column) => column.cells.some((cell) => cell !== "\u2013"));
  const current = metricKind(spec);
  return {
    footnote: clamped ? "1% low within measurement error of the average." : "", box: table ? table.box : "", note: table ? table.note : "", headings: columns.map((c) => c.head), marks: columns.map((c) => group.length > 1 && c.kind === current),
    rows: rows.map((e, i) => {
      // One note per build for every view, so the rows keep their height when the chart changes: the notes of each view that
      // draws the build, each part once; a build no view draws gets the reason from the current view.
      const parts = [];
      for (const other of group) {
        const otherTable = other === spec ? table : captionTable(state.models[other.slug], selectedBuilds(state, other), other.query.details, other.query.windows);
        const row = otherTable && otherTable.rows.find((r) => r.label === e.label);
        for (const part of row ? row.notes.split("; ") : []) if (part && !parts.includes(part)) parts.push(part);
      }
      const entry = state.models[spec.slug].entries.find((x) => entryKey(x) === entryKey(e));
      const missing = entry && /does not report (GPU|CPU)/.exec(entry.reason ? plainReason(entry.reason, state.reasons) : "");
      // A build with numbers in any view and nothing to say has an empty note, not "not measured".
      const hasNumbers = group.some((other) => state.models[other.slug].entries.some((x) => entryKey(x) === entryKey(e) && x.value !== null));
      const notes = parts.length ? parts.join("; ") : missing ? `${missing[1]} not reported` : hasNumbers ? "" : entry && entry.reason ? plainReason(entry.reason, state.reasons) : "not measured";
      return { label: e.label, url: e.url || "", build: e.build || "unknown", measured: e.date, cells: columns.map((c) => c.cells[i]), notes };
    }) };
}

function drawUnionCaption(node, table) {
  node.replaceChildren();
  if (!table) return;
  // Percentages of the table's width, so the columns stay put whichever chart is shown; the table does not shrink below 640px.
  const numeric = Math.floor(48 / table.headings.length);
  const widths = ["17%", "12%", ...table.headings.map(() => numeric + "%"), "auto"];
  const colgroup = el("colgroup", {}, ...widths.map((width) => el("col", { style: `width:${width}` })));
  const head = el("tr", {}, ...["Build", "Measured", ...table.headings, "Notes"].map((text, i) =>
    el("th", { scope: "col", class: table.marks[i - 2] ? "mark" : "" }, text)));
  const body = table.rows.map((row) => el("tr", {},
    el("th", { scope: "row" }, row.url ? el("a", { href: row.url, rel: "noopener" }, row.label) : row.label, " ",
      el("span", { class: "build-meta" }, `build ${row.build}`)),
    el("td", { "data-label": "Measured" }, row.measured),
    ...row.cells.map((text, i) => el("td", { "data-label": table.headings[i], class: table.marks[i] ? "mark" : "" }, text)),
    el("td", { "data-label": "Notes" }, row.notes)));
  node.append(el("table", { class: "bench-table fixed", style: "min-width:640px" }, ...(table.note ? [el("caption", {}, table.note)] : []),
    colgroup, el("thead", {}, head), el("tbody", {}, ...body)));
  if (table.footnote) node.append(el("p", { class: "bench-footnote" }, table.footnote));
}

function drawList(list, spec, built, state) {
  const selected = selectedBuilds(state, spec), status = listStatus(built, selected);
  list.hidden = !built.entries.length;
  list.replaceChildren(el("legend", {}, "Builds"));
  for (const group of buildGroups(built)) {
    const box = el("div", { class: "build-group" }, buildItem(group.primary, spec, state, status[entryKey(group.primary)]));
    if (group.others.length) {
      const count = group.others.length;
      const id = spec.slug + "/" + group.port;
      // Closed unless the reader opened it; the summary says how many of the folded versions are drawn.
      const shown = group.others.filter((e) => !status[entryKey(e)] && selected.has(entryKey(e))).length;
      const more = el("details", { class: "older", "data-port": group.port },
        el("summary", {}, `${count} other version${count === 1 ? "" : "s"}` + (shown ? ` \u00b7 ${shown} shown` : "")), ...group.others.map((e) => buildItem(e, spec, state, status[entryKey(e)])));
      more.open = state.open.has(id);
      more.addEventListener("toggle", () => { if (more.open) state.open.add(id); else state.open.delete(id); });
      box.append(more);
    }
    list.append(box);
  }
}

async function start() {
  const root = document.getElementById("bench-root");
  if (!root) return;
  const shotsPromise = fetch(root.dataset.shots).then((response) => {
    if (!response.ok) throw new Error("Screenshots unavailable");
    return response.json();
  }).catch(() => null);
  const shots = await shotsPromise;
  if (shots) screenshotCarousel(root, shots);
  if (typeof mermaid === "undefined") return;
  const specs = JSON.parse(document.getElementById("chart-specs").textContent);
  const reasons = JSON.parse(document.getElementById("chart-reasons").textContent);
  const deviceText = JSON.parse(document.getElementById("chart-devices")?.textContent || "{}");
  const text = await (await fetch(root.dataset.csv)).text();
  const rows = parseCsv(text);
  const params = readHash();
  const state = { suite: SUITES.concat("overall").includes(params.get("suite")) ? params.get("suite") : DEFAULT_SUITE,
    models: {}, selected: {}, refresh: null, shots, reasons, open: new Set(), devices: {}, defaultDevices: {} };
  const dark = window.matchMedia("(prefers-color-scheme: dark)");
  const theme = () => mermaid.initialize(mermaidConfig(true));
  theme();
  const sections = Object.fromEntries(specs.map((spec) => [spec.slug, document.querySelector(`[data-platform="${spec.slug}"]`)]));
  state.views = {};
  const shown = (spec) => !sections[spec.slug].hidden;
  const groups = groupByPlatform(specs);
  // Each platform shows one device at a time: its charts' default (`box`), or the one the URL names.
  for (const group of groups) {
    const platform = group[0].query.platform;
    const found = devices(visibleRows(rows.filter((row) => row.platform === platform), deviceText));
    const fallback = pickDevice(visibleRows(rows.filter((row) => row.platform === platform), deviceText), group[0].box, deviceText);
    state.defaultDevices[platform] = fallback ? fallback.label : "";
    const asked = params.get("device." + platform);
    state.devices[platform] = found.some((d) => d.label === asked) ? asked : state.defaultDevices[platform];
  }

  function recompute(group) {
    const platform = group[0].query.platform;
    for (const spec of group) state.models[spec.slug] = model(rows, spec.query, state.suite, state.devices[platform], deviceText, reasons);
    state.selected[platform] = requestedBuilds(group, state.models, state.touched ? new URLSearchParams() : params);
  }
  async function refresh(spec, rebuildList = true, focusKey = null) {
    const built = state.models[spec.slug], section = sections[spec.slug], selected = selectedBuilds(state, spec);
    const group = groups.find((g) => g.includes(spec));
    const several = group.length > 1;
    const shared = several ? sharedRows(group, state) : { [spec.slug]: drawn(built, selected) };
    const rows = several ? shared[spec.slug] : null;
    await drawChart(section.querySelector(".bench-chart"), spec, built, state.suite, selected, rows && rows.length ? rows : null);
    if (rebuildList) {
      drawList(section.querySelector(".bench-rows"), spec, built, state);
      if (focusKey) [...section.querySelectorAll(".bench-rows input")].find((i) => i.value === focusKey)?.focus();
    }
    drawLegend(section.querySelector(".bench-legend"), spec,
      !built.entries.length ? 0 : drawn(built, selected).some((e) => e.value.low !== null) ? 2 : 1);
    const table = captionTable(built, selected, spec.query.details, spec.query.windows);
    drawUnionCaption(section.querySelector(".bench-caption"), unionTable(group, spec, shared, table, state));
    writeHash(state, groups);
  }
  state.refresh = refresh;
  dark.addEventListener("change", async () => { theme(); for (const spec of specs) if (shown(spec)) await refresh(spec); });
  const switcher = document.querySelectorAll('input[name="suite"]');
  for (const input of switcher) {
    input.checked = input.value === state.suite;
    input.addEventListener("change", async () => {
      state.suite = input.value;
      state.touched = true;
      for (const group of groups) recompute(group);
      for (const spec of specs) if (shown(spec)) await refresh(spec);
    });
  }
  for (const group of groups) recompute(group);
  // A platform with more than one chart (frame rate, GPU time, CPU time) is one section with a selector.
  // Every platform's table spans the section's full width, under the chart and the builds list.
  for (const group of groups) if (group.length === 1) sections[group[0].slug].append(sections[group[0].slug].querySelector(".bench-caption"));
  for (const group of groups) if (group.length > 1) buildSelector(group, sections, state, params, async (spec) => { await refresh(spec); writeHash(state, groups); });
  for (const group of groups) {
    const platform = group[0].query.platform;
    const lead = group.find((spec) => !spec.sub) || group[0];
    const intro = (group.length > 1 ? document.querySelector(`.bench-group[data-group="${platform}"]`) : sections[lead.slug]).querySelector(":scope > p");
    const setIntro = () => { if (intro) intro.textContent = sectionParagraph(lead, state.models[lead.slug], deviceText); };
    setIntro();
    const options = devices(visibleRows(rows.filter((row) => row.platform === platform), deviceText), state.defaultDevices[platform], deviceText);
    const picker = buildDevicePicker(platform, options, state.devices[platform], async (label) => {
      state.devices[platform] = label;
      state.touched = true;
      recompute(group);
      setIntro();
      for (const spec of group) if (shown(spec)) await refresh(spec);
    });
    if (picker && intro) intro.after(picker);
  }
  for (const spec of specs) if (shown(spec)) await refresh(spec);
}

// A platform's device switch: the suite switch's pills, one per device with results on the platform. A platform with a
// single device has nothing to switch.
function buildDevicePicker(platform, options, current, onChange) {
  if (options.length < 2) return null;
  const name = "device-" + platform.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  const pills = el("div", { class: "suite-pills" }, el("span", { class: "suite-label", "aria-hidden": "true" }, "Device"));
  for (const option of options) {
    const input = el("input", { type: "radio", name, value: option.label });
    input.checked = option.label === current;
    input.addEventListener("change", () => { if (input.checked) onChange(option.label); });
    pills.append(el("label", {}, input, " " + option.name));
  }
  return el("fieldset", { class: "bench-device", "data-platform-devices": platform }, el("legend", {}, platform + " device"), pills);
}

function groupByPlatform(specs) {
  const byPlatform = new Map();
  for (const spec of specs) byPlatform.set(spec.query.platform, [...(byPlatform.get(spec.query.platform) || []), spec]);
  return [...byPlatform.values()].map((group) => group.sort((a, b) => KIND_ORDER.indexOf(metricKind(a)) - KIND_ORDER.indexOf(metricKind(b))));
}

// Merges a platform's sections into one: the lead heading, a segmented FPS / GPU / CPU control, and the chosen chart's
// text, chart, table and build list. The choice is kept in the URL hash (`view.<platform>`) and in localStorage.
function buildSelector(group, sections, state, params, draw) {
  const key = group[0].query.platform;
  const lead = sections[(group.find((spec) => !spec.sub) || group[0]).slug];
  const title = lead.querySelector("h2");
  const kinds = group.map(metricKind);
  let stored = null;
  try { stored = localStorage.getItem("bench-view." + key); } catch (error) { /* storage can be blocked */ }
  const wanted = params.get("view." + key) || stored;
  let current = kinds.includes(wanted) ? wanted : (kinds.includes("ms") ? "ms" : "fps");
  if (!kinds.includes(current)) current = kinds[0];
  const wrap = el("div", { class: "bench-group", "data-group": key });
  lead.before(wrap);
  if (title) wrap.append(title);
  // One intro for every view, so the text above the device frame has the same height whichever chart is chosen and the
  // frame never moves. The lead's intro covers all views; the other sections' intros are dropped.
  const intro = lead.querySelector(":scope > p");
  if (intro) wrap.append(intro);
  const buttons = [];
  // Each chart's device frame carries its own copy of the control, so the frame never changes when the chart does.
  const makeTabs = () => {
    const tabs = el("div", { class: "bench-tabs", role: "tablist", "aria-label": `${key} chart` });
    for (const kind of kinds) {
      const button = el("button", { type: "button", role: "tab", "data-kind": kind }, KIND_LABELS[kind]);
      button.addEventListener("click", () => choose(kind, false));
      button.addEventListener("keydown", (event) => {
        const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
        if (!step) return;
        event.preventDefault();
        choose(kinds[(kinds.indexOf(kind) + step + kinds.length) % kinds.length], true);
      });
      tabs.append(button);
      buttons.push(button);
    }
    return tabs;
  };
  group.forEach((spec) => {
    const section = sections[spec.slug];
    for (const heading of section.querySelectorAll(":scope > h2, :scope > h3")) heading.remove();
    if (section !== lead) section.querySelector(":scope > p")?.remove();
    section.removeAttribute("aria-labelledby");
    section.setAttribute("aria-label", `${key} ${KIND_LABELS[metricKind(spec)]}`);
    section.classList.remove("bench-sub");
    const frame = section.querySelector("figure.device");
    frame.classList.add("has-tabs");
    // The table spans the section's full width, under the chart and the builds list.
    section.append(section.querySelector(".bench-caption"));
    frame.append(makeTabs());
    wrap.append(section);
  });
  async function choose(kind, focus) {
    current = kind;
    state.views[key] = kind;
    try { localStorage.setItem("bench-view." + key, kind); } catch (error) { /* storage can be blocked */ }
    for (const spec of group) sections[spec.slug].hidden = metricKind(spec) !== kind;
    mark(kind);
    await draw(group[kinds.indexOf(kind)]);
    if (focus) sections[group[kinds.indexOf(kind)].slug].querySelector(`.bench-tabs [data-kind="${kind}"]`).focus();
  }
  function mark(kind) {
    buttons.forEach((button) => {
      const on = button.dataset.kind === kind;
      button.setAttribute("aria-selected", on ? "true" : "false");
      button.tabIndex = on ? 0 : -1;
    });
  }
  state.views[key] = current;
  mark(current);
  for (const spec of group) sections[spec.slug].hidden = metricKind(spec) !== current;
}

if (typeof document !== "undefined") start().catch((error) => console.error(error));
