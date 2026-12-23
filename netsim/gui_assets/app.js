const by = id => document.getElementById(id);
const map = by("map");
const CELL_STYLES = {
    macro: {color: "#63e6be", shape: "triangle", size: 9},
    micro: {color: "#74c0fc", shape: "square", size: 7},
    pico: {color: "#d4a0ff", shape: "diamond", size: 6.5},
    femto: {color: "#ef93b2", shape: "ring", size: 5.5},
    default: {color: "#5edbca"},
};
const icons = {
    radio: "M9 12a3 3 0 1 0 6 0 3 3 0 1 0-6 0M7 7q-4 5 0 10M17 7q4 5 0 10M4 4q-6 8 0 16M20 4q6 8 0 16",
    layers: "M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
    settings: "M3 6h3m4 0h11M3 12h11m4 0h3M3 18h5m4 0h9M6 4h4v4H6zM14 10h4v4h-4zM8 16h4v4H8z",
    traffic: "M3 7h17l-4-4m4 14H3l4 4",
    chart: "M3 3v18h18M8 16v-5m5 5V5m5 11V8",
    check: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12l3 3 7-7",
    play: "M6 4v16l14-8z",
    begin: "M5 5v14M19 5 8 12l11 7z", end: "M19 5v14M5 5l11 7-11 7z",
    previous: "M15 5l-7 7 7 7", next: "M9 5l7 7-7 7",
    import: "M3 14v6h18v-6M12 3v12l5-5m-5 5-5-5",
    export: "M3 14v6h18v-6M12 15V3l5 5m-5-5L7 8",
    undo: "M9 4 3 10l6 6M3 10h11q7 0 7 9",
    redo: "M15 4l6 6-6 6m6-6H10q-7 0-7 9",
    layout: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    panel: "M2 4h20v16H2zM15 4v16",
    select: "M4 3l16 8-7 2-3 8z",
    pan: "M7 12V6a1.5 1.5 0 0 1 3 0v5-7a1.5 1.5 0 0 1 3 0v7-6a1.5 1.5 0 0 1 3 0v7-4a1.5 1.5 0 0 1 3 0v7q0 7-7 7-4 0-6-4l-4-6q0-3 3-2l2 3",
    macro: "M8 21l4-13 4 13M10 16h4M9 5q-3 3 0 6M15 5q3 3 0 6M6 2q-6 6 0 12M18 2q6 6 0 12M6 21h12",
    micro: "M12 9v12M8 21h8M9 5q-4 4 0 8M15 5q4 4 0 8M6 2q-6 7 0 14M18 2q6 7 0 14",
    pico: "M12 10v10M7 20h10M8 6q-4 4 0 8M16 6q4 4 0 8M10 10a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
    femto: "M3 14h18v6H3zM7 17h1m3 0h1M9 10q3-3 6 0M6 7q6-6 12 0",
    ue: "M8 2h8q2 0 2 2v16q0 2-2 2H8q-2 0-2-2V4q0-2 2-2M11 18h2",
    trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
    minus: "M5 12h14", plus: "M5 12h14M12 5v14", close: "M5 5l14 14M19 5 5 19",
    fit: "M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",
};
function icon(node, name = node.dataset.icon) {
    node.dataset.icon = name;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", icons[name]);
    svg.append(path);
    node.prepend(svg);
}
document.querySelectorAll("[data-icon]").forEach(node => icon(node));
let draft, metricNames, interferenceModels, interferenceDefaults, trafficOptions, cellClasses = {}, templates = [];
let activeTemplate = "", templateParams = {};
let selected, frame, drag, run, clock = 0;
let playing = false, last = 0, generation = 0;
let page = "builder", tool = "select", category = "General", activeGroup = 0;
let zoom = 1, pan, space = false;
let offset = [0, 0], fitBounds;
const revisions = [];
let revision = -1;

function checkpoint() {
    const json = JSON.stringify(draft);
    if (json === revisions[revision]) return;
    revisions.splice(revision + 1);
    revisions.push(json);
    by("notice").textContent = "";
    if (revisions.length > 50) revisions.shift();
    revision = revisions.length - 1;
    by("undo").disabled = !revision;
    by("redo").disabled = true;
}
function restore(delta) {
    if (!revisions[revision + delta]) return;
    revision += delta;
    draft = JSON.parse(revisions[revision]);
    selected = [...draft.cells, ...draft.ues, ...draft.obstacles].find(node => node.id === selected?.id);
    by("undo").disabled = !revision;
    by("redo").disabled = revision === revisions.length - 1;
    renderEditor(); fit();
}
function workspace(next) {
    generation++;
    stop(); run = null; clock = 0;
    page = next;
    const builder = page === "builder", results = page === "results";
    for (const button of document.querySelectorAll("[data-page]")) {
        if (button.dataset.page === page) button.setAttribute("aria-current", "page");
        else button.removeAttribute("aria-current");
    }
    for (const id of ["palette", "editor", "templates", "toggle-panel"]) by(id).hidden = !builder;
    by("stage").hidden = !builder && !results;
    by("settings").hidden = page !== "settings";
    by("traffic").hidden = page !== "traffic";
    by("run-bar").hidden = !results;
    resetPlayback();
    by("commands").hidden = by("launch").hidden = results;
    by("result").hidden = by("playback").hidden = true;
    by("empty").hidden = false;
    by("notice").textContent = by("cursor").textContent = "";
    setTool("select");
    renderEditor(); fit();
}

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
function field(parent, title, object, key, choices, redraw = draw, scale = 1) {
    const label = element("label", title, parent);
    const input = element(choices ? "select" : "input", "", label);
    if (choices) options(input, choices, object[key]);
    else {
        input.type = typeof object[key] === "number" ? "number" : "text";
        input.step = "any";
        input.value = input.type === "number" ? object[key] / scale : object[key] ?? "";
    }
    const update = () => {
        if (input.type === "number" && !input.value && input.required) return;
        const value = input.valueAsNumber * scale;
        object[key] = input.type === "number" ? (scale > 1 ? Math.round(value) : value) : input.value;
        redraw();
    };
    if (choices) input.addEventListener("change", update);
    else {
        if (input.type === "number") {
            input.required = true;
            input.addEventListener("change", () => {
                if (!input.value && input.required) input.value = object[key] / scale;
            });
        }
        input.oninput = update;
    }
    return input;
}
// Traffic groups name their UEs in ue_ids once the traffic page has been used. Older scenarios have groups
// that claim UEs in list order, which membership() turns into the same lists.
function membership(groups, ues) {
    if (groups.every(group => group.ue_ids)) return groups.map(group => group.ue_ids);
    let first = 0;
    return groups.map(group => ues.slice(first, first += group.ue_count).map(ue => ue.id));
}
function nameMembers(groups, ues) {
    membership(groups, ues).forEach((ids, i) => { groups[i].ue_ids = [...ids]; groups[i].ue_count = ids.length; });
}
function groupLookup(groups, ues) {
    const lookup = new Map();
    membership(groups, ues).forEach((ids, i) => ids.forEach(id => lookup.set(id, groups[i])));
    return lookup;
}
// Move UEs into target. Groups left without UEs are removed.
function moveUes(groups, ids, target) {
    const moving = new Set(ids);
    for (const group of groups) {
        group.ue_ids = group.ue_ids.filter(id => !moving.has(id));
        group.ue_count = group.ue_ids.length;
    }
    target.ue_ids.push(...ids);
    target.ue_count = target.ue_ids.length;
    for (let i = groups.length - 1; i >= 0; i--) if (!groups[i].ue_count) groups.splice(i, 1);
}
let ueFilter = "", dropCommit, requirementsOpen;
const SIZE_KINDS = ["fixed", "uniform", "normal"];
// Defaults for the required fields of each burst arrival (a preset-like starting point).
const ARRIVAL_DEFAULTS = {frame: {frame_rate_hz: 30, frame_bytes: 20000},
    on_off: {on_mean_s: 1, off_mean_s: 1.35, interval_s: .02}, file_session: {file_bytes: 500000, reading_mean_s: 1}};
// A preset named like a basic profile (mMTC) gets its source in the name.
const allPresets = () => ({...trafficOptions.profiles, ...Object.fromEntries(Object.entries(trafficOptions.presets)
    .map(([name, preset]) => [name in trafficOptions.profiles ? `${name} · M.2412 (${preset.payload_bytes} B)` : name, preset]))});
// Drop every field that depends on the arrival (the backend rejects the ones that do not apply).
function clearArrivalFields(group) {
    for (const key of Object.values(trafficOptions.arrival_fields).flat()) delete group[key];
    delete group.interval_s;
}
// The preset a group still matches, or "" once it has been edited.
const profileOf = group => Object.entries(allPresets()).find(([, preset]) =>
    !group.size && Object.entries(preset).every(([key, value]) => group[key] === value) &&
    [...Object.values(trafficOptions.arrival_fields).flat(), "interval_s", "deadline_s"]
        .every(key => key in preset || !(key in group)))?.[0] ?? "";
// Mean offered bit rate of one UE of the group, or NaN when it cannot be stated.
function offeredRate(item) {
    const bits = 8 * item.payload_bytes;
    switch (item.arrival) {
    case "full_buffer": return 8 * draft.carrier.bandwidth_hz;
    case "frame": return item.frame_rate_hz * item.frame_bytes * 8;
    case "on_off": return item.on_mean_s / (item.on_mean_s + item.off_mean_s) * bits / item.interval_s;
    case "file_session": {
        const burst = Math.ceil(item.file_bytes / item.payload_bytes) * (item.packet_spacing_s ?? 1e-6);
        return item.file_bytes * 8 / (burst + item.reading_mean_s);
    }
    default: return bits / (trafficOptions.interval_arrivals.includes(item.arrival) ? item.interval_s : item.stop_s - item.start_s);
    }
}
function renderTraffic(panel) {
    panel.replaceChildren();
    element("h2", "Traffic profiles", panel);
    const refresh = () => { checkpoint(); renderEditor(); };
    // Without groups the scenario has one periodic downlink profile for every UE. Edit it as an implicit
    // group, which joins the scenario only once something changes, so looking never alters the scenario.
    const implicit = !draft.traffic_groups;
    const t = draft.traffic;
    const groups = draft.traffic_groups ?? [{name: "default", ue_count: draft.ues.length, direction: "downlink",
        payload_bytes: t.packet_bytes, arrival: "periodic", interval_s: t.interval_ns / 1e9,
        start_s: t.start_ns / 1e9, stop_s: t.stop_ns / 1e9}];
    let note;
    const commit = () => { draft.traffic_groups ??= groups; note?.remove(); };
    // The panel element is reused, so drop the previous render's listeners before adding this one's.
    dropCommit?.();
    for (const type of ["input", "change"]) panel.addEventListener(type, commit, {capture: true});
    dropCommit = () => { for (const type of ["input", "change"]) panel.removeEventListener(type, commit, {capture: true}); };
    if (implicit) note = element("p", `Every UE (${draft.ues.length}) currently shares this one profile. ` +
        "Change anything here, or add a group, to turn it into traffic groups. Each UE then starts at a random offset within one interval.", panel);
    nameMembers(groups, draft.ues);
    activeGroup = Math.min(activeGroup, groups.length - 1);
    const status = element("p", "", panel);
    const table = element("table", "", panel);
    const head = element("tr", "", table);
    for (const text of ["Group", "UEs", "Direction", "Arrival", "Payload", "Mean offered load"])
        element("th", text, head);
    const body = element("tbody", "", table);
    const box = element("fieldset", "", panel);
    const group = groups[activeGroup];
    const title = element("legend", group.name, box);
    let typeSelect;
    function summarize() {
        title.textContent = group.name;
        body.replaceChildren();
        if (typeSelect) typeSelect.value = profileOf(group);
        groups.forEach((item, index) => {
            const row = element("tr", "", body);
            const button = element("button", item.name || "Unnamed", element("td", "", row));
            button.setAttribute("aria-pressed", index === activeGroup);
            button.dataset.g = index % 6;
            button.onclick = () => { activeGroup = index; renderEditor(); };
            const rate = offeredRate(item);
            const load = rate * item.ue_count * (item.direction === "both" ? 2 : 1);
            const offered = Number.isFinite(load) && load > 0 ? `${(load / 1000).toLocaleString()} kbit/s` : "—";
            const size = item.size ? `${item.payload_bytes} B mean` : `${item.payload_bytes} B`;
            for (const text of [item.ue_count, item.direction, item.arrival, size, offered])
                element("td", text, row);
        });
        const assigned = groups.reduce((sum, item) => sum + item.ue_count, 0), idle = draft.ues.length - assigned;
        status.textContent = `${assigned} of ${draft.ues.length} UEs send traffic in ${groups.length} group${groups.length === 1 ? "" : "s"}.` +
            (idle ? ` ${idle} UE${idle === 1 ? " has" : "s have"} no traffic.` : "");
    }
    summarize();
    field(box, "Name", group, "name", null, summarize);
    const type = {name: profileOf(group)};
    typeSelect = field(box, "Traffic type", type, "name", ["", ...Object.keys(allPresets())], () => {
        if (!type.name) return;
        for (const key of ["deadline_s", "size", "target"]) delete group[key];
        clearArrivalFields(group);
        Object.assign(group, structuredClone(allPresets()[type.name]));
        refresh();
    });
    typeSelect.options[0].text = "Custom";
    const basic = Object.keys(trafficOptions.profiles);
    for (const [label, test] of [["Basic", n => basic.includes(n)], ["Standards presets", n => !basic.includes(n)]]) {
        const optgroup = element("optgroup", "", typeSelect);
        optgroup.label = label;
        for (const option of [...typeSelect.options].slice(1)) if (test(option.value)) optgroup.append(option);
    }
    typeSelect.value = type.name;
    field(box, "Direction", group, "direction", trafficOptions.directions, summarize);
    const arrivals = field(box, "Arrivals", group, "arrival", trafficOptions.arrivals, () => {
        clearArrivalFields(group);
        if (trafficOptions.interval_arrivals.includes(group.arrival)) group.interval_s = .02;
        Object.assign(group, ARRIVAL_DEFAULTS[group.arrival]);
        refresh();
    });
    const kinds = [["Basic", ["periodic", "poisson"]], ["Bursty", ["frame", "on_off", "file_session"]],
        ["Special", ["uniform", "beta", "full_buffer"]]];
    for (const [label, names] of kinds) {
        const optgroup = element("optgroup", "", arrivals);
        optgroup.label = label;
        for (const option of [...arrivals.options].filter(o => names.includes(o.value))) optgroup.append(option);
    }
    arrivals.value = group.arrival;
    const ms = .001;
    if (trafficOptions.interval_arrivals.includes(group.arrival))
        field(box, "Mean interval (ms)", group, "interval_s", null, summarize, ms);
    if (group.arrival === "frame") {
        field(box, "Frame rate (Hz)", group, "frame_rate_hz", null, summarize);
        field(box, "Mean frame size (bytes)", group, "frame_bytes", null, summarize);
    } else if (group.arrival === "on_off") {
        field(box, "Mean talk period (ms)", group, "on_mean_s", null, summarize, ms);
        field(box, "Mean silence (ms)", group, "off_mean_s", null, summarize, ms);
        field(box, "Packet interval while talking (ms)", group, "interval_s", null, summarize, ms);
        const process = {value: group.packet_process ?? "periodic"};
        field(box, "Packet process", process, "value", ["periodic", "poisson"], () => {
            if (process.value === "periodic") delete group.packet_process; else group.packet_process = process.value;
        });
    } else if (group.arrival === "file_session") {
        field(box, "File size (bytes)", group, "file_bytes", null, summarize);
        field(box, "Mean reading time (ms)", group, "reading_mean_s", null, summarize, ms);
    }
    const kind = {value: group.size?.distribution ?? "fixed"};
    field(box, "Packet size", kind, "value", SIZE_KINDS, () => {
        const mean = group.payload_bytes;
        if (kind.value === "fixed") delete group.size;
        else group.size = {distribution: kind.value, min_bytes: Math.max(1, Math.round(mean * .5)),
            max_bytes: Math.min(65507, Math.round(mean * 1.5)),
            ...(kind.value === "normal" ? {stddev_bytes: Math.max(1, Math.round(mean * .105))} : {})};
        refresh();
    });
    field(box, kind.value === "fixed" ? "Payload (bytes)" : "Mean payload (bytes)", group, "payload_bytes", null, summarize);
    if (group.size) {
        field(box, "Smallest packet (bytes)", group.size, "min_bytes", null, summarize);
        field(box, "Largest packet (bytes)", group.size, "max_bytes", null, summarize);
        if (group.size.distribution === "normal")
            field(box, "Standard deviation (bytes)", group.size, "stddev_bytes", null, summarize);
    }
    const advanced = {frame: [["Frame size SD (ratio)", "frame_size_stddev_ratio", .105, 1], ["Smallest frame (ratio)", "frame_size_min_ratio", .5, 1],
        ["Largest frame (ratio)", "frame_size_max_ratio", 1.5, 1], ["Jitter SD (ms)", "jitter_stddev_s", .002, ms],
        ["Jitter bound (ms, 0 = off)", "jitter_bound_s", .004, ms], ["Packet spacing (ms)", "packet_spacing_s", 1e-6, ms]],
        file_session: [["Packet spacing (ms)", "packet_spacing_s", 1e-6, ms]]}[group.arrival];
    // Timing is rarely changed (the default is the whole run), so it lives under Advanced with the tuning fields.
    const details = element("details", "", box);
    element("summary", "Advanced (timing and tuning)", details);
    for (const [title, key, fallback, scale] of advanced ?? []) {
        // Show the default without storing it; only an edit writes the key.
        const view = {[key]: group[key] ?? fallback};
        field(details, title, view, key, null, () => { group[key] = view[key]; summarize(); }, scale);
    }
    field(details, "Start (s)", group, "start_s", null, summarize);
    field(details, "Stop (s)", group, "stop_s", null, summarize);
    // Deadline and pass/fail requirements are optional and share one collapsed block, open when already used.
    const req = element("details", "", box);
    const reqSummary = element("summary", "Requirements (optional)", req);
    // Remember only the user's own clicks (the toggle event also fires for automatic changes).
    reqSummary.onclick = () => { requirementsOpen = !req.open; };
    // Closed unless the user opened it or the group has pass/fail requirements. A preset's own deadline does not count.
    req.open = requirementsOpen ?? !!group.target;
    let onTime;
    const deadline = {value: group.deadline_s};
    const optional = field(req, "Deadline (ms)", deadline, "value", null, () => {
        if (Number.isFinite(deadline.value)) group.deadline_s = deadline.value;
        else {
            delete group.deadline_s;
            if (group.target) {
                delete group.target.deadline_success_min;
                if (!Object.keys(group.target).length) delete group.target;
            }
        }
        summarize();
        if (onTime) {
            onTime.disabled = group.deadline_s == null;
            if (onTime.disabled) onTime.value = "";
        }
    }, .001);
    optional.type = "number";
    optional.required = false;
    // Optional pass/fail requirements. An empty input drops its key, and no keys drops `target`.
    const setTarget = (key, input, scale) => {
        const value = input.value === "" ? NaN : input.valueAsNumber * scale;
        const target = {...group.target};
        if (Number.isFinite(value)) target[key] = value; else delete target[key];
        if (Object.keys(target).length) group.target = target; else delete group.target;
        checkpoint();
    };
    const requirement = (title, key, scale, max) => {
        const label = element("label", title, req);
        const input = element("input", "", label);
        input.type = "number"; input.step = "any"; input.min = "0"; if (max) input.max = max;
        input.placeholder = "none";
        if (group.target?.[key] != null) input.value = group.target[key] / scale;
        input.oninput = () => setTarget(key, input, scale);
        return input;
    };
    requirement("Delivery ratio at least (0 to 1)", "delivery_ratio_min", 1, 1);
    onTime = requirement("Deadline success at least (0 to 1)", "deadline_success_min", 1, 1);
    onTime.disabled = group.deadline_s == null;
    onTime.title = onTime.disabled ? "Set a deadline first" : "";
    requirement("99th percentile delay at most (ms)", "delay_p99_max_s", .001);

    const picker = element("div", "", box);
    picker.className = "ue-picker";
    const heading = element("h4", "", picker);
    element("p", "Click a UE to add it to this group or take it out. A UE belongs to at most one group. UEs in no group send no traffic.", picker);
    const search = element("input", "", picker);
    search.type = "search";
    search.placeholder = "Type to filter UEs by ID";
    search.value = ueFilter;
    const bar = element("div", "", picker);
    bar.className = "chip-actions";
    const addAll = element("button", "", bar), removeAll = element("button", "", bar);
    const inTitle = element("h5", "", picker), inGrid = element("div", "", picker);
    const outTitle = element("h5", "", picker), outGrid = element("div", "", picker);
    inGrid.className = outGrid.className = "chips";
    const matches = () => draft.ues.filter(ue => ue.id.toLowerCase().includes(search.value.trim().toLowerCase()));
    // Change membership, then redraw only the picker unless the group list itself changed.
    const apply = (change, message) => {
        commit();
        const before = groups.length;
        change();
        if (groups.length !== before) {
            if (message) by("notice").textContent = message;
            activeGroup = Math.max(0, groups.indexOf(group));
            return refresh();
        }
        checkpoint(); summarize(); paint();
    };
    const add = ids => ids.length && apply(() => moveUes(groups, ids, group),
        "A group that lost its last UE was removed.");
    const remove = ids => {
        if (!ids.length) return;
        if (ids.length >= group.ue_ids.length) {
            by("notice").textContent = "A group needs at least one UE. Remove the group instead.";
            return;
        }
        apply(() => {
            group.ue_ids = group.ue_ids.filter(id => !ids.includes(id));
            group.ue_count = group.ue_ids.length;
        });
    };
    function paint() {
        const lookup = groupLookup(groups, draft.ues);
        const shown = matches();
        const inside = shown.filter(ue => lookup.get(ue.id) === group);
        const outside = shown.filter(ue => lookup.get(ue.id) !== group);
        heading.textContent = `UEs in this group: ${group.ue_count} of ${draft.ues.length}`;
        inTitle.textContent = `In this group (${inside.length}${search.value ? " shown" : ""})`;
        outTitle.textContent = `Not in this group (${outside.length}${search.value ? " shown" : ""})`;
        addAll.textContent = `Add the ${outside.length} listed UEs`;
        addAll.disabled = !outside.length;
        addAll.onclick = () => add(outside.map(ue => ue.id));
        removeAll.textContent = `Remove the ${inside.length} listed UEs`;
        removeAll.disabled = !inside.length;
        removeAll.onclick = () => remove(inside.map(ue => ue.id));
        for (const [grid, list, isIn] of [[inGrid, inside, true], [outGrid, outside, false]]) {
            grid.replaceChildren();
            if (!list.length) element("span", search.value ? "No UE matches." : "None.", grid).className = "none";
            for (const ue of list) {
                const owner = lookup.get(ue.id);
                const chip = element("button", ue.id, grid);
                if (owner) chip.dataset.g = groups.indexOf(owner) % 6;
                chip.setAttribute("aria-pressed", isIn);
                chip.title = isIn ? `${ue.id}: click to take it out of ${group.name}`
                    : `${ue.id}: ${owner ? "now in " + owner.name : "no traffic"}. Click to add it to ${group.name}`;
                chip.onclick = () => isIn ? remove([ue.id]) : add([ue.id]);
            }
        }
    }
    search.oninput = () => { ueFilter = search.value; paint(); };
    search.onkeydown = event => {
        if (event.key !== "Enter") return;
        event.preventDefault();
        const first = [...outGrid.querySelectorAll("button")];
        if (first.length === 1) first[0].click();
    };
    paint();

    if (groups.length > 1) element("button", "Remove group", box).onclick = () => {
        // Its UEs stop sending traffic. Add them to another group from that group's page.
        groups.splice(activeGroup, 1);
        refresh();
    };
    element("button", "Add traffic group", panel).onclick = () => {
        commit();
        const taken = new Set(groups.flatMap(item => item.ue_ids));
        const idle = draft.ues.find(ue => !taken.has(ue.id));
        const donor = groups.findLast(item => item.ue_count > 1);
        if (!idle && !donor) {
            by("notice").textContent = "Each group needs a UE. Add a UE first.";
            return;
        }
        const moved = idle ? idle.id : donor.ue_ids.pop();
        if (!idle) donor.ue_count--;
        let i = 1;
        while (groups.some(item => item.name === "group" + i)) i++;
        groups.push({...structuredClone(groups.at(-1)), name: "group" + i, ue_count: 1, ue_ids: [moved]});
        activeGroup = groups.length - 1;
        refresh();
    };
}
function markCustomTopology() {
    if (draft?.topology) draft.topology = {...draft.topology, template: "custom"};
}
function syncTemplateParams(templateId) {
    const spec = templates.find(t => t.id === templateId);
    if (!spec) return;
    activeTemplate = templateId;
    templateParams = Object.fromEntries(spec.params.map(p => [p.key, p.default]));
}
async function applySelectedTemplate() {
    if (!activeTemplate) return;
    const generated = await api(`/api/templates/${activeTemplate}/generate`, templateParams);
    draft.cells = generated.cells;
    draft.x2_links = generated.x2_links;
    draft.topology = generated.topology;
    const cellIds = new Set(draft.cells.map(c => c.id));
    for (const ue of draft.ues) {
        if (!cellIds.has(ue.serving_cell)) {
            let best = draft.cells[0], bestDist = Infinity;
            for (const c of draft.cells) {
                const d = Math.hypot(c.position_m[0] - ue.position_m[0], c.position_m[1] - ue.position_m[1]);
                if (d < bestDist) { bestDist = d; best = c; }
            }
            ue.serving_cell = best.id;
        }
    }
    selected = draft.cells[0];
    by("template-dialog").close();
    checkpoint(); renderEditor(); fit();
    by("notice").textContent = `Applied template: ${activeTemplate} (${draft.cells.length} cells).`;
}
function renderTemplates() {
    const topo = by("template-fields");
    topo.replaceChildren();
    by("template-error").textContent = "";
    if (templates.length) {
        const picker = element("select", "", element("label", "Preset", topo));
        for (const item of templates) {
            picker.add(new Option(`${item.category}: ${item.name}`, item.id));
        }
        if (!activeTemplate || !templates.some(t => t.id === activeTemplate))
            syncTemplateParams(templates[0].id);
        picker.value = activeTemplate;
        picker.onchange = () => { syncTemplateParams(picker.value); renderTemplates(); };
        const spec = templates.find(t => t.id === activeTemplate);
        if (spec) {
            const desc = element("p", spec.description, topo);
            desc.className = "template-desc";
            for (const param of spec.params) {
                if (param.type === "boolean") {
                    const label = element("label", param.label, topo);
                    const box = element("input", "", label);
                    box.type = "checkbox";
                    box.checked = Boolean(templateParams[param.key]);
                    box.onchange = () => { templateParams[param.key] = box.checked; };
                } else if (param.type === "select") {
                    field(topo, param.label, templateParams, param.key, param.choices, () => {});
                } else {
                    const input = field(topo, param.label, templateParams, param.key, null, () => {});
                    if (param.type === "integer") {
                        input.step = "1";
                        input.oninput = () => { templateParams[param.key] = Math.round(input.valueAsNumber); };
                    }
                }
            }
            const applyBtn = element("button", "Apply template", topo);
            applyBtn.className = "primary";
            applyBtn.onclick = async () => {
                by("notice").textContent = "";
                try { await applySelectedTemplate(); } catch (error) { by("template-error").textContent = error.message; }
            };
        }
    }
}
function renderObjects() {
    const root = by("objects"), query = by("search").value.toLowerCase();
    const closed = [...root.querySelectorAll("details:not([open])")].map(d => d.dataset.kind);
    root.replaceChildren();
    for (const [kind, list] of [["Cells", draft.cells], ["UEs", draft.ues]]) {
        const matches = list.filter(node => node.id.toLowerCase().includes(query));
        if (!matches.length) continue;
        const group = section(root, `${kind} (${matches.length})`, !!query || !closed.includes(kind));
        group.dataset.kind = kind;
        for (const node of matches) {
            const button = element("button", node.id, group);
            icon(button, kind === "Cells" ? node.cell_class || "macro" : "ue");
            button.setAttribute("aria-pressed", node === selected);
            button.onclick = () => {
                selected = node;
                setTool("select");
                renderEditor(); draw();
            };
        }
    }
    renderObstacleObjects(root, query);
    if (!root.childElementCount) element("p", "No matching objects.", root);
}
function renderEditor() {
    const scenario = run?.scenario || draft;
    by("counts").textContent = `${scenario.cells.length} cells  ·  ${scenario.ues.length} UE${scenario.ues.length === 1 ? "" : "s"}`;
    if (scenario.obstacles?.length) by("counts").append(`  ·  ${scenario.obstacles.length} obstacle${scenario.obstacles.length === 1 ? "" : "s"}`);
    if (page === "settings") return renderSettings();
    if (page === "traffic") return renderTraffic(by("traffic"));
    if (page !== "builder") return;
    const group = by("fields");
    group.replaceChildren();
    if (selected && !draft.cells.includes(selected) && !draft.ues.includes(selected) && !draft.obstacles.includes(selected)) selected = null;
    renderObjects();
    by("delete").disabled = !selected;
    if (renderObstacleFields(group)) return;
    if (!selected) element("p", "Select a cell, UE or obstacle to edit its properties.", group);
    if (selected) {
        const node = selected, isCell = draft.cells.includes(node);
        let old = node.id;
        const name = field(group, isCell ? "Cell ID" : "UE ID", node, "id", null, draw);
        name.onchange = () => {
            if (!node.id || [...draft.cells, ...draft.ues, ...draft.obstacles].some(other => other !== node && other.id === node.id)) {
                node.id = name.value = old;
                by("notice").textContent = "Choose a unique, non-empty ID.";
                draw(); return;
            }
            if (isCell) {
                draft.ues.filter(ue => ue.serving_cell === old).forEach(ue => ue.serving_cell = node.id);
                if (draft.x2_links) {
                    draft.x2_links = draft.x2_links.map(pair => pair.map(id => id === old ? node.id : id));
                }
            }
            if (!isCell) draft.traffic_groups?.forEach(item => {
                if (item.ue_ids) item.ue_ids = item.ue_ids.map(id => id === old ? node.id : id);
            });
            old = node.id;
            renderObjects(); draw();
        };
        if (isCell) {
            const classProxy = {cell_class: node.cell_class || ""};
            const classSelect = field(group, "Cell class", classProxy, "cell_class", ["", ...Object.keys(cellClasses)], () => {});
            classSelect.options[0].text = "(default)";
            classSelect.onchange = () => {
                const chosen = classSelect.value;
                if (!chosen) {
                    delete node.cell_class;
                } else {
                    const spec = cellClasses[chosen];
                    node.cell_class = chosen;
                    node.position_m[2] = spec.height_m;
                    node.tx_power_dbm = spec.tx_power_dbm;
                    node.antenna_gain_dbi = spec.antenna_gain_dbi;
                }
                markCustomTopology();
                renderEditor(); draw();
            };
            const powerInput = element("input", "", element("label", "Tx power (dBm)", group));
            powerInput.type = "number"; powerInput.step = "any";
            powerInput.placeholder = "default";
            powerInput.value = node.tx_power_dbm ?? "";
            powerInput.oninput = () => {
                if (powerInput.value === "") delete node.tx_power_dbm;
                else node.tx_power_dbm = powerInput.valueAsNumber;
                markCustomTopology(); draw();
            };
            const gainInput = element("input", "", element("label", "Antenna gain (dBi)", group));
            gainInput.type = "number"; gainInput.step = "any";
            gainInput.placeholder = "default";
            gainInput.value = node.antenna_gain_dbi ?? "";
            gainInput.oninput = () => {
                if (gainInput.value === "") delete node.antenna_gain_dbi;
                else node.antenna_gain_dbi = gainInput.valueAsNumber;
                markCustomTopology(); draw();
            };
        }
        for (const [key, title] of [["position_m", "Position (m)"], ["velocity_mps", "Velocity (m/s)"]]) {
            if (!node[key]) continue;
            element("span", title, group);
            const xyz = element("div", "", group);
            xyz.className = "coordinates";
            [..."XYZ"].forEach((axis, index) => field(xyz, axis, node[key], index, null, () => {
                if (isCell && key === "position_m") markCustomTopology();
                draw();
            }));
        }
        if (isCell && draft.association === "handover" && draft.cells.length >= 2) {
            element("span", "X2 handover neighbors", group);
            const x2Wrap = element("div", "", group);
            x2Wrap.className = "x2-list";
            const currentLinks = draft.x2_links || [];
            for (const other of draft.cells) {
                if (other === node) continue;
                const linked = currentLinks.some(p => (p[0] === node.id && p[1] === other.id) || (p[0] === other.id && p[1] === node.id));
                const box = element("input", "", element("label", other.id, x2Wrap));
                box.type = "checkbox";
                box.checked = linked;
                box.onchange = () => {
                    const list = (draft.x2_links || []).filter(p => !((p[0] === node.id && p[1] === other.id) || (p[0] === other.id && p[1] === node.id)));
                    if (box.checked) list.push([node.id, other.id]);
                    draft.x2_links = list;
                    markCustomTopology();
                    draw();
                };
            }
        }
        if (!isCell) field(group, "Serving cell", node, "serving_cell", draft.cells.map(c => c.id));
    }
}
function removeSelected() {
    if (!selected) return;
    if (draft.obstacles.includes(selected)) return removeObstacle();
    const node = selected, isCell = draft.cells.includes(node);
    const list = isCell ? draft.cells : draft.ues;
    if (list.length === 1) {
        by("notice").textContent = "Keep at least one cell and one UE.";
        return;
    }
    const dependents = draft.ues.filter(ue => ue.serving_cell === node.id);
    if (isCell && dependents.length) {
        const replacement = prompt("Reassign affected UEs to a cell ID", list.find(c => c !== node).id);
        if (!list.some(c => c !== node && c.id === replacement)) return;
        dependents.forEach(ue => ue.serving_cell = replacement);
    }
    if (!isCell && draft.traffic_groups) {
        const groups = draft.traffic_groups;
        nameMembers(groups, draft.ues);
        const group = groups.find(item => item.ue_ids.includes(node.id));
        if (group) {
            group.ue_ids = group.ue_ids.filter(id => id !== node.id);
            if (!--group.ue_count) groups.splice(groups.indexOf(group), 1);
        }
    }
    list.splice(list.indexOf(node), 1);
    if (isCell) {
        if (draft.x2_links) draft.x2_links = draft.x2_links.filter(p => !p.includes(node.id));
        markCustomTopology();
    }
    checkpoint(); renderEditor(); draw();
}
function autoChannel(type) {
    return {type, depth: 1, transmission: true, resolution: 24,
        interval_ns: Math.min(draft.duration_ns, 100000000), no_path_floor_db: -300};
}
function renderSettings() {
    const root = by("settings");
    root.replaceChildren();
    element("h2", "Simulation settings", root);
    const nav = element("nav", "", root);
    function panel(title, help) {
        const button = element("button", title, nav);
        button.onclick = () => { category = title; renderSettings(); };
        if (category === title) button.setAttribute("aria-current", "page");
        const content = element("article", "", root);
        content.hidden = category !== title;
        element("h3", title, content);
        element("p", help, content);
        return content;
    }
    const sim = panel("General", "Set the simulation time and repeat the scenario with one or more random seeds.");
    const duration = field(sim, "Duration (s)", draft, "duration_ns", null, draw, 1e9);
    duration.min = "0.000000002";
    let original = draft.duration_ns;
    duration.onchange = () => {
        if (draft.traffic.stop_ns === original) draft.traffic.stop_ns = draft.duration_ns;
        for (const group of draft.traffic_groups || [])
            if (group.stop_s === original / 1e9) group.stop_s = draft.duration_ns / 1e9;
        original = draft.duration_ns;
    };
    field(sim, "Warm-up (s)", draft, "warmup_s").min = "0";
    const seed = {list: draft.seeds.join(", ")};
    field(sim, "Seeds (comma separated)", seed, "list", null, () => {
        draft.seeds = seed.list.split(",").map(item => item.trim() ? Number(item) : null);
    });
    const carrier = panel("Radio & carrier", "Use a bandwidth in multiples of 0.18 MHz (one resource block).");
    field(carrier, "Carrier ID", draft.carrier, "id");
    field(carrier, "Frequency (MHz)", draft.carrier, "frequency_hz", null, draw, 1e6);
    const bandwidth = field(carrier, "Bandwidth (MHz)", draft.carrier, "bandwidth_hz", null, draw, 1e6);
    bandwidth.step = bandwidth.min = "0.18";
    bandwidth.max = "49.14";
    const blocks = element("p", "", carrier);
    // numerology_index is optional: absent means 0, and writing 0 back would change trace manifests.
    const numerology = {value: draft.carrier.numerology_index ?? 0};
    const spacing = field(carrier, "Numerology (subcarrier spacing)", numerology, "value", [0, 1, 2], () => {
        if (Number(numerology.value)) draft.carrier.numerology_index = Number(numerology.value);
        else delete draft.carrier.numerology_index;
        showBlocks();
        draw();
    });
    for (const option of spacing.options) option.text = `${option.value} · ${15 << option.value} kHz · ${1 / (1 << option.value)} ms slot`;
    spacing.value = numerology.value;
    const showBlocks = () => {
        const width = 180000 << (draft.carrier.numerology_index ?? 0);
        const count = draft.carrier.bandwidth_hz / width;
        blocks.className = Number.isInteger(count) ? "" : "warning";
        blocks.textContent = Number.isInteger(count) ? `${count} resource blocks of ${width / 1000} kHz` :
            `Bandwidth must be a multiple of ${width / 1000} kHz (180 kHz x 2^${draft.carrier.numerology_index ?? 0}).`;
    };
    bandwidth.addEventListener("input", showBlocks);
    showBlocks();
    const channel = panel("Propagation", "Draw obstacles in the builder to use reflection, absorption and transmission. Automatic models generate a gain trace before each run.");
    const models = {builtin: "Simu5G built-in", friis: "Friis · free space", obstacle: "Obstacle-aware", sionna: "Sionna RT · optional", trace: "External trace"};
    const model = field(channel, "Model", draft.channel, "type", Object.keys(models), () => {
        const type = draft.channel.type;
        if (type === "builtin") draft.metrics = draft.metrics.filter(key => key !== "received_power");
        else if (metricNames.every(name => name === "received_power" || draft.metrics.includes(name)) && !draft.metrics.includes("received_power"))
            draft.metrics.push("received_power");
        draft.channel = type === "trace" ? {type, csv: "", manifest: "", no_path_floor_db: -300} :
            type === "builtin" ? {type} : autoChannel(type);
        renderEditor();
    });
    for (const option of model.options) {
        option.text = models[option.value];
        option.disabled = draft.obstacles.length > 0 && ["builtin", "friis"].includes(option.value);
    }
    if (["friis", "obstacle", "sionna"].includes(draft.channel.type)) {
        const interval = field(channel, "Sample interval (ms)", draft.channel, "interval_ns", null, draw, 1e6);
        interval.min = "0.000001";
        if (draft.channel.type !== "friis") {
            const depth = field(channel, "Reflection depth", draft.channel, "depth", [0, 1, 2], () => {
                draft.channel.depth = Number(draft.channel.depth);
            });
            depth.options[0].text = "Off";
            const resolution = field(channel, "Curved surface segments", draft.channel, "resolution");
            resolution.min = 8; resolution.max = 64; resolution.step = 1;
            const transmit = element("input", "", element("label", "Allow transmission", channel));
            transmit.type = "checkbox";
            transmit.checked = draft.channel.transmission;
            transmit.onchange = () => { draft.channel.transmission = transmit.checked; };
        }
        if (draft.channel.type === "sionna")
            element("p", "Requires make propagation. Uses ITU material properties instead of slider values. Custom coefficients and RF absorbers require the obstacle-aware model.", channel);
    }
    if (draft.channel.type === "trace") {
        field(channel, "Gain CSV path", draft.channel, "csv");
        field(channel, "Manifest path", draft.channel, "manifest");
    }
    if (draft.channel.type !== "builtin") field(channel, "No-path floor (dB)", draft.channel, "no_path_floor_db");
    const interference = panel("Downlink interference", "Applies to downlink data. Uplink and channel feedback use the native model.");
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
    const scheduling = panel("Scheduling", "MaxCI prioritizes the best channel. Proportional fair balances channel quality and past throughput.");
    const scheduler = field(scheduling, "Scheduler", draft, "scheduler", ["maxci", "pf"]);
    scheduler.options[0].text = "MaxCI";
    scheduler.options[1].text = "Proportional fair";
    const handover = panel("Handover", "Handover needs multiple cells and a moving UE. Edit X2 neighbors in each cell’s properties.");
    field(handover, "Association", draft, "association", ["fixed", "handover"]);
    const metrics = panel("Recorded metrics", "All available measurements are on by default. Received power requires a gain trace.");
    const actions = element("div", "", metrics);
    actions.className = "actions";
    for (const title of ["Record all", "Clear all"]) {
        element("button", title, actions).onclick = () => {
            draft.metrics = title === "Clear all" ? [] : availableMetrics();
            checkpoint(); renderSettings();
        };
    }
    for (const key of metricNames) {
        const checkbox = element("input", "", element("label", metricTitle(key), metrics));
        checkbox.type = "checkbox";
        checkbox.checked = draft.metrics.includes(key);
        checkbox.disabled = !checkbox.checked && !availableMetrics().includes(key);
        checkbox.onchange = () => {
            draft.metrics = checkbox.checked ? [...draft.metrics, key] : draft.metrics.filter(m => m !== key);
        };
    }
}
function availableMetrics() {
    return metricNames.filter(key => key !== "received_power" || draft.channel.type !== "builtin");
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
function fit() {
    zoom = 1;
    offset = [0, 0];
    fitBounds = null;
    draw();
}
function magnify(factor, x = map.clientWidth / 2, y = map.clientHeight / 2) {
    const next = Math.max(.1, Math.min(40, zoom * factor));
    offset = [x - map.clientWidth / 2, y - map.clientHeight / 2]
        .map((p, i) => p + (offset[i] - p) * next / zoom);
    zoom = next;
    draw();
}
function draw() {
    const scenario = run?.scenario || draft;
    if (!scenario || by("stage").hidden) return;
    const {ctx, width, height} = surface(map);
    const duration = scenario.duration_ns / 1e9;
    const position = (ue, time) => ue.position_m.map((p, i) => p + ue.velocity_mps[i] * time);
    const layout = scenario.topology?.layout || {};
    const layoutPoints = [
        ...(layout.roads || []).flatMap(r => r.points_m || []),
        ...(layout.buildings || []).flatMap(b => [[b.x_m, b.y_m], [b.x_m + b.width_m, b.y_m + b.height_m]]),
    ];
    const points = [...scenario.cells.map(c => c.position_m),
        ...scenario.ues.flatMap(ue => [ue.position_m, position(ue, duration)]),
        ...(scenario.obstacles || []).flatMap(obstacleBounds), ...layoutPoints].filter(p => p.every(Number.isFinite));
    if (!points.length) return;
    fitBounds ??= [0, 1].map(i => [Math.min(...points.map(p => p[i])), Math.max(...points.map(p => p[i]))]);
    const [bx, byRange] = fitBounds;
    const scale = zoom * Math.min(width * .57 / Math.max(10, bx[1] - bx[0]),
        height * .61 / Math.max(10, byRange[1] - byRange[0]));
    if (!scale) return;
    frame = {scale, x: width / 2 + offset[0] - scale * (bx[0] + bx[1]) / 2,
        y: height / 2 + offset[1] + scale * (byRange[0] + byRange[1]) / 2};
    by("zoom").value = Math.round(zoom * 100) + "%";
    const xy = p => [frame.x + p[0] * frame.scale, frame.y - p[1] * frame.scale];
    drawCoverage(ctx, scenario, width, height);
    if (by("grid").checked) {
        const base = 10 ** Math.floor(Math.log10(80 / scale));
        const step = [1, 2, 5, 10].find(n => n * base * scale >= 80) * base;
        const spacing = step * scale / 5;
        ctx.fillStyle = "#8290a3";
        ctx.font = "11px monospace";
        for (const [axis, length, origin] of [[0, width, frame.x], [1, height, frame.y]]) {
            for (let i = Math.ceil(-origin / spacing); origin + i * spacing < length; i++) {
                const p = Math.round(origin + i * spacing) + .5;
                ctx.strokeStyle = i % 5 ? "#7383991c" : "#8e9fb72e";
                ctx.beginPath();
                ctx.moveTo(axis ? 0 : p, axis ? p : 0);
                ctx.lineTo(axis ? width : p, axis ? p : height);
                ctx.stroke();
                if (!(i % 5)) ctx.fillText(`${Number(((axis ? -i : i) * step / 5).toPrecision(6))} m`,
                    axis ? 5 : p + 4, axis ? p - 5 : 16);
            }
        }
    }
    // Draw layout overlays (roads and buildings) beneath nodes.
    for (const road of layout.roads || []) {
        const pts = road.points_m || [];
        if (pts.length < 2) continue;
        ctx.save();
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.strokeStyle = "rgba(120, 145, 175, 0.25)";
        ctx.lineWidth = Math.max(6, (road.width_m || 12) * frame.scale);
        ctx.beginPath();
        pts.forEach((p, i) => ctx[i ? "lineTo" : "moveTo"](...xy(p)));
        ctx.stroke();
        ctx.strokeStyle = "rgba(215, 228, 242, 0.45)";
        ctx.lineWidth = 1;
        ctx.setLineDash([8, 6]);
        ctx.beginPath();
        pts.forEach((p, i) => ctx[i ? "lineTo" : "moveTo"](...xy(p)));
        ctx.stroke();
        ctx.restore();
    }
    for (const b of layout.buildings || []) {
        const [x0, y0] = xy([b.x_m, b.y_m + b.height_m]);
        const bw = b.width_m * frame.scale, bh = b.height_m * frame.scale;
        ctx.save();
        ctx.fillStyle = "rgba(56, 78, 108, 0.45)";
        ctx.strokeStyle = "rgba(130, 162, 198, 0.55)";
        ctx.lineWidth = 1;
        ctx.fillRect(x0, y0, bw, bh);
        ctx.strokeRect(x0, y0, bw, bh);
        ctx.restore();
    }
    if (by("show-obstacles").checked) drawObstacles(ctx, scenario, xy, scale);
    drawRays(ctx, scenario, xy, position);
    const line = (a, b, color, dash) => {
        ctx.strokeStyle = color; ctx.setLineDash(dash); ctx.beginPath();
        ctx.moveTo(...xy(a)); ctx.lineTo(...xy(b)); ctx.stroke(); ctx.setLineDash([]);
    };
    if (scenario.association === "handover" && scenario.x2_links) {
        const byId = Object.fromEntries(scenario.cells.map(c => [c.id, c]));
        for (const [a, b] of scenario.x2_links) {
            if (byId[a] && byId[b]) line(byId[a].position_m, byId[b].position_m, "rgba(120, 228, 210, 0.45)", [4, 4]);
        }
    }
    if (by("show-coverage")?.checked) {
        for (const cell of scenario.cells) {
            const style = CELL_STYLES[cell.cell_class] || CELL_STYLES.default;
            const radiusM = cellClasses[cell.cell_class]?.typical_radius_m || 40;
            const [cx, cy] = xy(cell.position_m);
            ctx.save();
            ctx.strokeStyle = style.color;
            const radius = radiusM * scale;
            ctx.fillStyle = style.color;
            for (const fraction of [1, .5]) {
                ctx.globalAlpha = fraction === 1 ? .37 : .17;
                ctx.beginPath();
                ctx.arc(cx, cy, radius * fraction, 0, Math.PI * 2);
                ctx.stroke();
                ctx.globalAlpha = .045;
                ctx.fill();
            }
            ctx.restore();
        }
    }
    for (const ue of scenario.ues) {
        if (by("routes").checked && ue.velocity_mps.some(v => v)) {
            const end = position(ue, duration);
            line(ue.position_m, end, "#ffb865", [6, 5]);
            ctx.save();
            ctx.translate(...xy(end));
            ctx.rotate(Math.atan2(-ue.velocity_mps[1], ue.velocity_mps[0]));
            ctx.beginPath(); ctx.moveTo(-8, -5); ctx.lineTo(0, 0); ctx.lineTo(-8, 5); ctx.stroke();
            ctx.restore();
        }
        const cell = scenario.cells.find(c => c.id === (run ? servingCell(ue) : ue.serving_cell));
        if (cell) line(position(ue, clock), cell.position_m, "#aabed5", [3, 4]);
        if (run && by("overlay").value === "mobility")
            line(ue.position_m, position(ue, clock), "#ffb865", []);
    }
    function marker(node, x, y, color, symbol, title) {
        const active = run ? node.id === by("device").value : page === "builder" && node === selected;
        ctx.save();
        ctx.translate(x, y);
        ctx.fillStyle = "#18232d";
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.6;
        ctx.beginPath(); ctx.arc(0, 0, 18, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
        ctx.translate(-12, -12);
        ctx.lineCap = ctx.lineJoin = "round";
        ctx.stroke(new Path2D(icons[symbol]));
        ctx.translate(12, 12);
        if (active) {
            ctx.strokeStyle = "#70aeff";
            ctx.beginPath(); ctx.arc(0, 0, 23, 0, Math.PI * 2); ctx.stroke();
        }
        ctx.font = "600 13px system-ui";
        ctx.textAlign = "center";
        const w = ctx.measureText(title).width + 18;
        ctx.fillStyle = active ? "#2a4b74" : "#222932";
        const top = symbol === "ue" ? -51 : 28;
        const labelX = Math.max(w / 2 - x, Math.min(0, width - x - w / 2));
        ctx.beginPath(); ctx.roundRect(labelX - w / 2, top, w, 23, 5); ctx.fill();
        ctx.fillStyle = "#edf2f8";
        ctx.fillText(title, labelX, top + 16);
        ctx.restore();
    }
    for (const cell of scenario.cells) {
        const [x, y] = xy(cell.position_m);
        const style = CELL_STYLES[cell.cell_class] || CELL_STYLES.default;
        if (scenario.cells.length < 30 || (!run && selected === cell)) {
            const color = run && by("overlay").value === "serving_cell" ? cellColor(cell.id) : style.color;
            marker(cell, x, y, color, cell.cell_class || "macro", cell.id);
            continue;
        }
        const s = style.size || 6;
        ctx.fillStyle = style.color;
        ctx.beginPath();
        if (style.shape === "triangle") {
            ctx.moveTo(x, y - s); ctx.lineTo(x + s, y + s * 0.8); ctx.lineTo(x - s, y + s * 0.8); ctx.closePath();
        } else if (style.shape === "diamond") {
            ctx.moveTo(x, y - s); ctx.lineTo(x + s, y); ctx.lineTo(x, y + s); ctx.lineTo(x - s, y); ctx.closePath();
        } else if (style.shape === "ring") {
            ctx.arc(x, y, s, 0, Math.PI * 2);
        } else {
            ctx.rect(x - s, y - s, s * 2, s * 2);
        }
        ctx.fill();
        if (style.shape === "ring") {
            ctx.strokeStyle = style.color; ctx.beginPath(); ctx.arc(x, y, s + 3, 0, Math.PI * 2); ctx.stroke();
        }
        if (zoom > 2) ctx.fillText(cell.id, x + 10, y - 8);
    }
    const devices = scenario.ues.map(ue => xy(position(ue, clock)));
    const groupByUe = scenario.traffic_groups && groupLookup(scenario.traffic_groups, scenario.ues);
    for (const [index, ue] of scenario.ues.entries()) {
        const [x, y] = devices[index];
        const compact = devices.length >= 20 || devices.some(([a, b], i) =>
            i !== index && Math.abs(x - a) < 90 && Math.abs(y - b) < 45) ||
            scenario.cells.some(cell => {
                const [a, b] = xy(cell.position_m);
                return Math.abs(x - a) < 50 && Math.abs(y - b) < 60;
            });
        const color = run ? overlayColor(ue) : "#ffb865";
        if (!compact || (run ? by("device").value === ue.id : page === "builder" && selected === ue)) {
            const group = groupByUe?.get(ue.id);
            marker(ue, x, y, color, "ue", !run && group ? `${ue.id} (${group.name})` : ue.id);
            continue;
        }
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(x, y, 6, 0, Math.PI * 2);
        ctx.fill();
        if (zoom > 2) ctx.fillText(ue.id, x + 10, y - 8);
    }
    if (run && !by("playback").hidden) updatePlayback(devices);
}
function pointer(event) {
    const box = map.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
}
function world(x, y) {
    return [(x - frame.x) / frame.scale, (frame.y - y) / frame.scale];
}
function setTool(next) {
    tool = next;
    for (const button of document.querySelectorAll("[data-tool]"))
        button.setAttribute("aria-pressed", button.dataset.tool === tool);
    map.className = tool === "select" ? "" : tool === "pan" ? "pan" : "place";
    by("hint").textContent = page !== "builder" ? "" : tool === "select" ?
        "Drag to move  ·  Scroll to zoom  ·  Space + drag to pan" :
        tool === "pan" ? "Drag to pan  ·  V to select" : `Click to place ${tool === "ue" ? "UE" : tool + " cell"}  ·  Esc to cancel`;
    obstacleToolChanged(next);
}
function place(kind, point) {
    addNode(kind !== "ue", kind === "ue" ? null : kind, point);
    setTool("select");
}
map.onpointerdown = event => {
    if (!frame || !event.isPrimary || event.button > 1) return;
    const [x, y] = pointer(event);
    if (run && event.button === 0 && !by("playback").hidden && inspectAt(x, y)) return;
    if (space || tool === "pan" || event.button === 1 || page === "results") {
        pan = [x - offset[0], y - offset[1]];
        map.setPointerCapture(event.pointerId);
        return;
    }
    let node, nearest = 20;
    for (const candidate of [...draft.cells, ...draft.ues]) {
        const [cx, cy] = candidate.position_m;
        const distance = Math.hypot(x - frame.x - cx * frame.scale, y - frame.y + cy * frame.scale);
        if (distance <= nearest) {
            nearest = distance;
            node = candidate;
        }
    }
    if (obstacleDown(event, x, y, !!node)) return;
    if (tool !== "select") return place(tool, world(x, y));
    selected = drag = node;
    if (drag) map.setPointerCapture(event.pointerId);
    renderEditor(); draw();
};
map.onpointermove = event => {
    if (!frame || !event.isPrimary) return;
    const point = pointer(event);
    const [x, y] = world(...point);
    by("cursor").value = `X ${x.toFixed(1)} m   Y ${y.toFixed(1)} m`;
    probeCoverage(...point);
    if (!pan && obstacleMove(event, ...point)) return;
    if (pan) {
        offset = point.map((p, i) => p - pan[i]);
        draw();
    } else if (drag) {
        drag.position_m[0] = Math.round(x * 100) / 100;
        drag.position_m[1] = Math.round(y * 100) / 100;
        if (draft.cells.includes(drag)) markCustomTopology();
        draw();
    }
};
map.onpointerup = map.onpointercancel = event => {
    if (obstacleUp(event)) return;
    if (pan) { pan = null; draw(); }
    if (!drag) return;
    drag = null;
    checkpoint(); renderEditor(); draw();
};
map.onwheel = event => {
    event.preventDefault();
    magnify(event.deltaY < 0 ? 1.2 : 1 / 1.2, ...pointer(event));
};
function addNode(cell, cellClass, [x, y]) {
    const list = cell ? draft.cells : draft.ues;
    const prefix = cell ? (cellClass || "cell") : "ue";
    let i = 1;
    while ([...draft.cells, ...draft.ues, ...draft.obstacles].some(n => n.id === `${prefix}-${i}` || n.id === prefix + i)) i++;
    const spec = cell && cellClass ? cellClasses[cellClass] : null;
    const z = spec ? spec.height_m : 1.5;
    const node = {id: `${prefix}-${i}`, position_m: [Math.round(x * 100) / 100, Math.round(y * 100) / 100, z]};
    if (spec) {
        node.cell_class = cellClass;
        node.tx_power_dbm = spec.tx_power_dbm;
        node.antenna_gain_dbi = spec.antenna_gain_dbi;
    }
    if (!cell) Object.assign(node, {velocity_mps: [0, 0, 0], serving_cell: draft.cells[0].id});
    else markCustomTopology();
    list.push(node);
    if (!cell && draft.traffic_groups) {
        const last = draft.traffic_groups.at(-1);
        last.ue_count++;
        last.ue_ids?.push(node.id);
    }
    selected = node;
    by("search").value = "";
    checkpoint(); renderEditor(); draw();
}
map.ondragover = event => {
    if (page !== "builder" || !frame) return;
    event.preventDefault();
    map.classList.add("drop-active");
};
map.ondragleave = () => map.classList.remove("drop-active");
map.ondrop = event => {
    map.classList.remove("drop-active");
    if (page !== "builder" || !frame) return;
    event.preventDefault();
    const kind = event.dataTransfer.getData("text/plain");
    if (Object.hasOwn(cellClasses, kind) || kind === "ue") place(kind, world(...pointer(event)));
};
function showClock(time) {
    clock = time;
    by("time").value = clock;
    by("clock").value = `${clock.toFixed(3)} / ${by("time").max} s`;
    by("clock").title = stamp(clock);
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
    const checks = element("div", "", by("summary"));
    const show = (value, scale, digits, unit) => value == null ? "–" : (value * scale).toFixed(digits) + unit;
    for (const group of groups) {
        const row = element("tr", "", body);
        element("th", `${group.name} ${group.direction}`, row).scope = "row";
        for (const text of [
            `${group.packets_received}/${group.packets_sent} (${show(group.delivery_ratio, 100, 1, "%")})`,
            show(group.goodput_bps, 1e-3, 1, " kbit/s"),
            `${show(group.delay_p50_s, 1e3, 2, "")} / ${show(group.delay_p99_s, 1e3, 2, " ms")}`,
            show(group.deadline_success_ratio, 100, 1, "%")]) element("td", text, row);
        if (group.pass == null && !group.checks?.length) continue;
        const badge = element("strong", group.pass === true ? "PASS" : group.pass === false ? "FAIL" : "N/A", row.firstChild);
        badge.className = "badge " + (group.pass === true ? "pass" : group.pass === false ? "fail" : "na");
        const cell = element("div", "", checks);
        element("h5", `${group.name} ${group.direction}`, cell);
        for (const check of group.checks ?? []) {
            const ms = check.name.endsWith("_s");
            const fmt = value => value == null ? "–" : ms ? (value * 1e3).toFixed(2) + " ms" : Number(value).toFixed(4);
            const at_least = check.name.endsWith("_min");
            element("div", `${check.pass === false ? "✗" : check.pass ? "✓" : "?"} ${check.name}: ${at_least ? "≥" : "≤"} ${fmt(check.required)}, observed ${fmt(check.observed)}`, cell)
                .className = "check";
        }
        if (group.evidence_sufficient === false)
            element("div", `Not enough packets for this claim: ${group.packets_sent} sent, about ${group.evidence_packets_needed} needed.`, cell)
                .className = "check warning";
    }
    showTrafficSummary().catch(report);
}
// Across-seed mean +- 95% CI per group, present for multi-seed runs.
async function showTrafficSummary() {
    const token = generation, id = run.status.run_id;
    if (run.scenario.seeds.length < 2) return;
    const data = await api(`/api/runs/${id}/traffic_summary`);
    if (!data || token !== generation) return;
    const table = element("table", "", by("summary"));
    element("caption", `Across ${data.n_seeds} seeds, mean ± 95% CI`, table);
    const columns = [["delivery_ratio", "Delivery", 100, 1, "%"], ["deadline_success_ratio", "In deadline", 100, 1, "%"],
        ["delay_p95_s", "Delay p95", 1e3, 2, " ms"], ["delay_p99_s", "Delay p99", 1e3, 2, " ms"],
        ["goodput_bps", "Goodput", 1e-3, 1, " kbit/s"]].filter(([key]) => data.classes.some(c => c.fields[key]?.n));
    const head = element("tr", "", element("thead", "", table));
    element("th", "", head);
    for (const cls of data.classes) element("th", `${cls.name} ${cls.direction}`, head).scope = "col";
    const body = element("tbody", "", table);
    const rows = [...columns.map(c => [c[1], cls => {
        const f = cls.fields[c[0]];
        return !f?.n ? "–" : (f.mean * c[2]).toFixed(c[3]) + (f.ci95_half_width == null ? "" :
            " ± " + (f.ci95_half_width * c[2]).toFixed(c[3])) + c[4];
    }]), ["Seeds passing", cls => { const p = cls.fields.pass; return p?.n ? `${Math.round(p.pass_fraction * p.n)}/${p.n}` : "–"; }]];
    for (const [title, value] of rows) {
        const row = element("tr", "", body);
        element("th", title, row).scope = "row";
        for (const cls of data.classes) element("td", value(cls), row);
    }
}
async function readSeed() {
    const token = ++generation;
    stop();
    resetPlayback();
    showClock(0);
    const seed = by("seed").value;
    if (run.status.state === "succeeded") {
        const {csv} = await api(`/api/runs/${run.status.run_id}/${seed}/metrics`);
        if (token !== generation) return;
        const attempt = run.result?.attempts.find(a => String(a.seed) === seed);
        loadPlayback(csv, attempt);
    }
}
async function openRun(id) {
    const token = ++generation;
    const data = await api("/api/runs/" + id);
    if (token !== generation) return;
    stop();
    if (run?.status.run_id !== id) {
        fitBounds = null;
        zoom = 1;
        offset = [0, 0];
    }
    run = data;
    by("empty").hidden = true;
    by("result").hidden = false;
    renderEditor();
    by("state").textContent = data.status.state + (data.result?.error ? " · " + data.result.error : "");
    const active = ["queued", "running"].includes(data.status.state);
    by("cancel").hidden = !active;
    const previous = by("seed").value;
    options(by("seed"), data.scenario.seeds, data.scenario.seeds.includes(Number(previous)) ? previous : null);
    by("time").max = data.scenario.duration_ns / 1e9;
    by("time").step = "any";
    await readSeed();
    if (run !== data) return;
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
    cellClasses = reference.cell_classes || {};
    initObstacles(reference.materials);
    initCoverage();
    templates = reference.templates || [];
    if (templates.length) syncTemplateParams(templates[0].id);
    selected = draft.cells[0];
    checkpoint(); workspace("builder");
    await refreshHistory();
}
for (const chip of document.querySelectorAll("[data-tool]")) {
    chip.onclick = event => {
        setTool(chip.dataset.tool);
        if (!event.detail && chip.draggable && frame) place(tool, world(map.clientWidth / 2, map.clientHeight / 2));
    };
    chip.ondragstart = event => {
        event.dataTransfer.setData("text/plain", chip.dataset.tool);
        event.dataTransfer.effectAllowed = "copy";
    };
}
for (const button of document.querySelectorAll("[data-page]")) {
    button.onclick = async () => {
        if (!draft || page === button.dataset.page) return;
        workspace(button.dataset.page);
        if (page === "results") {
            try {
                const current = by("history").value;
                await refreshHistory(current);
                const id = by("history").value || by("history").options[1]?.value;
                if (id && page === "results") {
                    by("history").value = id;
                    await openRun(id);
                }
            } catch (error) { report(error); }
        }
    };
}
for (const id of ["grid", "routes", "show-coverage"]) by(id).onchange = draw;
action("templates", () => { renderTemplates(); by("template-dialog").showModal(); });
action("toggle-panel", () => { by("editor").hidden = !by("editor").hidden; });
action("fit", fit);
action("plus", () => magnify(1.2));
action("minus", () => magnify(1 / 1.2));
action("delete", removeSelected);
action("undo", () => restore(-1));
action("redo", () => restore(1));
by("search").oninput = renderObjects;
document.querySelector("main").addEventListener("change", () => {
    if (page !== "results") checkpoint();
});
window.addEventListener("keydown", event => {
    if (!draft || by("logs").open || by("template-dialog").open ||
        event.target.matches("input:not(#time), select, textarea") || drag || pan) return;
    const key = event.key.toLowerCase();
    if (page === "results") {
        if (by("playback").hidden || event.ctrlKey || event.metaKey || event.altKey) return;
        const action = {" ": "play", arrowleft: "previous", arrowright: "next", home: "begin", end: "end", f: "fit"}[key];
        if (action && !(key === " " && event.target.matches("button:not(#play)"))) {
            event.preventDefault();
            by(action).click();
        }
        return;
    }
    if (event.ctrlKey || event.metaKey) {
        if (key === "z") {
            event.preventDefault();
            restore(event.shiftKey ? 1 : -1);
        }
        return;
    }
    if (page !== "builder") return;
    if (obstacleKey(event)) return;
    if (key === "delete") removeSelected();
    if (key === "f") fit();
    if (key === "v" || key === "escape") setTool("select");
    if (key === "escape") { selected = null; renderEditor(); draw(); }
    if (key === " " && !event.target.matches("button")) { event.preventDefault(); space = true; }
});
window.addEventListener("keyup", event => { if (event.key === " ") space = false; });
window.addEventListener("blur", () => { space = false; });
action("validate", async () => { await api("/api/validate", draft); by("notice").textContent = "Scenario is valid."; });
action("run", async () => {
    by("run").disabled = true;
    try {
        const {run_id} = await api("/api/runs", draft);
        workspace("results");
        await refreshHistory(run_id);
        if (page === "results") await openRun(run_id);
    } finally { by("run").disabled = false; }
});
action("cancel", async () => { await api(`/api/runs/${run.status.run_id}/cancel`, {}); });
action("show-log", async () => {
    const {log} = await api(`/api/runs/${run.status.run_id}/${by("seed").value}/log`);
    by("log").textContent = log;
    by("logs").showModal();
});
action("import", () => by("file").click());
by("file").onchange = async () => {
    try {
        const data = JSON.parse(await by("file").files[0].text());
        draft = await api("/api/resolve", data);
        if (draft.channel.type === "trace") Object.assign(draft.channel, data.channel);
        selected = draft.cells[0];
        by("search").value = "";
        checkpoint(); workspace("builder");
    } catch (error) { report(error); }
    finally { by("file").value = ""; }
};
function download(filename, contents, type) {
    const url = URL.createObjectURL(new Blob([contents], {type}));
    const link = document.createElement("a");
    link.href = url; link.download = filename; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}
action("export", async () => {
    await api("/api/validate", draft);
    download("scenario.json", JSON.stringify(draft, null, 2) + "\n", "application/json");
});
by("history").onchange = () => {
    if (by("history").value) openRun(by("history").value).catch(report);
    else workspace("results");
};
by("seed").onchange = () => { if (run.status.state === "succeeded") readSeed().catch(report); };
by("time").oninput = () => seek(Number(by("time").value));
action("begin", () => seek(0));
action("end", () => seek(Number(by("time").max)));
action("previous", () => stepSample(-1));
action("next", () => stepSample(1));
action("add-chart", () => addChart());
by("device").onchange = selectDevice;
by("overlay").onchange = showOverlay;
action("play", () => {
    if (playing) { stop(); return; }
    if (clock >= run.scenario.duration_ns / 1e9) showClock(0);
    last = 0; playing = true; by("play").textContent = "Pause";
    requestAnimationFrame(tick);
});
new ResizeObserver(draw).observe(map);
start().catch(report);
