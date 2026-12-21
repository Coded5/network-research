const heatModes = {
    power: ["Received power", "dBm"], cell: ["Strongest cell", ""], path_loss: ["Path loss", "dB"],
    interference: ["Interference", "dBm"], sinr: ["SINR", "dB"], los: ["Line of sight", ""],
    reflected: ["Reflected power", "dBm"], difference: ["Change vs free space", "dB"],
};
const spectrum = [[42, 36, 93], [56, 82, 173], [23, 164, 184], [88, 215, 168], [251, 212, 105], [255, 104, 73]];
const rayColors = {direct: "#8dffba", reflected: "#73b8ff", transmitted: "#ffb852", blocked: "#ff7171"};
const heat = {}, rays = {};
let sourceIds = [], raster;

function initCoverage() {
    by("heat-controls").addEventListener("beforetoggle", () => {
        const button = by("map-options").getBoundingClientRect();
        by("heat-controls").style.right = `${Math.max(5, innerWidth - button.right)}px`;
        by("heat-controls").style.top = `${Math.max(4, Math.min(button.bottom + 9, innerHeight * .23))}px`;
    });
    by("heatmap").onchange = draw;
    map.onpointerleave = () => { by("probe").hidden = true; };
    by("heat-controls").oninput = () => {
        const mode = by("heat-mode").value;
        by("heat-source").disabled = mode === "cell";
        by("custom-spacing").hidden = by("heat-step").value !== "custom";
        by("limits").hidden = by("auto-range").checked || ["cell", "los"].includes(mode);
        by("ray-key").hidden = !by("show-rays").checked;
        raster = null;
        draw();
    };
    action("recalculate", () => {
        heat.key = rays.key = null;
        by("heatmap").checked = true;
        draw();
    });
}
function coverageInput(s) {
    return {
        cells: s.cells, carrier: s.carrier, obstacles: s.obstacles || [],
        source: by("heat-source").disabled ? "" : by("heat-source").value,
        depth: by("heat-reflections").checked ? s.channel.depth ?? 1 : 0,
        resolution: s.channel.resolution ?? 24,
        transmission: s.channel.transmission ?? true, absorption: by("heat-absorption").checked,
    };
}
// Keep at most one calculation in flight per layer. Drop intermediate drag frames.
function requestCoverage(layer, input, delay) {
    const key = JSON.stringify(input);
    if (key === layer.key) return;
    layer.key = key;
    layer.preview = input.preview;
    layer.error = "";
    if (input.preview && layer.timer) return;
    clearTimeout(layer.timer);
    if (layer.pending) return;
    async function calculate() {
        layer.timer = null;
        const request = layer.key;
        if (!request) return;
        const params = JSON.parse(request);
        layer.pending = true;
        try {
            const result = await api("/api/coverage", params);
            if (request === layer.key || (params.preview && layer.preview)) {
                layer.data = result;
                layer.ready = request;
                if (layer === heat) raster = null;
            }
        } catch (error) {
            if (request === layer.key) layer.error = error.message;
        } finally {
            layer.pending = false;
            if (request !== layer.key) layer.timer = setTimeout(calculate, delay);
            draw();
        }
    }
    layer.timer = setTimeout(calculate, delay);
}
function cellRGB(index) {
    const hex = chartColors[index % chartColors.length];
    return [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
}
function shade(fraction) {
    const value = Math.max(0, Math.min(1, fraction)) * (spectrum.length - 1);
    const i = Math.min(Math.floor(value), spectrum.length - 2);
    return spectrum[i].map((v, j) => v + (value - i) * (spectrum[i + 1][j] - v));
}
function renderCoverage(data) {
    const {nx, ny, values, bounds} = data;
    const mode = by("heat-mode").value, samples = values[mode];
    const categorical = mode === "cell" || mode === "los";
    const visible = samples.filter(v => v != null);
    let low = Math.min(...visible), high = Math.max(...visible);
    if (!categorical && !by("auto-range").checked) {
        low = by("heat-min").valueAsNumber;
        high = by("heat-max").valueAsNumber;
        if (!(low < high)) {
            by("heat-key").textContent = "Set maximum above minimum";
            return null;
        }
    }
    const canvas = document.createElement("canvas");
    canvas.width = nx; canvas.height = ny;
    const ctx = canvas.getContext("2d");
    const image = ctx.createImageData(nx, ny);
    const boundaries = by("boundaries").checked, contours = !categorical && by("contours").checked;
    const band = value => Math.floor(10 * (value - low) / (high - low || 1));
    for (let i = 0; i < samples.length; i++) {
        const value = samples[i];
        let rgb;
        if (value == null || (mode === "cell" && values.power[i] == null)) rgb = [30, 30, 47];
        else if (mode === "cell") rgb = cellRGB(value);
        else if (mode === "los") rgb = value ? spectrum[3] : spectrum[0];
        else rgb = shade((value - low) / (high - low || 1));
        const edge = j => (boundaries && values.cell[j] !== values.cell[i]) ||
            (contours && band(samples[j]) !== band(value));
        if ((i % nx && edge(i - 1)) || (i >= nx && edge(i - nx))) rgb = [195, 221, 241];
        image.data.set([...rgb, 255], i * 4);
    }
    ctx.putImageData(image, 0, 0);
    const key = by("heat-key");
    key.replaceChildren();
    const [label, unit] = heatModes[mode];
    element("strong", `Estimate · ${label}` + (unit ? ` · ${unit}` : ""), key);
    if (mode === "cell") {
        for (const i of new Set(samples)) {
            const name = element("span", sourceIds[i], key);
            name.style.color = chartColors[i % chartColors.length];
        }
    } else if (mode === "los") {
        element("span", "Blocked", key);
        element("i", "", key).className = "binary";
        element("span", "Clear", key);
    } else if (!visible.length) {
        element("span", "No power", key);
    } else {
        element("span", numberLabel(low), key);
        if (low !== high) {
            element("i", "", key);
            element("span", numberLabel(high), key);
        }
    }
    const step = Math.max((bounds[2] - bounds[0]) / nx, (bounds[3] - bounds[1]) / ny);
    element("small", `${numberLabel(step)} m grid`, key);
    return canvas;
}
function drawCoverage(ctx, s, width, height) {
    const ids = s.cells.map(cell => cell.id);
    if (sourceIds.length !== ids.length || ids.some((id, i) => id !== sourceIds[i])) {
        const select = by("heat-source");
        options(select, ["", ...ids], ids.includes(select.value) ? select.value : "");
        select.options[0].text = "Strongest cell";
        sourceIds = ids;
    }
    const key = by("heat-key");
    key.hidden = !by("heatmap").checked;
    if (key.hidden) {
        by("probe").hidden = true;
        return;
    }
    const spacing = by("heat-step").value === "custom" ? by("heat-spacing").value : by("heat-step").value;
    const input = {...coverageInput(s), bounds_m: [...world(0, height), ...world(width, 0)],
        spacing_m: Number(spacing), height_m: Number(by("heat-height").value),
        preview: !!(drag || pan || obstacleDrag)};
    requestCoverage(heat, input, input.preview ? 25 : 120);
    if (heat.key !== heat.ready || heat.error) {
        key.textContent = heat.error || "Calculating coverage…";
        by("probe").hidden = true;
        if (heat.error || !heat.data) return;
        if (!raster && input.preview) raster = renderCoverage(heat.data);
    } else if (!raster || !key.querySelector("strong")) {
        raster = renderCoverage(heat.data);
    }
    if (!raster) return;
    const [x, y, right, top] = heat.data.bounds;
    ctx.save();
    ctx.imageSmoothingEnabled = !["cell", "los"].includes(by("heat-mode").value);
    ctx.globalAlpha = Number(by("heat-opacity").value) / 100 * (heat.key === heat.ready ? 1 : .5);
    ctx.drawImage(raster, frame.x + x * frame.scale, frame.y - top * frame.scale,
        (right - x) * frame.scale, (top - y) * frame.scale);
    ctx.restore();
}
function probeCoverage(x, y) {
    const box = by("probe");
    box.hidden = true;
    if (by("heat-key").hidden || heat.key !== heat.ready || !raster || drag || pan || tool !== "select") return;
    const {values, nx, ny} = heat.data;
    const i = Math.floor(x / map.clientWidth * nx) + Math.floor(y / map.clientHeight * ny) * nx;
    if (i < 0 || i >= nx * ny) return;
    const mode = by("heat-mode").value;
    const value = key => values[key][i] == null ? "—" : `${numberLabel(values[key][i])} ${heatModes[key][1]}`;
    const id = sourceIds[values.cell[i]];
    const extra = ["power", "los", "cell", "path_loss"].includes(mode) ? "" : `\n${heatModes[mode][0]}: ${value(mode)}`;
    box.textContent = `${id} · ${values.los[i] ? "Clear" : "Obstructed"} · ${by("heat-height").value} m high\n` +
        `Power: ${value("power")}\nPath loss: ${value("path_loss")}\nDirect: ${value("direct")}\nReflected: ${value("reflected")}${extra}`;
    box.hidden = false;
    box.style.left = `${Math.max(0, x + box.offsetWidth + 16 > map.clientWidth ? x - box.offsetWidth - 16 : x + 16)}px`;
    box.style.top = `${Math.max(0, Math.min(y + 12, map.clientHeight - box.offsetHeight - 8))}px`;
}
function drawRays(ctx, s, xy, position) {
    const panel = by("path-details");
    const ue = run ? s.ues.find(u => u.id === by("device").value) : s.ues.includes(selected) && selected;
    panel.hidden = !by("show-rays").checked;
    if (panel.hidden) return;
    if (!ue) {
        panel.textContent = "Select a UE to see signal paths";
        return;
    }
    const step = s.channel.interval_ns || 100000000;
    const t = clock === s.duration_ns / 1e9 ? clock : Math.floor(clock * 1e9 / step) * step / 1e9;
    requestCoverage(rays, {...coverageInput(s), point_m: position(ue, t)}, 15);
    if (rays.ready !== rays.key) {
        panel.textContent = rays.error || "Calculating paths…";
        return;
    }
    const link = rays.data;
    ctx.save();
    ctx.lineWidth = 2.5;
    for (const path of link.paths) {
        ctx.strokeStyle = rayColors[path.kind];
        ctx.setLineDash(path.kind === "blocked" ? [6, 4] : []);
        ctx.beginPath();
        for (const point of path.points_m) ctx.lineTo(...xy(point));
        ctx.stroke();
    }
    ctx.restore();
    const fmt = v => v == null ? "—" : numberLabel(v);
    panel.textContent = `${sourceIds[link.cell]} → ${ue.id} · ${link.paths[0].kind} · ${link.count} reflected\n` +
        `Estimated power ${fmt(link.power)} dBm at ${t.toFixed(3)} s\n` +
        `Gain ${fmt(link.path_loss == null ? null : -link.path_loss)} dB · Direct ${fmt(link.direct_gain_db)} dB\n` +
        `Penetration ${fmt(link.loss_db)} dB · Reflected ${fmt(link.reflected)} dBm`;
}
