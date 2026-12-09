// Draws a star history chart (SVG) or returns the raw series (JSON) for one
// repository, from the static series files that the daily build publishes.
//
//   /chart/OWNER/REPO.svg            ?days=90|all  ?theme=light|dark
//   /badge/OWNER/REPO.svg            ?theme=light|dark
//   /api/v1/repos/OWNER/REPO.json

const ORIGIN = (process.env.TRENDING_DATA_ORIGIN || "https://mitchellfarley.github.io/trending").replace(/\/$/, "");
const SHARDS = 1024; // must match SERIES_SHARDS in trending/store.py
const TTL_MS = 10 * 60 * 1000;
const MAX_DAYS = 36500;
const cache = new Map();

export const config = { path: ["/chart/:owner/:repo", "/badge/:owner/:repo", "/api/v1/repos/:owner/:repo"] };

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

export function crc32(text) {
  let crc = 0xffffffff;
  for (const byte of new TextEncoder().encode(text)) crc = CRC_TABLE[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

export function shardOf(name) {
  return crc32(name.toLowerCase()) % SHARDS;
}

async function loadShard(shard) {
  const hit = cache.get(shard);
  if (hit && Date.now() - hit.at < TTL_MS) return hit.doc;
  const res = await fetch(`${ORIGIN}/api/v1/series/${String(shard).padStart(4, "0")}.json`);
  if (!res.ok) throw new Error(`series file returned ${res.status}`);
  const doc = await res.json();
  cache.set(shard, { at: Date.now(), doc });
  return doc;
}

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const fmt = (n) => Math.round(n).toLocaleString("en-US");
const short = (n) => (n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "k" : n >= 1e3 ? (n / 1e3).toFixed(1) + "k" : String(Math.round(n)));

function addDays(day, n) {
  const d = new Date(day + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** Expand a stored series into [{day, total}] for the last `days` days. */
export function expand(entry, days) {
  const totals = [entry.first];
  for (const gain of entry.gains) totals.push(totals[totals.length - 1] + gain);
  const from = Math.max(0, totals.length - days);
  return totals.slice(from).map((total, i) => ({ day: addDays(entry.start, from + i), total }));
}

const PALETTE = {
  light: { bg: "#ffffff", fg: "#16181d", muted: "#666c78", line: "#e6e8ec", accent: "#e8470f", up: "#1a7f37" },
  dark: { bg: "#0e1014", fg: "#e8eaee", muted: "#9299a6", line: "#23272f", accent: "#ff6a36", up: "#4cc26b" },
};

function style(theme) {
  const vars = (p) => `--bg:${p.bg};--fg:${p.fg};--muted:${p.muted};--line:${p.line};--accent:${p.accent};--up:${p.up};`;
  const base = theme === "dark" ? PALETTE.dark : PALETTE.light;
  const auto = theme === "auto" ? `@media (prefers-color-scheme: dark){svg{${vars(PALETTE.dark)}}}` : "";
  return `svg{${vars(base)}font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}${auto}` +
    `.bg{fill:var(--bg);stroke:var(--line)}.fg{fill:var(--fg)}.muted{fill:var(--muted)}.up{fill:var(--up)}` +
    `.grid{stroke:var(--line)}.curve{fill:none;stroke:var(--accent);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}` +
    `.area{fill:var(--accent);opacity:.12}`;
}

function frame(theme, body, label) {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="260" viewBox="0 0 640 260" role="img" aria-label="${esc(label)}">` +
    `<title>${esc(label)}</title><style>${style(theme)}</style>` +
    `<rect class="bg" x="0.5" y="0.5" width="639" height="259" rx="10"/>${body}</svg>`;
}

export function renderChart(entry, days, theme) {
  const points = expand(entry, days);
  const last = points[points.length - 1];
  const gained = last.total - points[0].total;
  const label = `${entry.repo}: ${fmt(last.total)} stars`;
  const head =
    `<text class="fg" x="24" y="38" font-size="17" font-weight="600">${esc(entry.repo)}</text>` +
    `<text class="fg" x="616" y="38" font-size="17" font-weight="600" text-anchor="end">★ ${fmt(last.total)}</text>` +
    `<text class="muted" x="616" y="250" font-size="11" text-anchor="end">trending.co</text>`;
  if (points.length < 2) {
    return frame(theme, head + `<text class="muted" x="24" y="140" font-size="14">Tracking started ${esc(last.day)}. The chart appears after the next daily snapshot.</text>`, label);
  }
  const x0 = 24, x1 = 616, y0 = 88, y1 = 212;
  const lo = Math.min(...points.map((p) => p.total));
  const hi = Math.max(...points.map((p) => p.total));
  const span = hi - lo || 1;
  const px = (i) => x0 + ((x1 - x0) * i) / (points.length - 1);
  const py = (t) => y1 - ((y1 - y0) * (t - lo)) / span;
  const path = points.map((p, i) => `${i ? "L" : "M"}${px(i).toFixed(1)},${py(p.total).toFixed(1)}`).join("");
  const sign = gained >= 0 ? "+" : "−";
  const body = head +
    `<text class="up" x="24" y="58" font-size="13">${sign}${fmt(Math.abs(gained))} in ${points.length - 1} days</text>` +
    `<line class="grid" x1="${x0}" x2="${x1}" y1="${y0}" y2="${y0}"/><line class="grid" x1="${x0}" x2="${x1}" y1="${y1}" y2="${y1}"/>` +
    `<path class="area" d="${path}L${x1},${y1}L${x0},${y1}Z"/><path class="curve" d="${path}"/>` +
    `<text class="muted" x="${x0}" y="${y0 - 4}" font-size="11">${short(hi)}</text>` +
    `<text class="muted" x="${x0}" y="${y1 + 15}" font-size="11">${short(lo)}</text>` +
    `<text class="muted" x="${x0}" y="250" font-size="11">${esc(points[0].day)} to ${esc(last.day)}</text>`;
  return frame(theme, body, label);
}

function renderMessage(repo, theme) {
  const body =
    `<text class="fg" x="24" y="38" font-size="17" font-weight="600">${esc(repo)}</text>` +
    `<text class="muted" x="24" y="130" font-size="14">This repository has no star history here yet.</text>` +
    `<text class="muted" x="24" y="154" font-size="14">Add it to tracked.txt at github.com/mitchellfarley/trending</text>` +
    `<text class="muted" x="616" y="250" font-size="11" text-anchor="end">trending.co</text>`;
  return frame(theme, body, `${repo}: not tracked yet`);
}

export function renderBadge(entry, theme) {
  let text = "Not tracked yet";
  if (entry) {
    if (entry.gains.length < 7) {
      text = "Not enough history";
    } else {
      const gain = entry.gains.slice(-7).reduce((sum, n) => sum + n, 0);
      text = `★ ${gain < 0 ? "-" : "+"}${fmt(Math.abs(gain))} this week`;
    }
  }
  const width = Math.max(100, text.length * 7 + 12);
  const label = entry ? `${entry.repo}: ${text}` : text;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="20" viewBox="0 0 ${width} 20" role="img" aria-label="${esc(label)}">` +
    `<title>${esc(label)}</title><style>${style(theme)}</style>` +
    `<rect class="bg" x="0.5" y="0.5" width="${width - 1}" height="19" rx="4"/>` +
    `<text class="fg" x="${width / 2}" y="14" font-size="11" text-anchor="middle">${esc(text)}</text></svg>`;
}

export default async function handler(request, context) {
  const url = new URL(request.url);
  const wantsJson = url.pathname.startsWith("/api/");
  const owner = context.params.owner || "";
  const repo = (context.params.repo || "").replace(/\.(svg|json)$/i, "");
  const name = `${owner}/${repo}`;
  const theme = ["light", "dark"].includes(url.searchParams.get("theme")) ? url.searchParams.get("theme") : "auto";
  // ?days=all shows everything recorded, back to the repository's first star when that is known.
  const wanted = url.searchParams.get("days") || "365";
  const days = wanted === "all" ? MAX_DAYS : Math.min(MAX_DAYS, Math.max(7, parseInt(wanted, 10) || 365));
  const headers = {
    "Cache-Control": "public, max-age=1800, s-maxage=3600",
    "Access-Control-Allow-Origin": "*",
  };
  if (!/^[A-Za-z0-9-]{1,39}\/[A-Za-z0-9._-]{1,100}$/.test(name)) {
    return new Response("Bad repository name", { status: 400, headers });
  }
  let entry;
  try {
    entry = (await loadShard(shardOf(name))).repos[name.toLowerCase()];
  } catch (err) {
    return new Response("Data is temporarily unavailable", { status: 502, headers: { ...headers, "Cache-Control": "no-store" } });
  }
  if (wantsJson) {
    if (!entry) return Response.json({ error: "not tracked", repo: name }, { status: 404, headers });
    return Response.json({ repo: entry.repo, license: "CC0-1.0", history: expand(entry, days) }, { headers });
  }
  const svg = url.pathname.startsWith("/badge/") ? renderBadge(entry, theme)
    : entry ? renderChart(entry, days + 1, theme) : renderMessage(name, theme);
  // A missing repository still gets a 200 so the README shows the hint, not a broken image.
  return new Response(svg, { headers: { ...headers, "Content-Type": "image/svg+xml; charset=utf-8" } });
}
