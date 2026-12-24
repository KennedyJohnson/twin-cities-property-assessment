/* Minneapolis assessment check: address search + per-home context + citywide stats. */
(function () {
  const $ = (id) => document.getElementById(id);
  const money = (v) => "$" + Math.round(v).toLocaleString("en-US");
  const pct = (v, d = 0) => (v * 100).toFixed(d) + "%";
  const NS = "http://www.w3.org/2000/svg";
  let index = null, keys = [], keyNorms = [], byNorm = new Map(), summary = null, renderStats = null;
  // A whole ZIP is several megabytes of homes, and a lookup needs one of them: build_site.py splits
  // each ZIP into SHARDS files by an address checksum, and this is the same checksum.
  const SHARDS = 16;
  const shardOf = (addr) => { let s = 0; for (let i = 0; i < addr.length; i++) s += addr.charCodeAt(i); return s % SHARDS; };
  const zipCache = {};

  const ABBR = { STREET: "ST", AVENUE: "AVE", ROAD: "RD", PLACE: "PL", TERRACE: "TER", BOULEVARD: "BLVD", DRIVE: "DR", LANE: "LN",
    PARKWAY: "PKWY", NORTHEAST: "NE", NORTHWEST: "NW", SOUTHEAST: "SE", SOUTHWEST: "SW", NORTH: "N", SOUTH: "S", EAST: "E", WEST: "W" };
  const norm = (s) => s.toUpperCase().replace(/[.,#]/g, " ").replace(/\b[A-Z]+\b/g, (w) => ABBR[w] || w)
    .replace(/\s+/g, " ").trim();
  // The Twin Cities Living Quality Map links here with #<address>, and this page links back with ?q=.
  const MAP_URL = "https://twin-cities-living-quality-map.ken-j.workers.dev/";

  function el(tag, attrs, parent, textContent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (textContent != null) n.textContent = textContent;
    if (parent) parent.appendChild(n);
    return n;
  }
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const title = (s) => s.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase()).replace(/\b(Ne|Se|Nw|Sw)\b/g, (m) => m.toUpperCase());

  // ---- search ----
  const getJSON = (url) => fetch(url).then((r) => { if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`); return r.json(); });
  // Address index: loading -> ready | failed. indexReady resolves true once `index` is set, false if it failed.
  const indexReady = getJSON("data/addresses.json").then((d) => {
    index = d; keys = Object.keys(d);
    keyNorms = keys.map((k) => [k, norm(k)]);
    byNorm = new Map(keyNorms.map(([k, nk]) => [nk, k]));
    return true;
  }).catch((err) => {
    console.error(err);
    $("q").placeholder = "Address search couldn't load. Try refreshing the page.";
    return false;
  });
  let active = -1, matches = [];
  $("q").addEventListener("input", () => {
    const q = norm($("q").value);
    const box = $("suggest");
    if (q.length < 3) { box.hidden = true; return; }
    if (!index) { // still loading (or failed): say so instead of showing nothing; refreshed once loaded, below
      box.innerHTML = `<div class="muted small" style="padding:10px 16px">Loading addresses…</div>`;
      box.hidden = false;
      return;
    }
    matches = [];
    for (const [k, nk] of keyNorms) { if (nk.startsWith(q)) { matches.push(k); if (matches.length >= 8) break; } }
    if (matches.length < 8) for (const [k, nk] of keyNorms) { if (!nk.startsWith(q) && nk.includes(q)) { matches.push(k); if (matches.length >= 8) break; } }
    active = -1;
    box.innerHTML = matches.map((m, i) => `<button type="button" data-i="${i}">${esc(title(m))} <span class="muted small">${index[m]}</span></button>`).join("")
      || `<div class="muted small" style="padding:10px 16px">No matching house, duplex or condo in Minneapolis or Saint Paul.</div>`;
    box.hidden = false;
  });
  // Typed before the index arrived: show real suggestions now (or hide "Loading addresses…" if it failed).
  indexReady.then((ok) => {
    if (ok && !$("suggest").hidden) $("q").dispatchEvent(new Event("input"));
    else if (!ok) $("suggest").hidden = true;
  });
  $("q").addEventListener("keydown", (e) => {
    // The box keeps its old buttons after a pick; only arrow/Enter while it's on screen.
    if ($("suggest").hidden) return;
    const btns = [...$("suggest").querySelectorAll("button")];
    if (!btns.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + btns.length) % btns.length;
      btns.forEach((b, i) => b.classList.toggle("active", i === active));
    } else if (e.key === "Enter") {
      e.preventDefault();
      choose(matches[Math.max(active, 0)]);
    }
  });
  $("suggest").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b) choose(matches[+b.dataset.i]);
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".search")) $("suggest").hidden = true; });

  // Only the latest pick may render (a slow slice file for an earlier pick must not replace it).
  let pickSeq = 0;
  async function choose(addr) {
    const pick = ++pickSeq;
    $("suggest").hidden = true;
    $("q").value = title(addr);
    const zc = index[addr];
    const slice = `${zc}/${shardOf(addr)}`;
    try {
      if (!zipCache[slice]) zipCache[slice] = await getJSON(`data/zip/${slice}.json`);
    } catch (err) {
      console.error(err);
      if (pick !== pickSeq) return;
      $("result").innerHTML = `<div class="card"><p>Couldn't load this home's details. Check your connection and try again.</p></div>`;
      return;
    }
    if (pick !== pickSeq) return;
    const h = zipCache[slice][addr];
    if (!h) {
      $("result").innerHTML = `<div class="card"><p>This home isn't in the published data any more; the site may have been updated. Reload and search again.</p></div>`;
      return;
    }
    render(h, zc);
    const seg = h.seg || "minneapolis_house";
    if (summary?.segments?.[seg]) {
      if ($("seg-select").value !== seg) $("seg-select").value = seg;
      renderStats(seg);
    }
    history.replaceState(null, "", "#" + encodeURIComponent(addr));
  }

  // ---- per-home result ----
  const round = (v) => money(Math.round(v / 5000) * 5000);
  const SEG_FALLBACK = { minneapolis_house: "Minneapolis house", minneapolis_duplex: "Minneapolis duplex",
    minneapolis_condo: "Minneapolis condo", saint_paul_house: "Saint Paul house", saint_paul_duplex: "Saint Paul duplex",
    saint_paul_condo: "Saint Paul condo" };
  const segMeta = (key) => (summary?.segments?.[key]) || {
    label: (SEG_FALLBACK[key] || "Minneapolis house") + "s",
    singular: SEG_FALLBACK[key] || "Minneapolis house", city: key?.startsWith("saint_paul") ? "Saint Paul" : "Minneapolis",
  };

  const MINNEAPOLIS_HELP = `
    <h3 style="margin-top:24px">Think your value is too high?</h3>
    <ul class="list">
      <li><b>Call the City Assessor's office first.</b> Your notice lists your appraiser. Many questions get settled with a phone call.
        <a href="https://www.minneapolismn.gov/resident-services/property-housing/property-values-taxes/market-value/appeal/" target="_blank" rel="noopener">City of Minneapolis: questions about your value</a></li>
      <li>Bring what matters most: recent sales of truly similar homes, and anything about your home's condition (repairs it needs, photos).</li>
      <li>If that doesn't resolve it, there's a formal appeal each spring:
        <a href="https://www.minneapolismn.gov/resident-services/property-housing/property-values-taxes/market-value/appeal/process/" target="_blank" rel="noopener">how to appeal</a>.</li>
    </ul>`;
  const SAINT_PAUL_HELP = `
    <h3 style="margin-top:24px">Think your value is too high?</h3>
    <ul class="list">
      <li><b>Call the Ramsey County Assessor's office first.</b> Your notice lists your appraiser. Many questions get settled with a phone call.
        <a href="https://www.ramseycountymn.gov/residents/property-home/taxes-values/property-value" target="_blank" rel="noopener">Ramsey County: property assessment</a></li>
      <li>Bring what matters most: recent sales of truly similar homes, and anything about your home's condition (repairs it needs, photos).</li>
      <li>If that doesn't resolve it, there's a formal appeal each spring:
        <a href="https://www.ramseycountymn.gov/residents/property-home/taxes-values/property-value/appealing-your-value" target="_blank" rel="noopener">Ramsey County: appeals</a>.</li>
    </ul>`;
  const helpFor = (key) => (key || "").startsWith("saint_paul") ? SAINT_PAUL_HELP : MINNEAPOLIS_HELP;

  function accNote(segKey) {
    const bt = summary?.segments?.[segKey]?.backtest || summary?.backtest;
    const years = bt ? Object.keys(bt) : [];
    const latest = years.length ? bt[years[years.length - 1]] : null;
    const p = latest?.model_median_abs_pct_error;
    return p != null
      ? `The model is typically within about ${Math.round(p * 100)}% of the actual sale price, but it can't see inside the home, so condition and updates can move the price well outside that range.`
      : "The model can't see inside the home, so condition and updates can move the price well outside that range.";
  }

  function render(h, zc) {
    const box = $("result");
    const year = summary ? summary.assessment_year : "";
    const nowMonth = summary ? new Date(summary.estimate_month + "-15").toLocaleString("en-US", { month: "long", year: "numeric" }) : "";
    const facts = [h.sqft && `${h.sqft.toLocaleString()} sq ft`, h.bd != null && `${h.bd} bed`, h.ba != null && `${h.ba} bath`,
      h.yb && `built ${h.yb}`].filter(Boolean).join(" · ");
    const segKey = h.seg || "minneapolis_house";
    const meta = segMeta(segKey);
    const cityName = meta.city || (segKey.startsWith("saint_paul") ? "Saint Paul" : "Minneapolis");
    const eyebrow = [h.nb ? title(h.nb) : "", meta.singular || ""].filter(Boolean).join(" · ");
    const head = `<div class="eyebrow">${esc(eyebrow)}</div><h2 style="margin:4px 0">${esc(title(h.a))}</h2>
      <p class="muted small">${facts}</p>
      <p class="small noprint"><a href="${MAP_URL}?q=${encodeURIComponent(title(h.a) + ", " + cityName + ", MN")}" target="_blank" rel="noopener" title="Safety, amenities and transit scores for this neighborhood">Neighborhood scores on the Living Quality Map ↗</a></p>`;
    if (!h.ok) {
      const why = h.nc > 0
        ? `We found ${h.nc} similar nearby sale${h.nc === 1 ? "" : "s"}, but this home has a flag in the assessing data or is missing details (like living area or year built), so we'd rather not call the value high or low.`
        : `We couldn't find enough similar homes that sold nearby to compare it with, so we'd rather not guess.`;
      box.innerHTML = `<div class="card">${head}
        <p class="big">The city values this home at <b>${money(h.v)}</b>.</p>
        <p>${why}</p>${helpFor(segKey)}</div>`;
      return;
    }
    const prices = h.c.map((c) => c[3]).sort((a, b) => a - b);
    const low = prices[Math.floor(prices.length * 0.25)], high = prices[Math.ceil(prices.length * 0.75) - 1];
    // Two independent checks: nearby sales of similar homes, and our model (which also accounts for
    // lot size and exact location). Only call a value high or low when both agree.
    const compsHigh = h.pct >= 0.8, compsLow = h.pct <= 0.2;
    const modelHigh = h.v > h.hi50, modelLow = h.v < h.lo50;
    const share = (p) => (p >= 0.995 ? "all" : pct(p));
    let lead, extra, tone = "var(--accent)";
    if (compsHigh && modelHigh) {
      tone = "var(--warm)";
      lead = `That's <b>on the high side</b>: higher than ${share(h.pct)} of similar homes nearby sold for, and above our own estimate.`;
      extra = `<p>This doesn't mean the value is wrong. The city may know things we can't, like updates or the condition inside. But if your home isn't in better shape than these, it may be worth a call to the assessor.</p>`;
    } else if (compsLow && modelLow) {
      lead = `That's <b>on the low side</b>: lower than ${share(1 - h.pct)} of similar homes nearby sold for, and below our own estimate.`;
      extra = `<p>A lower value may mean a lower tax bill, but levies and rates can still change, and you can ask the assessor to review the value.</p>`;
    } else if (compsHigh || compsLow) {
      lead = `The picture is <b>mixed</b>. Similar homes nearby sold for ${compsHigh ? "less" : "more"}, but our estimate, which also accounts for lot size and exact location, puts this home at about ${round(h.e)} as of January ${year}.`;
      extra = `<p>When the two checks disagree, something about this home (a bigger lot, a standout location, its condition) probably sets it apart from the nearby sales. The city's value looks reasonable given that.</p>`;
    } else {
      lead = `That's <b>about the same</b> as what similar homes nearby sold for.`;
      extra = `<p>Nothing stands out here.</p>`;
    }
    box.innerHTML = `<div class="card">${head}
      <p class="big">The city values this home at <b>${money(h.v)}</b> for ${year}.</p>
      <p class="big">Similar homes nearby sold for about <b>${round(h.cm)}</b>, usually between ${round(low)} and ${round(high)}.</p>
      <p class="big">Our computer model estimates it would sell for about <b>${round(h.n)}</b> in ${nowMonth}, most likely between ${round(h.nlo50)} and ${round(h.nhi50)}. <span class="small muted">Statistical estimate, not an appraisal.</span></p>
      <p class="small muted">${accNote(segKey)}</p>
      ${h.tier > 0 ? `<p class="small muted">There weren't many sales of very similar homes right around this one, so we looked up to a mile away${h.tier > 1 ? " and back three years" : ""}. Treat this comparison as rougher than usual.</p>` : ""}
      <p class="verdict" style="border-color:${tone}">${lead}</p>
      ${extra}
      <div id="strip" style="margin-top:12px"></div>
      <details style="margin-top:16px"><summary><b>See the similar homes</b></summary>
        <p class="small muted">Prices are updated to January ${year} using how much ${esc(cityName)} prices for this property type changed since each sale.</p>
        <div class="tablewrap"><table><tr><th>Address</th><th>Sold</th><th>Price then</th><th>Price in Jan ${year}*</th><th>Sq ft</th><th>Built</th><th>Beds / baths</th></tr>
          ${h.c.map((c) => `<tr><td>${esc(title(c[0]))}</td><td>${new Date(c[1] + "-15").toLocaleString("en-US", { month: "short", year: "numeric" })}</td><td>${money(c[2])}</td><td>${money(c[3])}</td><td>${c[4].toLocaleString()}</td><td>${c[5]}</td><td>${c[6] ?? "–"} / ${c[7] ?? "–"}</td></tr>`).join("")}
        </table></div>
        <p class="small muted">*Estimated price as of January ${year}.</p>
        <p class="small muted">Our computer model, which never sees the city's value, expects this home would sell for about <b>${round(h.n)}</b> in ${nowMonth}.
          About half of homes like this sell between ${round(h.nlo50)} and ${round(h.nhi50)}.
          Condition can move it much further: 9 in 10 homes like this sell between ${round(h.nlo)} and ${round(h.nhi)}.
          As of January ${year}, the date the city values homes, its estimate is about ${round(h.e)}.</p>
      </details>
      ${helpFor(segKey)}
      <p class="noprint" style="margin-top:16px"><button class="btn" type="button" id="download">Download as PDF</button></p>
    </div>`;
    strip(h, prices);
    $("download").onclick = () => downloadPdf(h);
  }

  // PDF of the result card. The library loads only when someone asks for a download.
  function downloadPdf(h) {
    const go = () => window.html2pdf().set({
      margin: 12, filename: `home-value-comparison-${h.a.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.pdf`,
      html2canvas: { scale: 2, backgroundColor: getComputedStyle(document.body).backgroundColor },
      jsPDF: { unit: "mm", format: "letter" },
    }).from($("result")).save();
    if (window.html2pdf) return go();
    const tag = document.createElement("script");
    tag.src = "https://cdnjs.cloudflare.com/ajax/libs/html2pdf.js/0.10.1/html2pdf.bundle.min.js";
    tag.onload = go;
    document.head.appendChild(tag);
  }

  // Simple number line: each similar home is a dot, the city's value is a labelled marker.
  function strip(h, prices) {
    const W = Math.max(280, Math.min(800, Math.round($("strip").clientWidth || 800)));
    const H = 96, L = 20, R = 20;
    const lo = Math.min(...prices, h.v) * 0.93, hi = Math.max(...prices, h.v) * 1.07;
    const x = (v) => L + ((v - lo) / (hi - lo)) * (W - L - R);
    const s = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "The city's value compared with what similar homes sold for" });
    el("line", { x1: L, x2: W - R, y1: 40, y2: 40, stroke: "var(--grid)", "stroke-width": 2 }, s);
    prices.forEach((v) => el("circle", { cx: x(v), cy: 40, r: 7, fill: "var(--accent)", stroke: "var(--card)", "stroke-width": 2 }, s));
    el("text", { x: L, y: 16 }, s, "Green dots: what similar homes sold for");
    el("line", { x1: x(h.v), x2: x(h.v), y1: 26, y2: 56, stroke: "var(--warm)", "stroke-width": 4, "stroke-linecap": "round" }, s);
    el("text", { x: Math.min(Math.max(x(h.v), 70), W - 70), y: 76, "text-anchor": "middle", class: "lbl" }, s, `city's value ${money(h.v)}`);
    el("text", { x: L, y: 94 }, s, "lower");
    el("text", { x: W - R, y: 94, "text-anchor": "end" }, s, "higher");
    $("strip").replaceChildren(s);
  }

  // ---- citywide + methods ----
  // Optional: when the data was last published, shown if summary.json can't be loaded.
  let stamp = null;
  fetch("data/last_updated.json").then((r) => (r.ok ? r.json() : null)).then((s) => { stamp = s; }).catch(() => {});
  fetch("data/summary.json").then((r) => {
    if (!r.ok) throw new Error(`data/summary.json: HTTP ${r.status}`);
    return r.json();
  }).then((s) => {
    summary = s;
    // Data refreshes monthly; warn if the refresh job has stopped.
    if ((Date.now() - new Date(s.built)) / 86400000 > 60) {
      const b = document.createElement("div");
      b.style.cssText = "background:#fff4e5;color:#663c00;border-bottom:1px solid #f0c36d;padding:6px 12px;font-size:13px;text-align:center";
      b.textContent = `Heads up: sales data was last updated ${s.built} and may be out of date.`;
      document.body.prepend(b);
    }
    // Populate the group selector once summary.json is loaded.
    const segs = s.segments || {};
    const segKeys = Object.keys(segs);
    renderStats = function (key) {
      const seg = segs[key] || s;
      const meta = segMeta(key);
      const f = seg.fairness, d = f?.by_price_decile || [];
      if (!f || !d.length) {
        $("fair-sub").textContent = "Not enough recent sales in this group yet.";
        $("fair-chart-sub").textContent = ""; $("fair-note").innerHTML = "";
        $("decile").replaceChildren(); $("bt").innerHTML = ""; $("bt-note").textContent = "";
        $("bt-quint").innerHTML = ""; $("live-wrap").innerHTML = "";
        return;
      }
      const typical = Math.round(f.overall.median_ratio * 100);
      $("fair-sub").innerHTML = `For a typical ${esc(meta.singular)}, the city's value was about <b>${typical}% of what it sold for</b>. But that isn't true for every home:`;
      $("fair-chart-sub").textContent = `Homes that sold in ${(seg.fairness_window || s.fairness_window || "").replace("sales ", "")}, grouped from cheapest to most expensive. Each dot shows the city's value as a share of the sale price. We left out ${f.trimmed} unusual sales (for example, homes sold as-is for far below their value).`;
      const W = Math.max(280, Math.min(800, Math.round($("decile").clientWidth || 800)));
      const narrow = W < 520;
      const H = narrow ? 236 : 260, L = narrow ? 34 : 48, R = narrow ? 8 : 12, T = 16, B = 48;
      const s2 = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "City value as a share of sale price, by price tier" });
      const lo = Math.min(0.8, Math.floor(Math.min(...d.map((g) => g.median_ratio)) * 20) / 20);
      const hi = Math.max(1.05, Math.ceil(Math.max(...d.map((g) => g.median_ratio)) * 20) / 20);
      const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
      for (let t = lo; t <= hi + 1e-9; t += 0.05) {
        const v = +t.toFixed(2);
        el("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: v === 1 ? "var(--muted)" : "var(--grid)", "stroke-dasharray": v === 1 ? "5 5" : "" }, s2);
        el("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, s2, Math.round(v * 100) + "%");
      }
      el("text", { x: W - R, y: y(1) - 8, "text-anchor": "end" }, s2, narrow ? "100% = sale price" : "100% = valued at exactly the sale price");
      const bw = (W - L - R) / d.length;
      const cx = (i) => L + i * bw + bw / 2;
      el("path", { d: d.map((g, i) => `${i ? "L" : "M"}${cx(i)},${y(g.median_ratio)}`).join(""), fill: "none", stroke: "var(--accent)", "stroke-width": 2, opacity: 0.4 }, s2);
      d.forEach((g, i) => {
        const c = el("circle", { cx: cx(i), cy: y(g.median_ratio), r: 8, fill: "var(--accent)", stroke: "var(--card)", "stroke-width": 2 }, s2);
        el("title", {}, c, `Homes that sold for ${money(g.price_min)}–${money(g.price_max)}: valued at ${Math.round(g.median_ratio * 100)}% of sale price (${g.n} sales)`);
        el("text", { x: cx(i), y: y(g.median_ratio) + 24, "text-anchor": "middle", class: "lbl" }, s2, Math.round(g.median_ratio * 100) + "%");
        if (!narrow || i % 2 === 0) el("text", { x: cx(i), y: H - 26, "text-anchor": "middle" }, s2, "$" + Math.round(g.price_min / 1000) + "k");
      });
      el("text", { x: L, y: H - 6 }, s2, "← cheaper homes");
      el("text", { x: W - R, y: H - 6, "text-anchor": "end" }, s2, "more expensive homes →");
      $("decile").replaceChildren(s2);
      const avg = (a) => a.reduce((t, g) => t + g.median_ratio, 0) / a.length;
      const gap = d.length >= 6 ? avg(d.slice(0, 3)) - avg(d.slice(-3)) : 0;
      const cheapPct = Math.round(avg(d.slice(0, 3)) * 100), expPct = Math.round(avg(d.slice(-3)) * 100);
      $("fair-note").innerHTML = gap > 0.03
        ? `<p class="fair-note"><b>Cheaper homes tend to be valued higher relative to their sale price than expensive homes.</b> In this group, the city's values for the cheapest three tiers averaged about ${cheapPct}% of sale price versus ${expPct}% for the most expensive three. That means owners of cheaper homes can pay more tax relative to what their home is worth.</p>`
        : gap < -0.03
        ? `<p class="fair-note"><b>Cheaper homes tend to be valued lower relative to their sale price than expensive homes.</b> In this group, the city's values for the cheapest three tiers averaged about ${cheapPct}% of sale price versus ${expPct}% for the most expensive three. That means owners of cheaper homes may pay less tax relative to what their home is worth.</p>`
        : "";

      const bt = seg.backtest || {};
      const years = Object.keys(bt);
      const row = (label, fn) => `<tr><td>${label}</td>${years.map((yv) => `<td>${fn(bt[yv])}</td>`).join("")}</tr>`;
      $("bt").innerHTML = years.length ? `<tr><th></th>${years.map((yv) => `<th>${yv}</th>`).join("")}</tr>` +
        row("Homes tested", (a) => a.test_sales.toLocaleString()) +
        row("Our model was typically off by*", (a) => pct(a.model_median_abs_pct_error)) +
        row("The city's value was typically off by", (a) => pct(a.assessor_median_abs_pct_error)) : "";
      $("bt-note").textContent = years.length
        ? "*Our model estimates the price for the month each home sold, using only data from before January. The city's value is set for January 2 and isn't adjusted for later price changes, so part of its gap is timing."
        : "Not enough recent sales in this group to run the backtest.";
      const latest = years.length ? bt[years[years.length - 1]] : null;
      const quint = latest?.by_price_quintile;
      $("bt-quint").innerHTML = quint ? (() => {
        const names = ["cheapest fifth", "second fifth", "middle fifth", "fourth fifth", "most expensive fifth"];
        return `<p class="small muted" style="margin-top:16px">The same check split by sale price (${years[years.length - 1]}). A 90% range should hold about 9 in 10 prices in every tier, not only overall:</p>` +
          `<div class="tablewrap"><table><tr><th>Sale price</th><th>Off by</th><th>In 90%</th><th>In 50%</th></tr>` +
          quint.map((t, i) => `<tr title="${t.sales} sales"><td>${names[i] ?? ""}</td><td>${pct(t.model_median_abs_pct_error)}</td><td>${pct(t.interval_coverage)}</td><td>${pct(t.likely_range_coverage)}</td></tr>`).join("") +
          `</table></div>`;
      })() : "";
      const liveAll = seg.live || [];
      const live = liveAll.slice(-12).reverse();
      $("live-wrap").innerHTML = live.length ? `<h4>Checking our published estimates as homes sell</h4>` +
        `<p class="small muted">Each month we save the estimates and ranges shown on this page, then check them against homes that sold the following month. The model never saw those sales. A well-calibrated 90% range should contain about 90% of prices, and the 50% range about half.</p>` +
        `<div class="tablewrap"><table><tr><th>Month</th><th>Homes sold</th><th>Typically off by</th><th>In 90% range</th><th>In 50% range</th></tr>` +
        live.map((m) => `<tr><td>${m.month}</td><td>${m.sales}</td><td>${pct(m.median_abs_pct_error)}</td><td>${pct(m.range90_coverage)}</td><td>${pct(m.range50_coverage)}</td></tr>`).join("") +
        `</table></div>` : "";
    };
    if (segKeys.length) {
      $("seg-select").innerHTML = segKeys.map((k) => `<option value="${k}">${esc(segs[k].label || k)}</option>`).join("");
      $("seg-select").onchange = () => renderStats($("seg-select").value);
      renderStats(segKeys.includes("minneapolis_house") ? "minneapolis_house" : segKeys[0]);
    } else {
      renderStats("minneapolis_house");
    }
    $("why-no-verdict").textContent = "Why don't we just tell you \"your value is too high\"? We tried. About 1 in 5 homes we would have flagged still sold for more than the city's value, which is too often to be sure. So we show you the comparison and let you decide.";

    let hash = "";
    try { hash = decodeURIComponent(location.hash.slice(1)); } catch (err) { console.error(err); }
    // A hash that isn't an exact key (e.g. "3217 48th Avenue South" from the map) is normalized; failing that it
    // pre-fills the search box so the suggestions show.
    if (hash) {
      indexReady.then((ok) => {
        if (!ok) return;
        const key = index[hash] ? hash : (byNorm.get(norm(hash)) || norm(hash));
        if (index[key]) choose(key);
        else { $("q").value = hash; $("q").dispatchEvent(new Event("input")); $("q").focus(); }
      });
    }
  }).catch((err) => {
    // A missing, truncated or old-format summary used to leave the stats panels blank; say so instead.
    console.error(err);
    const b = document.createElement("div");
    b.style.cssText = "background:#fff4e5;color:#663c00;border-bottom:1px solid #f0c36d;padding:6px 12px;font-size:13px;text-align:center";
    b.textContent = `Citywide statistics couldn't load. Reload the page to retry.${stamp?.updated ? ` Data last updated ${stamp.updated.slice(0, 10)}.` : ""}`;
    document.body.prepend(b);
  });
})();
