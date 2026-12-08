const by = id => document.getElementById(id);
const map = by("map"), chart = by("chart");
let draft, metricNames, interferenceModels, interferenceDefaults, trafficOptions, selected, frame, drag, run, rows = [], clock = 0;
let playing = false, last = 0, generation = 0;

async function api(path, body) {
    const response = await fetch(path, body === undefined ? {} : {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
    });
    const data = await response.json();
    if (!response.ok) throw Error(data.error);
    return data;
}
function action(id, callback) {
    by(id).onclick = async () => {
        by("notice").textContent = "";
        try { await callback(); } catch (error) { by("notice").textContent = error.message; }
    };
}
function element(tag, text, parent) {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.append(node);
    return node;
}
function options(select, choices, current) {
    select.replaceChildren();
    for (const choice of choices) {
        const value = String(choice);
        select.add(new Option(value, value));
    }
    if (current != null) select.value = current;
}
function section(parent, name, open = false) {
    const node = element("details", "", parent);
    node.open = open;
    element("summary", name, node);
    return node;
}
function field(parent, title, object, key, choices, redraw = draw) {
    const label = element("label", title, parent);
    const input = element(choices ? "select" : "input", "", label);
    if (choices) options(input, choices, object[key]);
    else {
        input.type = typeof object[key] === "number" ? "number" : "text";
        input.step = "any";
        input.value = object[key] ?? "";
    }
    input.oninput = () => {
        object[key] = input.type === "number" ? input.valueAsNumber : input.value;
        redraw();
    };
    return input;
}
// Groups claim UEs in list order.
const groupOf = (groups, index) => groups.find(group => (index -= group.ue_count) < 0);
function renderTraffic(root, open) {
    const panel = section(root, "Traffic", open);
    panel.id = "traffic";
    const refresh = () => { renderEditor(); draw(); };
    const groups = draft.traffic_groups;
    if (!groups) {
        for (const key of Object.keys(draft.traffic)) field(panel, key.replaceAll("_", " "), draft.traffic, key);
        element("button", "Use traffic groups", panel).onclick = () => {
            const t = draft.traffic;
            draft.traffic_groups = [{name: "default", ue_count: draft.ues.length, direction: "downlink",
                payload_bytes: t.packet_bytes, arrival: "poisson", interval_s: t.interval_ns / 1e9,
                start_s: t.start_ns / 1e9, stop_s: t.stop_ns / 1e9}];
            refresh();
        };
        return;
    }
    let first = 0;
    groups.forEach((group, index) => {
        const box = element("fieldset", "", panel);
        element("legend", group.name, box);
        const members = draft.ues.slice(first, first += group.ue_count || 0).map(ue => ue.id);
        element("p", "UEs: " + (members.join(", ") || "none"), box);
        field(box, "Name", group, "name").onchange = refresh;
        const preset = {name: ""};
        field(box, "Apply preset", preset, "name", ["", ...Object.keys(trafficOptions.profiles)], () => {
            delete group.deadline_s;
            Object.assign(group, trafficOptions.profiles[preset.name]);
            refresh();
        });
        field(box, "Number of UEs", group, "ue_count").onchange = refresh;
        field(box, "Direction", group, "direction", trafficOptions.directions);
        field(box, "Arrivals", group, "arrival", trafficOptions.arrivals, () => {
            if (trafficOptions.interval_arrivals.includes(group.arrival)) group.interval_s ??= 0.02;
            refresh();
        });
        field(box, "Payload (bytes)", group, "payload_bytes");
        if (trafficOptions.interval_arrivals.includes(group.arrival)) field(box, "Mean interval (s)", group, "interval_s");
        field(box, "Start (s)", group, "start_s");
        field(box, "Stop (s)", group, "stop_s");
        const deadline = {value: group.deadline_s};
        field(box, "Deadline (s, optional)", deadline, "value", null, () => {
            if (Number.isFinite(deadline.value)) group.deadline_s = deadline.value;
            else delete group.deadline_s;
        }).type = "number";
        if (groups.length > 1) element("button", "Remove group", box).onclick = () => {
            groups.splice(index, 1);
            groups[Math.max(0, index - 1)].ue_count += group.ue_count;
            refresh();
        };
    });
    element("button", "Add traffic group", panel).onclick = () => {
        const donor = groups.findLast(group => group.ue_count > 1);
        if (!donor) {
            by("notice").textContent = "Each group needs a UE. Add a UE first.";
            return;
        }
        donor.ue_count--;
        let i = 1;
        while (groups.some(group => group.name === "group" + i)) i++;
        groups.push({...groups.at(-1), name: "group" + i, ue_count: 1});
        refresh();
    };
}
function renderEditor() {
    const trafficOpen = by("traffic")?.open;
    const root = by("fields");
    root.replaceChildren();
    if (!selected || ![...draft.cells, ...draft.ues].includes(selected))
        selected = draft.cells[0] || draft.ues[0];
    const nodes = [...draft.cells, ...draft.ues];
    const group = section(root, "Nodes", true);
    const select = element("select", "", element("label", "Selected node", group));
    nodes.forEach((node, i) => select.add(new Option(node.id, i)));
    select.value = nodes.indexOf(selected);
    select.onchange = () => { selected = nodes[select.value]; renderEditor(); draw(); };
    if (selected) {
        const node = selected, old = node.id;
        const name = field(group, "ID", node, "id", null, draw);
        name.onchange = () => {
            if (draft.cells.includes(node))
                draft.ues.filter(ue => ue.serving_cell === old).forEach(ue => ue.serving_cell = node.id);
            renderEditor();
        };
        for (const [key, title] of [["position_m", "Position (m)"], ["velocity_mps", "Velocity (m/s)"]]) {
            if (!node[key]) continue;
            element("span", title, group);
            const xyz = element("div", "", group);
            xyz.className = "coordinates";
            [..."XYZ"].forEach((axis, index) => field(xyz, axis, node[key], index));
        }
        if (draft.ues.includes(node)) field(group, "Serving cell", node, "serving_cell", draft.cells.map(c => c.id));
        const remove = element("button", "Remove selected node", group);
        remove.onclick = () => {
            const list = draft.cells.includes(node) ? draft.cells : draft.ues;
            if (list.length === 1) {
                by("notice").textContent = "Keep at least one gNB and one UE.";
                return;
            }
            const dependents = draft.ues.filter(ue => ue.serving_cell === node.id);
            if (list === draft.cells && dependents.length) {
                const replacement = prompt("Reassign affected UEs to a cell ID", list.find(c => c !== node).id);
                if (!list.some(c => c !== node && c.id === replacement)) return;
                dependents.forEach(ue => ue.serving_cell = replacement);
            }
            if (list === draft.ues && draft.traffic_groups) {
                const groups = draft.traffic_groups, group = groupOf(groups, list.indexOf(node));
                if (group && !--group.ue_count) groups.splice(groups.indexOf(group), 1);
            }
            list.splice(list.indexOf(node), 1);
            renderEditor();
            draw();
        };
    }
    const sim = section(root, "Simulation");
    field(sim, "Warm-up (s)", draft, "warmup_s");
    field(sim, "Duration (ns)", draft, "duration_ns");
    const seed = {list: draft.seeds.join(", ")};
    field(sim, "Seeds (comma separated)", seed, "list", null, () => {
        draft.seeds = seed.list.split(",").map(item => item.trim() ? Number(item) : null);
    });
    field(sim, "Association", draft, "association", ["fixed", "handover"]);
    field(sim, "Scheduler", draft, "scheduler", ["maxci", "pf"]);
    const carrier = section(root, "Carrier");
    for (const key of Object.keys(draft.carrier)) field(carrier, key.replaceAll("_", " "), draft.carrier, key);
    renderTraffic(root, trafficOpen);
    const channel = section(root, "Channel", draft.channel.type === "trace");
    field(channel, "Model", draft.channel, "type", ["builtin", "trace"], () => {
        draft.channel = draft.channel.type === "trace"
            ? {type: "trace", csv: "", manifest: "", no_path_floor_db: -300} : {type: "builtin"};
        renderEditor();
    });
    if (draft.channel.type === "trace") {
        field(channel, "Gain CSV path", draft.channel, "csv");
        field(channel, "Manifest path", draft.channel, "manifest");
        field(channel, "No-path floor (dB)", draft.channel, "no_path_floor_db");
    }
    const interference = section(root, "Downlink interference");
    field(interference, "Model", draft.interference, "model", interferenceModels, () => {
        const model = draft.interference.model;
        draft.interference = {model};
        if (model === "constant") draft.interference.constant_w = interferenceDefaults.constant_w;
        if (model === "rician") draft.interference.k_db = interferenceDefaults.k_db;
        renderEditor();
    });
    if (draft.interference.model === "constant") {
        field(interference, "Fixed power (W per RB)", draft.interference, "constant_w");
    }
    if (draft.interference.model === "rician") {
        field(interference, "Rician K-factor (dB)", draft.interference, "k_db");
    }
    const metrics = section(root, "Recorded metrics");
    for (const key of metricNames) {
        const checkbox = element("input", "", element("label", key.replaceAll("_", " "), metrics));
        checkbox.type = "checkbox";
        checkbox.checked = draft.metrics.includes(key);
        checkbox.onchange = () => {
            draft.metrics = checkbox.checked ? [...draft.metrics, key] : draft.metrics.filter(m => m !== key);
        };
    }
}
function surface(canvas) {
    const {width, height} = canvas.getBoundingClientRect();
    const ratio = window.devicePixelRatio || 1;
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    const ctx = canvas.getContext("2d");
    ctx.scale(ratio, ratio);
    ctx.font = "12px monospace";
    return {ctx, width, height};
}
function draw() {
    const scenario = run?.scenario || draft;
    if (!scenario) return;
    const {ctx, width, height} = surface(map);
    const duration = scenario.duration_ns / 1e9;
    const position = (ue, time) => ue.position_m.map((p, i) => p + ue.velocity_mps[i] * time);
    const points = [...scenario.cells.map(c => c.position_m),
        ...scenario.ues.flatMap(ue => [ue.position_m, position(ue, duration)])].filter(p => p.every(Number.isFinite));
    if (!points.length) return;
    if (!drag) {
        const bounds = [0, 1].map(i => [Math.min(...points.map(p => p[i])), Math.max(...points.map(p => p[i]))]);
        const scale = Math.min(Math.max(1, width - 100) / Math.max(10, bounds[0][1] - bounds[0][0]),
            Math.max(1, height - 100) / Math.max(10, bounds[1][1] - bounds[1][0]));
        frame = {scale, x: width / 2 - scale * (bounds[0][0] + bounds[0][1]) / 2,
            y: height / 2 + scale * (bounds[1][0] + bounds[1][1]) / 2};
    }
    const xy = p => [frame.x + p[0] * frame.scale, frame.y - p[1] * frame.scale];
    const step = 10 ** Math.ceil(Math.log10(45 / frame.scale));
    ctx.strokeStyle = "#324661";
    ctx.fillStyle = "#bacbda";
    for (let x = Math.ceil(-frame.x / frame.scale / step) * step; xy([x, 0])[0] < width; x += step) {
        const [px] = xy([x, 0]);
        ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, height); ctx.stroke();
        ctx.fillText(x.toPrecision(4), px + 3, height - 8);
    }
    for (let y = Math.floor(frame.y / frame.scale / step) * step; xy([0, y])[1] < height; y -= step) {
        const [, py] = xy([0, y]);
        ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(width, py); ctx.stroke();
        ctx.fillText(y.toPrecision(4), 4, py - 4);
    }
    const line = (a, b, color, dash) => {
        ctx.strokeStyle = color; ctx.setLineDash(dash); ctx.beginPath();
        ctx.moveTo(...xy(a)); ctx.lineTo(...xy(b)); ctx.stroke(); ctx.setLineDash([]);
    };
    for (const ue of scenario.ues) {
        line(ue.position_m, position(ue, duration), "#f7bd76", [6, 5]);
        const association = run && rows.findLast(r => r.metric === "serving_cell" &&
            r.entity_id === ue.id && r.t <= clock);
        const cell = scenario.cells.find(c => c.id === (association?.value ??
            (scenario.association === "fixed" ? ue.serving_cell : null)));
        if (cell) line(position(ue, clock), cell.position_m, "#658ba0", [2, 4]);
    }
    for (const [nodes, cell] of [[scenario.cells, true], [scenario.ues, false]]) {
        for (const [index, node] of nodes.entries()) {
            const [x, y] = xy(cell ? node.position_m : position(node, clock));
            ctx.fillStyle = cell ? "#78e4d2" : "#f7bd76";
            ctx.beginPath();
            if (cell) ctx.rect(x - 6, y - 6, 12, 12);
            else ctx.arc(x, y, 6, 0, Math.PI * 2);
            ctx.fill();
            if (!run && node === selected) { ctx.strokeStyle = "#fff"; ctx.stroke(); }
            const group = !cell && scenario.traffic_groups && groupOf(scenario.traffic_groups, index);
            ctx.fillText(group ? `${node.id} (${group.name})` : node.id, x + 10, y - 8);
        }
    }
    if (run) {
        const latest = new Map();
        for (const row of rows) {
            if (row.metric === "interference_power" && row.time_ns && row.t <= clock)
                latest.set(row.entity_id, row);
        }
        for (const ue of scenario.ues) {
            const sample = latest.get(ue.id);
            if (!sample) continue;
            const power = Number(sample.value);
            if (!Number.isFinite(power) || power < 0) continue;
            const [x, y] = xy(position(ue, clock));
            if (power > 0) {
                ctx.strokeStyle = "#f08b9d";
                ctx.beginPath();
                ctx.arc(x, y, 12, 0, Math.PI * 2);
                ctx.stroke();
            }
            ctx.fillStyle = "#f08b9d";
            const label = power === 0 ? "I = 0 W/RB" : `I = ${power.toExponential(2)} W/RB`;
            ctx.fillText(label, x + 10, y + 16);
        }
    }
    by("interference-map-note").hidden = !run;
    if (run) drawChart();
}
function pointer(event) {
    const box = map.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
}
map.onpointerdown = event => {
    if (run || !frame) return;
    const [x, y] = pointer(event);
    const node = [...draft.cells, ...draft.ues].find(n => Math.hypot(
        x - frame.x - n.position_m[0] * frame.scale,
        y - frame.y + n.position_m[1] * frame.scale) < 14);
    if (!node) return;
    selected = drag = node;
    map.setPointerCapture(event.pointerId);
    renderEditor(); draw();
};
map.onpointermove = event => {
    if (!drag) return;
    const [x, y] = pointer(event);
    drag.position_m[0] = Math.round((x - frame.x) / frame.scale * 100) / 100;
    drag.position_m[1] = Math.round((frame.y - y) / frame.scale * 100) / 100;
    draw();
};
map.onpointerup = map.onpointercancel = () => {
    if (!drag) return;
    drag = null;
    renderEditor(); draw();
};
function addNode(cell) {
    const list = cell ? draft.cells : draft.ues, prefix = cell ? "cell" : "ue";
    let i = 1;
    while ([...draft.cells, ...draft.ues].some(n => n.id === prefix + i)) i++;
    const [x, y, z] = selected?.position_m || [0, 0, 0];
    const node = {id: prefix + i, position_m: [x + 8, y + 8, z]};
    if (!cell) Object.assign(node, {velocity_mps: [0, 0, 0], serving_cell: draft.cells[0].id});
    list.push(node);
    if (!cell && draft.traffic_groups) draft.traffic_groups.at(-1).ue_count++;
    selected = node;
    renderEditor(); draw();
}
const seriesKey = row => [row.metric, row.entity_id, row.peer_id, row.direction].filter(Boolean).join(" / ");
function drawChart() {
    const {ctx, width, height} = surface(chart);
    const data = seriesData;
    by("sample").textContent = "";
    if (!data.length) { ctx.fillStyle = "#bacbda"; ctx.fillText("No numeric time series", 12, 25); return; }
    const end = run.scenario.duration_ns / 1e9, pad = 34;
    const x = t => pad + t / end * (width - pad - 8);
    const y = v => height - 20 - (v - range[0]) / (range[1] - range[0] || 1) * (height - 42);
    ctx.fillStyle = "#bacbda";
    ctx.fillText(range[1].toPrecision(3), 3, 18);
    ctx.fillText(range[0].toPrecision(3), 3, height - 8);
    ctx.fillText(data[0].unit, width - 32, height - 5);
    ctx.strokeStyle = "#78e4d2";
    ctx.beginPath();
    data.forEach((row, i) => ctx[i ? "lineTo" : "moveTo"](x(row.t), y(Number(row.value))));
    ctx.stroke();
    ctx.strokeStyle = "#f7bd76";
    ctx.beginPath(); ctx.moveTo(x(clock), 8); ctx.lineTo(x(clock), height - 14); ctx.stroke();
    const sample = data.findLast(row => row.t <= clock);
    by("sample").textContent = sample ? `${sample.value} ${sample.unit} at ${sample.t.toFixed(3)} s` : "Before first sample";
}
let seriesData = [], range = [0, 0];
function chooseSeries() {
    seriesData = rows.filter(row => row.time_ns && seriesKey(row) === by("series").value &&
        Number.isFinite(Number(row.value)));
    range = seriesData.reduce(([lo, hi], row) => [Math.min(lo, row.value), Math.max(hi, row.value)],
        [Infinity, -Infinity]);
    drawChart();
}
function showClock(time) {
    clock = time;
    by("time").value = clock;
    by("clock").value = clock.toFixed(3) + " s";
    draw();
}
function tick(now) {
    if (!playing || !run) return;
    const end = run.scenario.duration_ns / 1e9;
    showClock(Math.min(end, clock + (last ? (now - last) / 1000 : 0) * Number(by("speed").value)));
    last = now;
    if (clock < end) requestAnimationFrame(tick);
    else stop();
}
function stop() { playing = false; by("play").textContent = "Play"; }
async function refreshHistory(current = "") {
    const history = await api("/api/runs");
    options(by("history"), ["", ...history.map(r => r.run_id)], current);
    by("history").options[0].text = "Run history";
    history.forEach((r, i) => by("history").options[i + 1].text = r.run_id.slice(0, 10) + " · " + r.state);
}
function showTraffic(groups) {
    const table = element("table", "", by("summary"));
    element("caption", "Traffic groups", table);
    const head = element("tr", "", element("thead", "", table));
    for (const title of ["Group", "Delivered", "Goodput", "Delay p50 / p99", "In deadline"])
        element("th", title, head).scope = "col";
    const body = element("tbody", "", table);
    const show = (value, scale, digits, unit) => value == null ? "–" : (value * scale).toFixed(digits) + unit;
    for (const group of groups) {
        const row = element("tr", "", body);
        element("th", `${group.name} ${group.direction}`, row).scope = "row";
        for (const text of [
            `${group.packets_received}/${group.packets_sent} (${show(group.delivery_ratio, 100, 1, "%")})`,
            show(group.goodput_bps, 1e-3, 1, " kbit/s"),
            `${show(group.delay_p50_s, 1e3, 2, "")} / ${show(group.delay_p99_s, 1e3, 2, " ms")}`,
            show(group.deadline_success_ratio, 100, 1, "%")]) element("td", text, row);
    }
}
async function readSeed() {
    const token = ++generation;
    rows = [];
    seriesData = [];
    by("summary").replaceChildren();
    if (run.status.state === "succeeded") by("log").hidden = true;
    const seed = by("seed").value;
    if (run.status.state === "succeeded") {
        const {csv} = await api(`/api/runs/${run.status.run_id}/${seed}/metrics`);
        if (token !== generation) return;
        const [columns, ...lines] = csv.trim().split(/\r?\n/);
        // The runner writes IDs, numbers and fixed unit names without embedded CSV delimiters.
        const keys = columns.split(",");
        rows = lines.map(line => Object.fromEntries(line.split(",").map((value, i) => [keys[i], value])))
            .map(row => ({...row, t: Number(row.time_ns) / 1e9})).sort((a, b) => a.t - b.t);
        const total = metric => {
            const values = rows.filter(r => r.metric === metric);
            return values.length ? values.reduce((count, row) => count + Number(row.value), 0) : null;
        };
        const sent = total("packets_sent"), received = total("packets_received");
        // Full-buffer sources overflow their queue by design.
        const saturated = run.scenario.traffic_groups?.some(group => group.arrival === "full_buffer");
        const ratio = saturated ? "not meaningful with full-buffer traffic" : sent && received !== null ? (received / sent * 100).toFixed(1) + "%" : "Unavailable";
        element("p", `Sent ${sent ?? "unavailable"} · Received ${received ?? "unavailable"} · Delivery ${ratio}`, by("summary"));
        const attempt = run.result?.attempts.find(a => String(a.seed) === seed);
        if (attempt?.traffic) showTraffic(attempt.traffic);
        const interference = rows.filter(row => row.metric === "interference_power");
        if (interference.length) {
            const active = interference.filter(row => Number(row.value) > 0);
            const peak = interference.reduce((value, row) => Math.max(value, Number(row.value)), 0);
            element("p", `Interference measured in ${active.length} of ${interference.length} reception samples. Peak mean power per allocated RB: ${peak.toExponential(3)} W/RB.`, by("summary"));
        } else {
            element("p", "Interference power was not recorded in this run. Enable interference_power under Recorded metrics for a new run.", by("summary"));
        }
        const missing = attempt?.unavailable_metrics || [];
        if (missing.length) element("p", "Unavailable · " + missing.join(", "), by("summary"));
    }
    options(by("series"), [...new Set(rows.filter(r => r.time_ns && Number.isFinite(Number(r.value))).map(seriesKey))]);
    chooseSeries();
    draw();
}
async function openRun(id) {
    const token = ++generation;
    const data = await api("/api/runs/" + id);
    if (token !== generation) return;
    stop();
    run = data;
    rows = [];
    seriesData = [];
    by("editor").hidden = true;
    by("review").hidden = false;
    by("map-title").textContent = "Run map · planned route";
    by("state").textContent = data.status.state + (data.result?.error ? " · " + data.result.error : "");
    const active = ["queued", "running"].includes(data.status.state);
    by("cancel").hidden = !active;
    by("playback").hidden = data.status.state !== "succeeded";
    const previous = by("seed").value;
    options(by("seed"), data.scenario.seeds, data.scenario.seeds.includes(Number(previous)) ? previous : null);
    by("time").max = data.scenario.duration_ns / 1e9;
    by("time").step = "any";
    showClock(0);
    await readSeed();
    if (active) {
        const stage = generation;
        setTimeout(() => {
            if (generation === stage) openRun(id).catch(report);
        }, 600);
    } else await refreshHistory(id);
}
function report(error) { by("notice").textContent = error.message; }
async function start() {
    const reference = await api("/api/reference");
    draft = reference.scenario;
    interferenceModels = reference.interference_models;
    interferenceDefaults = reference.interference_defaults;
    trafficOptions = reference.traffic;
    metricNames = reference.metrics;
    renderEditor(); draw();
    await refreshHistory();
}
action("add-cell", () => addNode(true));
action("add-ue", () => addNode(false));
action("build", () => {
    generation++;
    stop(); run = null; clock = 0;
    by("editor").hidden = false;
    by("review").hidden = by("playback").hidden = true;
    by("map-title").textContent = "Scenario map";
    by("history").value = "";
    renderEditor(); draw();
});
action("validate", async () => { await api("/api/validate", draft); by("notice").textContent = "Scenario is valid."; });
action("run", async () => {
    by("run").disabled = true;
    try {
        const {run_id} = await api("/api/runs", draft);
        await refreshHistory(run_id);
        await openRun(run_id);
    } finally { by("run").disabled = false; }
});
action("cancel", async () => { await api(`/api/runs/${run.status.run_id}/cancel`, {}); });
action("show-log", async () => {
    const {log} = await api(`/api/runs/${run.status.run_id}/${by("seed").value}/log`);
    by("log").textContent = log;
    by("log").hidden = false;
});
action("import", () => by("file").click());
by("file").onchange = async () => {
    try {
        const data = JSON.parse(await by("file").files[0].text());
        await api("/api/validate", data);
        const defaults = (await api("/api/reference")).scenario;
        draft = {...defaults, ...data,
            traffic: {packet_bytes: 512, interval_ns: Math.min(20000000, data.duration_ns),
                start_ns: Math.min(100000000, Math.floor(data.duration_ns / 2)),
                stop_ns: data.duration_ns, ...data.traffic}};
        draft.ues = draft.ues.map(ue => ({velocity_mps: [0, 0, 0], ...ue}));
        if (draft.channel.type === "trace") draft.channel = {no_path_floor_db: -300, ...draft.channel};
        const parameters = {constant: "constant_w", rician: "k_db"};
        const key = parameters[draft.interference.model];
        if (key && draft.interference[key] == null) draft.interference[key] = interferenceDefaults[key];
        renderEditor(); draw();
    } catch (error) { report(error); }
    finally { by("file").value = ""; }
};
action("export", async () => {
    await api("/api/validate", draft);
    const url = URL.createObjectURL(new Blob([JSON.stringify(draft, null, 2) + "\n"], {type: "application/json"}));
    const link = document.createElement("a");
    link.href = url; link.download = "scenario.json"; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
});
by("history").onchange = () => { if (by("history").value) openRun(by("history").value).catch(report); };
by("seed").onchange = () => { if (run.status.state === "succeeded") readSeed().catch(report); };
by("series").onchange = chooseSeries;
by("time").oninput = () => showClock(Number(by("time").value));
action("play", () => {
    if (playing) { stop(); return; }
    if (clock >= run.scenario.duration_ns / 1e9) showClock(0);
    last = 0; playing = true; by("play").textContent = "Pause";
    requestAnimationFrame(tick);
});
window.addEventListener("resize", draw);
start().catch(report);
