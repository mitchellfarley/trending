import assert from "node:assert/strict";
import test from "node:test";

import handler, * as chart from "../proxy/functions/chart.mjs";

const { config, crc32, expand, renderBadge, renderChart, shardOf } = chart;

test("shard matches the Python build (zlib.crc32 % 1024)", () => {
  assert.equal(crc32("torvalds/linux"), 2055713681);
  assert.equal(shardOf("Torvalds/Linux"), 913);
});

test("expand rebuilds totals and dates", () => {
  const entry = { repo: "a/b", start: "2026-12-01", first: 10, gains: [1, 2, 3] };
  assert.deepEqual(expand(entry, 100), [
    { day: "2026-12-01", total: 10 },
    { day: "2026-12-02", total: 11 },
    { day: "2026-12-03", total: 13 },
    { day: "2026-12-04", total: 16 },
  ]);
  assert.deepEqual(expand(entry, 2).map((p) => p.day), ["2026-12-03", "2026-12-04"]);
});

test("chart is well-formed and escapes names", () => {
  const svg = renderChart({ repo: "a/<b>", start: "2026-12-01", first: 10, gains: [5, 5] }, 30, "auto");
  assert.ok(svg.startsWith("<svg") && svg.endsWith("</svg>"));
  assert.ok(svg.includes("a/&lt;b&gt;") && !svg.includes("<b>"));
  assert.ok(svg.includes("+10 in 2 days"));
});

test("a single data point renders a message, not a broken chart", () => {
  const svg = renderChart({ repo: "a/b", start: "2026-12-01", first: 10, gains: [] }, 30, "dark");
  assert.ok(svg.includes("Tracking started 2026-12-01"));
});

test("weekly badge route uses the last seven gains and honors theme", async (t) => {
  assert.ok(config.path.includes("/badge/:owner/:repo"));
  const series = { repo: "acme/rocket", start: "2026-12-01", first: 100, gains: [50, 3, 1, 2, 4, 6, 8, 10] };
  t.mock.method(globalThis, "fetch", async () => Response.json({ repos: { "acme/rocket": series } }));
  const badge = (repo, theme = "") => handler(new Request(`https://example.org/badge/acme/${repo}.svg${theme}`),
    { params: { owner: "acme", repo: `${repo}.svg` } });
  const response = await badge("rocket", "?theme=dark");
  assert.equal(response.status, 200);
  assert.match(response.headers.get("content-type"), /^image\/svg\+xml/);
  const svg = await response.text();
  assert.match(svg, /height="20"/);
  assert.match(svg, /\+34 this week/);
  assert.match(svg, /#0e1014/);
  assert.match(await (await badge("rocket", "?theme=light")).text(), /#ffffff/);
  assert.match(await (await badge("rocket")).text(), /prefers-color-scheme: dark/);
  assert.match(await (await badge("unknown")).text(), /Not tracked yet/);
});

test("weekly badge shows no seven-day figure without seven gains", () => {
  const svg = renderBadge({ repo: "a/<b>", gains: [3, 4] }, "auto");
  assert.match(svg, /Not enough history/);
  assert.match(svg, /a\/&lt;b&gt;/);
});

test("?days=all shows the whole recorded history", async (t) => {
  const gains = Array.from({ length: 5000 }, () => 1);
  const series = { repo: "acme/old", start: "2013-01-06", first: 0, gains };
  t.mock.method(globalThis, "fetch", async () => Response.json({ repos: { "acme/old": series } }));
  const get = (query) => handler(new Request(`https://example.org/chart/acme/old.svg${query}`),
    { params: { owner: "acme", repo: "old.svg" } });
  assert.match(await (await get("?days=all")).text(), /in 5000 days/);
  assert.match(await (await get("")).text(), /in 365 days/);
});
