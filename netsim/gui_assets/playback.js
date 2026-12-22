const readings = new Map(), ranges = new Map(), series = new Map();
const chartColors = ["#64dfcb", "#ffb865", "#88baff", "#ddacff", "#fc899e", "#c1e47d"];
const noSample = "#96a1b2";
const secondsFormat = new Intl.NumberFormat("en-US", {minimumFractionDigits: 3, maximumFractionDigits: 9});
let sampleTimes = [], devicePoints = [];

function metricTitle(key) {
    return key[0].toUpperCase() + key.slice(1).replaceAll("_", " ").replace("sinr", "SINR");
}
function stamp(time) {
    return secondsFormat.format(time) + " s";
}
function numberLabel(value) {
    return value !== 0 && Math.abs(value) < .001 ? value.toExponential(2) : String(+value.toPrecision(4));
}
function measurement(row) {
    if (!row) return "—";
    if (row.metric === "serving_cell") return row.value || "Detached";
    return `${numberLabel(row.value)} ${row.unit}`;
}
function resetPlayback() {
    chartObserver.disconnect();
    readings.clear();
    ranges.clear();
    series.clear();
    sampleTimes = [];
    devicePoints = [];
    for (const id of ["review", "playback", "totals", "overlay-control", "scale", "export-csv"])
        by(id).hidden = true;
    for (const id of ["summary", "totals", "inspection", "charts", "device", "overlay"])
        by(id).replaceChildren();
    by("export-csv").onclick = null;
    by("map-legend").hidden = false;
}
function loadPlayback(csv, attempt) {
    const [columns, ...lines] = csv.trim().split(/\r?\n/);
    const keys = columns.split(",");
    const times = new Set();
    const totals = {};
    for (const ue of run.scenario.ues) readings.set(ue.id, new Map());
    // Normalized CSV contains only identifiers, fixed unit names and numbers.
    for (const line of lines) {
        const values = line.split(",");
        const row = Object.fromEntries(keys.map((key, i) => [key, values[i]]));
        const metric = row.metric;
        if (!row.time_ns) {
            totals[metric] = (totals[metric] ?? 0) + Number(row.value);
            continue;
        }
        const device = readings.get(row.entity_id);
        if (!device) continue;
        row.t = Number(row.time_ns) / 1e9;
        if (metric !== "serving_cell") {
            if (row.value === "" || !Number.isFinite(Number(row.value))) continue;
            row.value = Number(row.value);
            if (metric === "packet_delay") { row.value *= 1000; row.unit = "ms"; }
            if (!ranges.has(metric)) ranges.set(metric, {min: Infinity, max: -Infinity, sum: 0, count: 0, positive: 0, unit: row.unit});
            const range = ranges.get(metric);
            range.min = Math.min(range.min, row.value);
            range.max = Math.max(range.max, row.value);
            range.sum += row.value;
            range.count++;
            if (row.value > 0) range.positive++;
            const key = [metric, row.entity_id, row.peer_id, row.direction].join("/");
            if (!series.has(key)) series.set(key, []);
            series.get(key).push(row);
        }
        times.add(row.t);
        if (!device.has(metric)) device.set(metric, []);
        device.get(metric).push(row);
    }
    sampleTimes = [...times].sort((a, b) => a - b);
    for (const device of readings.values())
        for (const samples of device.values()) samples.sort((a, b) => a.t - b.t);
    for (const samples of series.values()) samples.sort((a, b) => a.t - b.t);
    renderTotals(totals, attempt);
    for (const id of ["review", "playback", "totals", "overlay-control", "export-csv"])
        by(id).hidden = false;
    by("export-csv").onclick = () => download(`metrics-${run.status.run_id}-${by("seed").value}.csv`, csv, "text/csv");
    options(by("device"), ["", ...readings.keys()]);
    by("device").options[0].text = "All UEs";
    if (readings.size === 1) by("device").selectedIndex = 1;
    for (const metric of ["topology", "serving_cell", ...ranges.keys(), "mobility"])
        by("overlay").add(new Option(metricTitle(metric), metric));
    by("add-chart").disabled = !series.size;
    if (series.size) addChart();
    else element("p", "No numeric time series recorded for this seed.", by("charts"));
    showOverlay();
}
function renderTotals(totals, attempt) {
    const {packets_sent: sent, packets_received: received} = totals;
    const saturated = run.scenario.traffic_groups?.some(group => group.arrival === "full_buffer");
    const ratio = !saturated && sent && received != null ? `${(100 * received / sent).toFixed(1)}%` : "—";
    const stats = [["Sent", sent], ["Received", received], ["Delivery", ratio]];
    for (const metric of ["packet_delay", "serving_sinr", "data_sinr"]) {
        const range = ranges.get(metric);
        if (range && !(saturated && metric === "packet_delay"))
            stats.push([`Mean ${metricTitle(metric).replace(/^./, c => c.toLowerCase())}`, `${numberLabel(range.sum / range.count)} ${range.unit}`]);
    }
    if (attempt?.traffic?.length) {
        const rate = attempt.traffic.reduce((sum, group) => sum + group.goodput_bps, 0);
        stats.push(["Goodput", `${numberLabel(rate / 1e6)} Mb/s`]);
        showTraffic(attempt.traffic);
    }
    element("h2", "Whole run", by("totals"));
    for (const [label, value] of stats) {
        const box = element("div", label, by("totals"));
        element("strong", value ?? "—", box);
    }
    if (saturated) element("p", "Delivery and average delay are omitted for full-buffer traffic.", by("summary"));
    const interference = ranges.get("interference_power");
    if (interference)
        element("p", `Interference in ${interference.positive} of ${interference.count} samples. Peak: ${numberLabel(interference.max)} W/RB.`, by("summary"));
    if (attempt?.unavailable_metrics?.length)
        element("p", `Unavailable: ${attempt.unavailable_metrics.map(metricTitle).join(", ")}`, by("summary"));
    if (run.scenario.channel.type === "builtin")
        element("p", "Received power requires trace propagation.", by("summary"));
}

// First timestamp after time, or at time when inclusive. Equal-time samples keep CSV order.
function boundary(items, time, inclusive = false) {
    let lo = 0, hi = items.length;
    while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        const t = items[mid].t ?? items[mid];
        if (t > time || (inclusive && t === time)) hi = mid;
        else lo = mid + 1;
    }
    return lo;
}
function latest(id, metric) {
    const data = readings.get(id)?.get(metric);
    return data?.[boundary(data, clock) - 1];
}
function servingCell(ue) {
    const row = latest(ue.id, "serving_cell");
    return row ? row.value : run.scenario.association === "fixed" ? ue.serving_cell : null;
}
function seek(time) {
    stop();
    showClock(time);
}
function stepSample(direction) {
    const index = direction > 0 ? boundary(sampleTimes, clock) : boundary(sampleTimes, clock, true) - 1;
    seek(sampleTimes[index] ?? (direction > 0 ? Number(by("time").max) : 0));
}
function cellColor(id) {
    const i = run.scenario.cells.findIndex(cell => cell.id === id);
    return i < 0 ? noSample : chartColors[i % chartColors.length];
}
function overlayColor(ue) {
    const metric = by("overlay").value;
    if (metric === "serving_cell") return cellColor(servingCell(ue));
    const range = ranges.get(metric);
    if (!range) return "#ffb865";
    const row = latest(ue.id, metric);
    if (!row) return noSample;
    const fraction = (row.value - range.min) / (range.max - range.min || 1);
    return `hsl(${200 - 190 * fraction} 85% 65%)`;
}
function showOverlay() {
    const metric = by("overlay").value, range = ranges.get(metric);
    const scale = by("scale");
    scale.replaceChildren();
    scale.hidden = !range && metric !== "serving_cell";
    by("map-legend").hidden = !scale.hidden;
    if (range) {
        scale.append(`${numberLabel(range.min)} ${range.unit}`);
        if (range.min !== range.max) {
            element("i", "", scale);
            scale.append(`${numberLabel(range.max)} ${range.unit}`);
        } else element("b", "●", scale);
    } else if (metric === "serving_cell") scale.append("UE matches serving cell");
    element("span", "● No sample", scale);
    draw();
}
function inspectAt(x, y) {
    let closest = -1, distance = 21;
    devicePoints.forEach(([px, py], i) => {
        const d = Math.hypot(x - px, y - py);
        if (d < distance) { closest = i; distance = d; }
    });
    if (closest < 0) return false;
    by("device").value = run.scenario.ues[closest].id;
    selectDevice();
    return true;
}
function selectDevice() {
    by("inspection").replaceChildren();
    for (const chart of by("charts").querySelectorAll("select")) chart.onchange();
    draw();
}
function updatePlayback(points) {
    devicePoints = points;
    const id = by("device").value;
    const panel = by("inspection");
    if (!id && !panel.childElementCount) {
        element("p", "Select a UE on the map or from the list to inspect its latest measurements.", panel);
    } else if (id) {
        const ue = run.scenario.ues[by("device").selectedIndex - 1];
        const position = ue.position_m.map((p, i) => (p + clock * ue.velocity_mps[i]).toFixed(1));
        if (!panel.childElementCount) {
            element("p", "", panel);
            const table = element("table", "", panel);
            const head = element("tr", "", table);
            for (const name of ["Latest", "Value", "Sample time"]) element("th", name, head);
            for (const metric of ["serving_cell", ...ranges.keys()]) {
                const line = element("tr", "", table);
                line.dataset.metric = metric;
                element("small", "", element("td", metricTitle(metric), line));
                element("td", "", line);
                element("td", "", line);
            }
        }
        panel.firstElementChild.textContent = `XYZ ${position.join(", ")} m · ${numberLabel(Math.hypot(...ue.velocity_mps))} m/s`;
        for (const line of panel.querySelectorAll("[data-metric]")) {
            const metric = line.dataset.metric;
            const row = latest(id, metric);
            if (line.sample === row && line.cells[1].textContent) continue;
            line.sample = row;
            const fixed = !row && metric === "serving_cell" && run.scenario.association === "fixed";
            line.querySelector("small").textContent = row?.peer_id || row?.direction || "";
            line.cells[1].textContent = fixed ? ue.serving_cell : measurement(row);
            line.cells[2].textContent = row ? stamp(row.t) : fixed ? "Fixed" : "—";
        }
    }
    by("charts").style.setProperty("--fraction", clock / Number(by("time").max));
}

// The time cursor moves independently of the series, so playback never redraws the full chart.
const chartObserver = new ResizeObserver(entries => {
    for (const {target} of entries) if (target.isConnected) drawPlot(target);
});
function addChart() {
    const charts = by("charts");
    const used = [...charts.querySelectorAll("select")].map(select => select.value);
    const metrics = [...ranges.keys()];
    const chart = element("section", "", charts);
    const bar = element("div", "", chart);
    bar.className = "actions";
    const select = element("select", "", bar);
    select.setAttribute("aria-label", "Chart metric");
    for (const key of metrics) select.add(new Option(`${metricTitle(key)} (${ranges.get(key).unit})`, key));
    select.value = metrics.find(key => !used.includes(key)) || metrics[0];
    const legend = element("div", "", bar);
    legend.className = "series-labels";
    const close = element("button", "", bar);
    close.title = "Remove chart";
    icon(close, "close");
    const plot = element("div", "", chart);
    plot.className = "plot";
    const canvas = element("canvas", "", plot);
    const tooltip = element("output", "", plot);
    tooltip.hidden = true;
    select.onchange = () => drawPlot(canvas);
    chartObserver.observe(canvas);
    close.onclick = () => { chartObserver.unobserve(canvas); chart.remove(); };
    charts.scrollLeft = charts.scrollWidth;
}
function drawPlot(canvas) {
    const plot = canvas.parentElement, chart = plot.parentElement;
    const metric = chart.querySelector("select").value;
    const legend = chart.querySelector(".series-labels"), tooltip = plot.querySelector("output");
    const device = by("device").value;
    const groups = [...series.values()].filter(([row]) => row.metric === metric &&
        (!device || row.entity_id === device));
    const {ctx, width, height} = surface(canvas);
    const duration = Number(by("time").max);
    const left = 76, right = width - 24, bottom = height - 22, top = 12;
    const x = time => left + time / duration * (right - left);
    const timeAt = event => Math.min(1, Math.max(0, (event.offsetX - left) / (right - left))) * duration;
    const label = row => [row.entity_id, row.peer_id, row.direction].filter(Boolean).join(" · ");
    canvas.setAttribute("aria-label", `${metricTitle(metric)} over time for ${device || "all UEs"}`);
    canvas.onclick = event => seek(timeAt(event));
    canvas.onmouseleave = () => { tooltip.hidden = true; };
    tooltip.hidden = true;
    legend.replaceChildren();
    if (!groups.length) {
        canvas.onmousemove = null;
        ctx.fillStyle = "#adb7c6";
        ctx.fillText("No samples for this UE", 18, 32);
        return;
    }
    let min = Infinity, max = -Infinity;
    for (const group of groups) for (const row of group) {
        min = Math.min(min, row.value);
        max = Math.max(max, row.value);
    }
    const y = value => min === max ? (top + bottom) / 2 :
        bottom - (value - min) / (max - min) * (bottom - top);
    ctx.fillStyle = "#adb7c6";
    ctx.strokeStyle = "#35404c";
    ctx.font = "11px monospace";
    ctx.textAlign = "right";
    for (const value of min === max ? [min] : [min, (min + max) / 2, max]) {
        ctx.fillText(numberLabel(value), left - 8, y(value) + 4);
        ctx.beginPath(); ctx.moveTo(left, y(value)); ctx.lineTo(right, y(value)); ctx.stroke();
    }
    ctx.textAlign = "center";
    const ticks = Math.max(2, Math.floor((right - left) / 100));
    for (let i = 0; i <= ticks; i++) {
        const t = duration * i / ticks;
        ctx.fillText(numberLabel(t) + "s", x(t), height - 5);
    }
    groups.forEach((group, i) => {
        const color = chartColors[i % chartColors.length];
        element("span", label(group[0]), legend).style.color = color;
        ctx.strokeStyle = ctx.fillStyle = color;
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        for (const row of group) {
            ctx.lineTo(x(row.t), y(row.value));
            if (group.length < 150) ctx.fillRect(x(row.t) - 1.5, y(row.value) - 1.5, 3, 3);
        }
        ctx.stroke();
    });
    canvas.onmousemove = event => {
        const time = timeAt(event);
        const lines = [];
        for (const group of groups) {
            const row = group[boundary(group, time) - 1];
            if (row) lines.push(`${label(row)}: ${measurement(row)} at ${row.time_ns} ns`);
        }
        tooltip.textContent = lines.join("\n") || "Before first sample";
        tooltip.hidden = false;
        tooltip.style.left = `${Math.max(0, Math.min(event.offsetX + 10, width - tooltip.offsetWidth))}px`;
    };
}
