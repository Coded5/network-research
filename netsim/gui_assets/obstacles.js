let obstacleMaterials = {}, obstacleDraft = null, obstacleDrag = null, obstacleVertices = null;
const obstacleIcons = {
    rectangle: "M4 5h16v14H4z",
    circle: "M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0",
    ellipse: "M3 12a9 6 0 1 0 18 0 9 6 0 1 0-18 0",
    wall: "M4 7h16M4 17h16M7 7v10m5-10v10m5-10v10",
    polygon: "m12 3 9 7-4 11H6L3 10z",
    polyline: "m3 18 6-12 5 9 7-10",
};
const obstacleShapes = Object.keys(obstacleIcons);
function initObstacles(materials) {
    obstacleMaterials = materials;
    Object.assign(icons, obstacleIcons);
    const toggle = element("button", "Obstacles", by("obstacle-tools"));
    toggle.className = "obstacle-toggle";
    icon(toggle, "layout");
    const picker = element("div", "", document.body);
    picker.className = "obstacle-picker";
    picker.popover = "auto";
    toggle.popoverTargetElement = picker;
    obstacleShapes.forEach(shape => {
        const button = element("button", metricTitle(shape), picker);
        button.dataset.obstacleTool = shape;
        icon(button, shape);
        button.onclick = () => setTool(shape);
    });
    picker.addEventListener("beforetoggle", () => {
        const rect = toggle.getBoundingClientRect();
        picker.style.left = `${Math.min(innerWidth - 180, rect.right + 5)}px`;
        picker.style.top = `${Math.max(0, Math.min(innerHeight - 195, rect.top))}px`;
    });
}
function obstacleToolChanged(next) {
    obstacleDraft = null;
    obstacleVertices = null;
    const picker = document.querySelector(".obstacle-picker");
    if (picker?.matches(":popover-open")) picker.hidePopover();
    by("obstacle-tools").firstChild?.setAttribute("aria-pressed", obstacleShapes.includes(next));
    document.querySelectorAll("[data-obstacle-tool]").forEach(b =>
        b.setAttribute("aria-pressed", b.dataset.obstacleTool === next));
    if (page === "builder" && obstacleShapes.includes(next)) {
        by("hint").textContent = ["polygon", "polyline"].includes(next)
            ? `Click vertices; double-click or Enter to finish ${next}  ·  Esc to cancel`
            : next === "circle" ? "Click center, drag to set radius  ·  Esc to cancel"
                : `Click and drag to draw ${next}  ·  Esc to cancel`;
    }
}
function obstacleBounds(o) {
    const [x, y] = o.center_m, a = (o.rotation_deg || 0) * Math.PI / 180;
    const rotate = (u, v) => [x + u * Math.cos(a) - v * Math.sin(a), y + u * Math.sin(a) + v * Math.cos(a)];
    if (o.points_m) return o.points_m.map(p => rotate(...p));
    const rx = o.shape === "circle" ? o.radius_m : o.width_m / 2;
    const ry = o.shape === "circle" ? o.radius_m : o.depth_m / 2;
    if (o.shape === "circle" || o.shape === "ellipse") {
        return Array.from({length: 32}, (_, i) =>
            rotate(rx * Math.cos(i * Math.PI / 16), ry * Math.sin(i * Math.PI / 16)));
    }
    return [[-rx,-ry],[rx,-ry],[rx,ry],[-rx,ry]].map(p => rotate(...p));
}
function obstacleId(shape) {
    const ids = new Set([...draft.cells, ...draft.ues, ...draft.obstacles].map(o => o.id));
    let i = 1;
    while (ids.has(`${shape}-${i}`)) i++;
    return `${shape}-${i}`;
}
function obstacleCreate(shape, center, width, depth, points) {
    const round = n => +n.toFixed(3);
    center = center.map(round);
    width = round(width);
    depth = round(depth);
    const o = {id: obstacleId(shape), shape, center_m: center, rotation_deg: 0, height_m: 4,
        material: "concrete", ...obstacleMaterials.concrete};
    if (shape === "circle") o.radius_m = Math.max(.1, Math.max(width, depth) / 2);
    else if (shape === "ellipse" || shape === "rectangle") Object.assign(o, {width_m: Math.max(.1,width), depth_m: Math.max(.1,depth)});
    else {
        o.thickness_m = .2;
        o.points_m = points ? points.map(p => p.map(round)) : [[-width / 2, 0], [width / 2, 0]];
    }
    const priorChannel = draft.channel?.type;
    draft.obstacles.push(o); selected = o;
    if (["builtin", "friis"].includes(priorChannel)) {
        if (availableMetrics().every(key => draft.metrics.includes(key))) draft.metrics = [...metricNames];
        draft.channel = autoChannel("obstacle");
    }
    checkpoint();
    if (!priorChannel || priorChannel === "builtin" || priorChannel === "friis")
        by("notice").textContent = "Obstacle channel enabled.";
    renderEditor(); draw();
}
function drawObstacles(ctx, scenario, xy, scale) {
    for (const o of scenario.obstacles || []) {
        obstaclePath(ctx, o, xy, scale);
        const color = obstacleColor(o.material);
        ctx.save();
        ctx.strokeStyle = selected === o ? "#79b6ff" : color;
        ctx.fillStyle = `${color}33`;
        ctx.lineWidth = ["wall", "polyline"].includes(o.shape) ? Math.max(3, o.thickness_m * scale) : 2;
        if (o.shape !== "wall" && o.shape !== "polyline") ctx.fill();
        ctx.stroke();
        if (selected === o && o.width_m != null && o.depth_m != null) {
            const center = xy([...o.center_m, 0]);
            ctx.translate(center[0], center[1]);
            ctx.rotate(-(o.rotation_deg || 0) * Math.PI / 180);
            ctx.setLineDash([4, 3]);
            ctx.strokeRect(-o.width_m * scale / 2 - 5, -o.depth_m * scale / 2 - 5,
                o.width_m * scale + 10, o.depth_m * scale + 10);
        }
        ctx.restore();
    }
    if (obstacleDraft || obstacleVertices)
        drawObstaclePreview(ctx, obstacleDraft || {
            shape: obstacleVertices.shape,
            start: obstacleVertices.points[0],
            end: obstacleVertices.cursor,
        }, obstacleVertices, xy, scale);
}
function obstaclePath(ctx, o, xy, scale) {
    const center = xy([...o.center_m, 0]);
    ctx.save();
    ctx.translate(center[0], center[1]);
    ctx.rotate(-(o.rotation_deg || 0) * Math.PI / 180);
    ctx.beginPath();
    if (o.shape === "circle" || o.shape === "ellipse") {
        ctx.ellipse(0, 0, (o.shape === "circle" ? o.radius_m : o.width_m / 2) * scale,
            (o.shape === "circle" ? o.radius_m : o.depth_m / 2) * scale, 0, 0, Math.PI * 2);
    } else if (o.points_m?.length) {
        ctx.moveTo(o.points_m[0][0] * scale, -o.points_m[0][1] * scale);
        o.points_m.slice(1).forEach(p => ctx.lineTo(p[0] * scale, -p[1] * scale));
        if (o.shape === "polygon") ctx.closePath();
    } else {
        ctx.rect(-o.width_m * scale / 2, -o.depth_m * scale / 2,
            o.width_m * scale, o.depth_m * scale);
    }
    ctx.restore();
}
function obstacleColor(material) {
    const color = obstacleMaterials[material]?.color;
    if (typeof color === "string" && /^#[0-9a-f]{6}$/i.test(color)) return color;
    const colors = ["#d49a68", "#9b8bd4", "#70b9a5", "#d17d8c", "#b3a86b", "#78a9d1"];
    return colors[Math.max(0, Object.keys(obstacleMaterials).indexOf(material)) % colors.length];
}
function obstacleFinishVertices() {
    const vertices = obstacleVertices;
    if (!vertices) return;
    const distinct = vertices.points.filter((p, i, all) =>
        all.findIndex(q => q[0] === p[0] && q[1] === p[1]) === i);
    if (distinct.length < (vertices.shape === "polygon" ? 3 : 2)) return;
    const center = distinct.reduce((sum, p) => [sum[0] + p[0] / distinct.length,
        sum[1] + p[1] / distinct.length], [0, 0]);
    obstacleVertices = null;
    obstacleCreate(vertices.shape, center, 1, 1,
        distinct.map(p => [p[0] - center[0], p[1] - center[1]]));
}
function drawObstaclePreview(ctx, draftObstacle, vertices, xy, scale) {
    const {shape, start, end} = draftObstacle;
    const points = vertices?.points || [];
    const color = "#79b6ff";
    ctx.save();
    ctx.strokeStyle = color;
    ctx.fillStyle = `${color}22`;
    ctx.lineWidth = shape === "wall" || shape === "polyline" ? Math.max(2, .2 * scale) : 1.5;
    if (points.length) {
        const first = xy([...points[0], 0]);
        ctx.beginPath();
        ctx.moveTo(first[0], first[1]);
        points.slice(1).forEach(p => { const q = xy([...p, 0]); ctx.lineTo(q[0], q[1]); });
        if (end) { const q = xy([...end, 0]); ctx.lineTo(q[0], q[1]); }
        ctx.stroke();
    } else {
        const center = shape === "circle" ? start : [(start[0] + end[0]) / 2, (start[1] + end[1]) / 2];
        const pixel = xy([...center, 0]);
        const rx = Math.abs(end[0] - start[0]) * scale / (shape === "circle" ? 1 : 2);
        const ry = Math.abs(end[1] - start[1]) * scale / (shape === "circle" ? 1 : 2);
        ctx.beginPath();
        if (shape === "circle") {
            const radius = Math.hypot(end[0] - start[0], end[1] - start[1]) * scale;
            ctx.arc(pixel[0], pixel[1], radius, 0, Math.PI * 2);
        } else if (shape === "ellipse") ctx.ellipse(...pixel, rx, ry, 0, 0, 2 * Math.PI);
        else if (shape === "wall") { ctx.moveTo(...xy(start)); ctx.lineTo(...xy(end)); }
        else ctx.rect(pixel[0] - rx, pixel[1] - ry, rx * 2, ry * 2);
        if (shape !== "wall" && shape !== "polyline") ctx.fill();
        ctx.stroke();
    }
    ctx.restore();
}
function obstacleHit(x, y) {
    if (!by("show-obstacles").checked) return;
    const ctx = map.getContext("2d");
    const ratio = devicePixelRatio || 1;
    return [...(draft.obstacles || [])].reverse().find(o => {
        obstaclePath(ctx, o, p => [frame.x + p[0] * frame.scale, frame.y - p[1] * frame.scale], frame.scale);
        ctx.lineWidth = Math.max(8, (o.thickness_m || 0) * frame.scale + 6);
        const hit = (!["wall", "polyline"].includes(o.shape) && ctx.isPointInPath(x * ratio, y * ratio)) ||
            ctx.isPointInStroke(x * ratio, y * ratio);
        ctx.beginPath();
        return hit;
    });
}
function obstacleDown(event, x, y, nodeHit) {
    if (page !== "builder" || event.button !== 0) return false;
    if (obstacleShapes.includes(tool)) {
        by("show-obstacles").checked = true;
        const p = world(x, y);
        if (tool === "polygon" || tool === "polyline") {
            if (!obstacleVertices || obstacleVertices.shape !== tool) {
                obstacleVertices = {shape: tool, points: [p]};
            } else {
                const last = obstacleVertices.points.at(-1);
                const minPoints = tool === "polygon" ? 3 : 2;
                if (Math.hypot((p[0] - last[0]) * frame.scale, (p[1] - last[1]) * frame.scale) < 5 &&
                    obstacleVertices.points.length >= minPoints) {
                    obstacleFinishVertices();
                    setTool("select");
                } else obstacleVertices.points.push(p);
            }
            draw();
        } else {
            obstacleDraft = {shape: tool, start: p, end: p};
            obstacleDrag = {create: true};
            map.setPointerCapture(event.pointerId);
        }
        return true;
    }
    if (tool !== "select" || nodeHit) return false;
    const hit = obstacleHit(x, y);
    if (!hit) return false;
    selected = hit;
    obstacleDrag = {move: hit, last: world(x, y)};
    map.setPointerCapture(event.pointerId);
    renderEditor(); draw();
    return true;
}
function obstacleMove(event, x, y) {
    const p = world(x, y);
    if (!obstacleDrag && obstacleVertices) {
        obstacleVertices.cursor = p;
        draw();
        return true;
    }
    if (!obstacleDrag) return false;
    if (obstacleDrag.create) obstacleDraft.end = p;
    else {
        const o = obstacleDrag.move;
        o.center_m = o.center_m.map((v, i) => v + p[i] - obstacleDrag.last[i]);
        obstacleDrag.last = p;
    }
    draw();
    return true;
}
function obstacleUp() {
    if (!obstacleDrag) return false;
    if (obstacleDrag.create && obstacleDraft?.end) {
        const {start: a, end: b, shape} = obstacleDraft;
        const center = shape === "circle" ? a : [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        const dx = b[0] - a[0], dy = b[1] - a[1];
        if (Math.hypot(dx, dy) * frame.scale < 3) obstacleCreate(shape, center, 10, 5);
        else if (shape === "wall") obstacleCreate(shape, center, 0, 0, [[-dx/2, -dy/2], [dx/2, dy/2]]);
        else if (shape === "circle") obstacleCreate(shape, center, 2 * Math.hypot(dx, dy), 0);
        else obstacleCreate(shape, center, Math.abs(dx), Math.abs(dy));
        setTool("select");
    } else if (obstacleDrag.move) {
        const o = obstacleDrag.move;
        o.center_m = o.center_m.map(n => +n.toFixed(3));
        checkpoint(); renderEditor();
    }
    obstacleDrag = obstacleDraft = null;
    draw();
    return true;
}
function obstacleKey(event) {
    if (event.key === "Escape" && obstacleDraft) {
        obstacleDrag = null;
        setTool("select"); draw();
        return true;
    }
    if (event.key === "Enter" && obstacleVertices) {
        obstacleFinishVertices();
        if (!obstacleVertices) setTool("select");
        draw();
        return true;
    }
    return false;
}
function removeObstacle() {
    draft.obstacles.splice(draft.obstacles.indexOf(selected), 1);
    selected = null;
    checkpoint(); renderEditor(); draw();
}
function renderObstacleObjects(root, query) {
    const list = draft.obstacles.filter(o => o.id.toLowerCase().includes(query) || o.shape.includes(query));
    if (!list.length) return;
    const group = section(root, `Obstacles (${list.length})`, true);
    for (const o of list) {
        const button = element("button", o.id, group);
        icon(button, o.shape);
        button.setAttribute("aria-pressed", o === selected);
        button.onclick = () => { selected = o; setTool("select"); renderEditor(); draw(); };
    }
}
function renderObstacleFields(group) {
    const o = selected;
    if (!draft.obstacles.includes(o)) return false;
    const name = field(group, `${metricTitle(o.shape)} ID`, {id: o.id}, "id", null, () => {});
    name.onchange = () => {
        if (!/^[a-zA-Z][a-zA-Z0-9_-]{0,63}$/.test(name.value) ||
            [...draft.cells, ...draft.ues, ...draft.obstacles].some(n => n !== o && n.id === name.value)) {
            name.value = o.id;
            by("notice").textContent = "Choose a valid, unique obstacle ID.";
            return;
        }
        o.id = name.value;
        renderObjects();
    };
    const mat = field(group, "Material", o, "material", Object.keys(obstacleMaterials), () => {
        if (o.material !== "custom") Object.assign(o, obstacleMaterials[o.material]);
        renderEditor(); draw();
    });
    const sliders = {};
    function updateFractions() {
        for (const [key, {input, output}] of Object.entries(sliders)) {
            input.value = Math.round(100 * o[key]);
            output.value = input.value + "%";
        }
        transmission.value = `${Math.round(100 * (1 - o.reflectivity - o.absorption))}%`;
    }
    for (const key of ["reflectivity", "absorption"]) {
        const label = element("label", metricTitle(key), group);
        const input = element("input", "", label);
        input.type = "range";
        sliders[key] = {input, output: element("output", "", label)};
        input.oninput = () => {
            o.material = mat.value = "custom";
            const other = key === "reflectivity" ? "absorption" : "reflectivity";
            o[key] = Number(input.value) / 100;
            o[other] = Math.min(o[other], (100 - Number(input.value)) / 100);
            updateFractions(); draw();
        };
    }
    const transmission = element("output", "", element("label", "Transmission", group));
    updateFractions();
    function coordinates(parent, pair) {
        const row = element("div", "", parent);
        row.className = "coordinates pair";
        for (const [i, axis] of ["X", "Y"].entries()) field(row, axis, pair, i);
    }
    element("span", "Center (m)", group);
    coordinates(group, o.center_m);
    for (const key of ["height_m", "width_m", "depth_m", "radius_m", "thickness_m"]) {
        if (o[key] == null || (key === "thickness_m" && o.shape === "polygon")) continue;
        const input = field(group, metricTitle(key.split("_")[0]) + " (m)", o, key, null, () => {
            o[key] = Math.max(.001, o[key]);
            draw();
        });
        input.min = .001;
        input.onchange = () => { input.value = o[key]; };
    }
    field(group, "Rotation (°)", o, "rotation_deg");
    if (o.points_m) {
        const vertices = section(group, "Vertices from center (m)");
        for (const p of o.points_m) coordinates(vertices, p);
    }
    element("button", "Duplicate", group).onclick = () => {
        const copy = structuredClone(o);
        copy.id = obstacleId(o.shape);
        copy.center_m = o.center_m.map(v => v + 2);
        draft.obstacles.push(copy);
        selected = copy;
        checkpoint(); renderEditor(); draw();
    };
    return true;
}
