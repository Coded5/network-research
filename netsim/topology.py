"""Cell classes, pre-made topology templates, and X2 neighbor derivation."""

import copy
import math

CELL_CLASSES = {
    "macro": {
        "label": "Macro",
        "tx_power_dbm": 46.0,
        "height_m": 25.0,
        "antenna_gain_dbi": 15.0,
        "typical_radius_m": 250.0,
    },
    "micro": {
        "label": "Micro",
        "tx_power_dbm": 33.0,
        "height_m": 10.0,
        "antenna_gain_dbi": 5.0,
        "typical_radius_m": 100.0,
    },
    "pico": {
        "label": "Pico",
        "tx_power_dbm": 24.0,
        "height_m": 6.0,
        "antenna_gain_dbi": 2.0,
        "typical_radius_m": 45.0,
    },
    "femto": {
        "label": "Femto",
        "tx_power_dbm": 20.0,
        "height_m": 3.0,
        "antenna_gain_dbi": 0.0,
        "typical_radius_m": 18.0,
    },
}


def _round(value):
    return round(float(value), 4)


def make_cell(cell_id, x, y, cell_class="macro", *, z=None, tx_power_dbm=None, antenna_gain_dbi=None):
    if cell_class not in CELL_CLASSES:
        raise ValueError(f"Unknown cell class: {cell_class!r}")
    spec = CELL_CLASSES[cell_class]
    height = spec["height_m"] if z is None else float(z)
    if height < 0:
        raise ValueError("Cell height must be nonnegative")
    return {
        "id": cell_id,
        "cell_class": cell_class,
        "position_m": [_round(x), _round(y), _round(height)],
        "tx_power_dbm": _round(spec["tx_power_dbm"] if tx_power_dbm is None else tx_power_dbm),
        "antenna_gain_dbi": _round(spec["antenna_gain_dbi"] if antenna_gain_dbi is None else antenna_gain_dbi),
    }


def _positive(params, key, default, *, maximum=1_000_000):
    value = params.get(key, default)
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= maximum:
        raise ValueError(f"{key} must be a positive number")
    return float(value)


def _int_range(params, key, default, low, high):
    value = params.get(key, default)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{key} must be an integer in [{low}, {high}]")
    return value


def _cell_class(params, key, default):
    value = params.get(key, default)
    if value not in CELL_CLASSES:
        raise ValueError(f"Unknown cell class: {value!r}")
    return value


def _number(params, key, default, low=-1_000_000, high=1_000_000):
    value = params.get(key, default)
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{key} must be a finite number in [{low}, {high}]")
    return float(value)


def _bool(params, key, default):
    value = params.get(key, default)
    if type(value) is not bool:
        raise ValueError(f"{key} must be a boolean")
    return value


def derive_x2_links(cells, max_distance_m=None):
    """Derive undirected X2 neighbor pairs from cell positions."""
    n = len(cells)
    if n < 2:
        return []
    if n <= 3 and max_distance_m is None:
        return [[cells[i]["id"], cells[j]["id"]] for i in range(n) for j in range(i + 1, n)]
    distances = [
        [math.dist(cells[i]["position_m"][:2], cells[j]["position_m"][:2]) for j in range(n)]
        for i in range(n)
    ]
    if max_distance_m is None:
        nearest = [min(d for j, d in enumerate(row) if j != i) for i, row in enumerate(distances)]
        threshold = max(nearest) * 1.25 if nearest else 0.0
    else:
        threshold = float(max_distance_m)
    edges = set()
    for i in range(n):
        for j in range(i + 1, n):
            if distances[i][j] <= threshold + 1e-6:
                edges.add((i, j))
    # Guarantee every cell has at least one neighbor.
    for i in range(n):
        if not any(i in edge for edge in edges):
            j = min((k for k in range(n) if k != i), key=lambda k: distances[i][k])
            edges.add((min(i, j), max(i, j)))
    return [[cells[i]["id"], cells[j]["id"]] for i, j in sorted(edges)]


def _gen_two_cell_line(params):
    spacing = _positive(params, "spacing_m", 60.0)
    cell_class = _cell_class(params, "cell_class", "femto")
    angle = _number(params, "angle_deg", 0.0, -360, 360)
    ox = _number(params, "origin_x_m", 20.0)
    oy = _number(params, "origin_y_m", 30.0)
    rad = math.radians(angle)
    cells = [
        make_cell("cell-0", ox, oy, cell_class),
        make_cell("cell-1", ox + spacing * math.cos(rad), oy + spacing * math.sin(rad), cell_class),
    ]
    resolved = {"spacing_m": spacing, "cell_class": cell_class, "angle_deg": angle,
                "origin_x_m": ox, "origin_y_m": oy}
    return cells, derive_x2_links(cells), {}, resolved


def _gen_triangle_3(params):
    isd = _positive(params, "isd_m", 200.0)
    cell_class = _cell_class(params, "cell_class", "micro")
    cx = _number(params, "center_x_m", 200.0)
    cy = _number(params, "center_y_m", 200.0)
    rotation = _number(params, "rotation_deg", 90.0, -360, 360)
    radius = isd / math.sqrt(3.0)
    cells = []
    for i in range(3):
        theta = math.radians(rotation + i * 120.0)
        cells.append(make_cell(f"cell-{i}", cx + radius * math.cos(theta), cy + radius * math.sin(theta), cell_class))
    resolved = {"isd_m": isd, "cell_class": cell_class, "center_x_m": cx,
                "center_y_m": cy, "rotation_deg": rotation}
    return cells, derive_x2_links(cells), {}, resolved


def _gen_hex_7(params):
    isd = _positive(params, "isd_m", 500.0)
    cell_class = _cell_class(params, "cell_class", "macro")
    cx = _number(params, "center_x_m", 600.0)
    cy = _number(params, "center_y_m", 600.0)
    cells = [make_cell("hex-0", cx, cy, cell_class)]
    for i in range(6):
        theta = math.radians(i * 60.0)
        cells.append(make_cell(f"hex-{i + 1}", cx + isd * math.cos(theta), cy + isd * math.sin(theta), cell_class))
    resolved = {"isd_m": isd, "cell_class": cell_class, "center_x_m": cx, "center_y_m": cy}
    return cells, derive_x2_links(cells, max_distance_m=isd * 1.05), {}, resolved


def _gen_grid(params):
    rows = _int_range(params, "rows", 2, 1, 20)
    cols = _int_range(params, "cols", 2, 1, 20)
    if rows * cols < 2:
        raise ValueError("grid requires at least 2 cells")
    sx = _positive(params, "spacing_x_m", 200.0)
    sy = _positive(params, "spacing_y_m", 200.0)
    cell_class = _cell_class(params, "cell_class", "micro")
    cells = []
    for r in range(rows):
        for c in range(cols):
            cells.append(make_cell(f"grid-{r}-{c}", c * sx, r * sy, cell_class))
    max_step = max(sx, sy) * 1.05
    resolved = {"rows": rows, "cols": cols, "spacing_x_m": sx, "spacing_y_m": sy, "cell_class": cell_class}
    return cells, derive_x2_links(cells, max_distance_m=max_step), {}, resolved


def _gen_highway_roadside(params):
    length = _positive(params, "road_length_m", 600.0)
    spacing = _positive(params, "spacing_m", 200.0)
    setback = _positive(params, "setback_m", 20.0)
    staggered = _bool(params, "staggered", True)
    cell_class = _cell_class(params, "cell_class", "micro")
    count = max(2, int(length // spacing) + 1)
    if count > 100:
        raise ValueError("highway-roadside generates at most 100 cells")
    road_y = 100.0
    cells = []
    for i in range(count):
        x = min(i * spacing, length)
        side = 1.0 if (not staggered or i % 2 == 0) else -1.0
        cells.append(make_cell(f"road-{i}", x, road_y + side * setback, cell_class))
    x2 = [[cells[i]["id"], cells[i + 1]["id"]] for i in range(len(cells) - 1)]
    layout = {
        "roads": [{"points_m": [[0.0, road_y], [_round(length), road_y]], "width_m": 14.0}],
    }
    resolved = {"road_length_m": length, "spacing_m": spacing, "setback_m": setback,
                "staggered": staggered, "cell_class": cell_class}
    return cells, x2, layout, resolved


def _gen_urban_street_hetnet(params):
    block_size = _positive(params, "block_size_m", 100.0)
    street_width = _positive(params, "street_width_m", 20.0)
    blocks_x = _int_range(params, "blocks_x", 2, 1, 6)
    blocks_y = _int_range(params, "blocks_y", 2, 1, 6)
    include_micro = _bool(params, "include_micro", True)
    pitch = block_size + street_width
    total_x = blocks_x * pitch + street_width
    total_y = blocks_y * pitch + street_width
    buildings = []
    for bx in range(blocks_x):
        for by in range(blocks_y):
            buildings.append({
                "x_m": _round(street_width + bx * pitch),
                "y_m": _round(street_width + by * pitch),
                "width_m": _round(block_size),
                "height_m": _round(block_size),
            })
    roads = []
    for ix in range(blocks_x + 1):
        rx = _round(street_width / 2.0 + ix * pitch)
        roads.append({"points_m": [[rx, 0.0], [rx, _round(total_y)]], "width_m": _round(street_width)})
    for iy in range(blocks_y + 1):
        ry = _round(street_width / 2.0 + iy * pitch)
        roads.append({"points_m": [[0.0, ry], [_round(total_x), ry]], "width_m": _round(street_width)})

    cells = [make_cell("macro-0", total_x / 2.0, total_y / 2.0, "macro")]
    if include_micro:
        idx = 0
        skip_corners = blocks_x >= 2 or blocks_y >= 2
        for ix in range(blocks_x + 1):
            for iy in range(blocks_y + 1):
                is_corner = ix in (0, blocks_x) and iy in (0, blocks_y)
                if (ix + iy) % 2 == 0 and not (skip_corners and is_corner):
                    x = street_width / 2.0 + ix * pitch
                    y = street_width / 2.0 + iy * pitch
                    if math.hypot(x - total_x / 2.0, y - total_y / 2.0) < 1.0:
                        x += street_width * 0.4
                    cells.append(make_cell(f"micro-{idx}", x, y, "micro"))
                    idx += 1
    if len(cells) < 2:
        cells.append(make_cell("macro-1", total_x * 0.75, total_y * 0.75, "macro"))
    layout = {"roads": roads, "buildings": buildings}
    resolved = {"block_size_m": block_size, "street_width_m": street_width,
                "blocks_x": blocks_x, "blocks_y": blocks_y, "include_micro": include_micro}
    return cells, derive_x2_links(cells, max_distance_m=pitch * 1.5), layout, resolved


def _gen_indoor_office(params):
    length = _positive(params, "length_m", 80.0)
    width = _positive(params, "width_m", 30.0)
    cell_count = _int_range(params, "cell_count", 3, 2, 20)
    cell_class = _cell_class(params, "cell_class", "femto")
    step = length / cell_count
    cells = [
        make_cell(f"indoor-{i}", (i + 0.5) * step, width / 2.0, cell_class)
        for i in range(cell_count)
    ]
    x2 = [[cells[i]["id"], cells[i + 1]["id"]] for i in range(len(cells) - 1)]
    corridor_y = width / 2.0
    room_depth = max(2.0, width * 0.35)
    buildings = [
        {"x_m": 0.0, "y_m": 0.0, "width_m": _round(length), "height_m": _round(room_depth)},
        {"x_m": 0.0, "y_m": _round(width - room_depth), "width_m": _round(length), "height_m": _round(room_depth)},
    ]
    roads = [{"points_m": [[0.0, _round(corridor_y)], [_round(length), _round(corridor_y)]],
              "width_m": _round(max(2.0, width - 2 * room_depth))}]
    layout = {"roads": roads, "buildings": buildings}
    resolved = {"length_m": length, "width_m": width, "cell_count": cell_count, "cell_class": cell_class}
    return cells, x2, layout, resolved


TEMPLATES = {
    "two-cell-line": {
        "name": "Two-cell line",
        "category": "Simple geometric",
        "description": "Two evenly spaced cells along an axis.",
        "generator": _gen_two_cell_line,
        "params": [
            {"key": "spacing_m", "label": "Spacing (m)", "type": "number", "default": 60.0},
            {"key": "cell_class", "label": "Cell class", "type": "select", "choices": list(CELL_CLASSES), "default": "femto"},
            {"key": "angle_deg", "label": "Angle (deg)", "type": "number", "default": 0.0},
            {"key": "origin_x_m", "label": "Origin X (m)", "type": "number", "default": 20.0},
            {"key": "origin_y_m", "label": "Origin Y (m)", "type": "number", "default": 30.0},
        ],
    },
    "triangle-3": {
        "name": "Equilateral triangle (3 cells)",
        "category": "Simple geometric",
        "description": "Three cell towers spaced evenly at the vertices of an equilateral triangle.",
        "generator": _gen_triangle_3,
        "params": [
            {"key": "isd_m", "label": "Inter-site distance (m)", "type": "number", "default": 200.0},
            {"key": "cell_class", "label": "Cell class", "type": "select", "choices": list(CELL_CLASSES), "default": "micro"},
            {"key": "center_x_m", "label": "Center X (m)", "type": "number", "default": 200.0},
            {"key": "center_y_m", "label": "Center Y (m)", "type": "number", "default": 200.0},
            {"key": "rotation_deg", "label": "Rotation (deg)", "type": "number", "default": 90.0},
        ],
    },
    "hex-7": {
        "name": "Hexagonal 1-ring (7 cells)",
        "category": "Simple geometric",
        "description": "One center cell surrounded by a 6-cell hexagonal ring.",
        "generator": _gen_hex_7,
        "params": [
            {"key": "isd_m", "label": "Inter-site distance (m)", "type": "number", "default": 500.0},
            {"key": "cell_class", "label": "Cell class", "type": "select", "choices": list(CELL_CLASSES), "default": "macro"},
            {"key": "center_x_m", "label": "Center X (m)", "type": "number", "default": 600.0},
            {"key": "center_y_m", "label": "Center Y (m)", "type": "number", "default": 600.0},
        ],
    },
    "grid": {
        "name": "Rectangular grid",
        "category": "Simple geometric",
        "description": "Regular R x C lattice of cells for coverage and scale sweeps.",
        "generator": _gen_grid,
        "params": [
            {"key": "rows", "label": "Rows", "type": "integer", "default": 2},
            {"key": "cols", "label": "Columns", "type": "integer", "default": 2},
            {"key": "spacing_x_m", "label": "X spacing (m)", "type": "number", "default": 200.0},
            {"key": "spacing_y_m", "label": "Y spacing (m)", "type": "number", "default": 200.0},
            {"key": "cell_class", "label": "Cell class", "type": "select", "choices": list(CELL_CLASSES), "default": "micro"},
        ],
    },
    "highway-roadside": {
        "name": "Highway / roadside",
        "category": "Realistic",
        "description": "Macro or micro cells placed along a road with configurable setback and staggering.",
        "generator": _gen_highway_roadside,
        "params": [
            {"key": "road_length_m", "label": "Road length (m)", "type": "number", "default": 600.0},
            {"key": "spacing_m", "label": "Tower spacing (m)", "type": "number", "default": 200.0},
            {"key": "setback_m", "label": "Road setback (m)", "type": "number", "default": 20.0},
            {"key": "staggered", "label": "Staggered sides", "type": "boolean", "default": True},
            {"key": "cell_class", "label": "Cell class", "type": "select", "choices": ["macro", "micro", "pico"], "default": "micro"},
        ],
    },
    "urban-street-hetnet": {
        "name": "Urban street HetNet",
        "category": "Realistic",
        "description": "Manhattan-style city blocks with rooftop macro coverage and street-level micro cells.",
        "generator": _gen_urban_street_hetnet,
        "params": [
            {"key": "block_size_m", "label": "Block size (m)", "type": "number", "default": 100.0},
            {"key": "street_width_m", "label": "Street width (m)", "type": "number", "default": 20.0},
            {"key": "blocks_x", "label": "Blocks X", "type": "integer", "default": 2},
            {"key": "blocks_y", "label": "Blocks Y", "type": "integer", "default": 2},
            {"key": "include_micro", "label": "Include street micro cells", "type": "boolean", "default": True},
        ],
    },
    "indoor-office": {
        "name": "Indoor office / corridor",
        "category": "Realistic",
        "description": "Ceiling-mounted femto or pico cells along an indoor corridor flanked by office rooms.",
        "generator": _gen_indoor_office,
        "params": [
            {"key": "length_m", "label": "Corridor length (m)", "type": "number", "default": 80.0},
            {"key": "width_m", "label": "Floor width (m)", "type": "number", "default": 30.0},
            {"key": "cell_count", "label": "Cell count", "type": "integer", "default": 3},
            {"key": "cell_class", "label": "Cell class", "type": "select", "choices": ["femto", "pico"], "default": "femto"},
        ],
    },
}


def list_templates():
    return [
        {
            "id": template_id,
            "name": spec["name"],
            "category": spec["category"],
            "description": spec["description"],
            "params": spec["params"],
        }
        for template_id, spec in TEMPLATES.items()
    ]


def generate_topology(template_id, params=None):
    if template_id not in TEMPLATES:
        raise ValueError(f"Unknown topology template: {template_id!r}")
    params = {} if params is None else dict(params)
    allowed = {item["key"] for item in TEMPLATES[template_id]["params"]}
    extra = set(params) - allowed
    if extra:
        raise ValueError(f"Unexpected template parameters: {sorted(extra)}")
    cells, x2_links, layout, resolved = TEMPLATES[template_id]["generator"](params)
    topology = {"template": template_id, "params": resolved}
    if layout:
        topology["layout"] = layout
    return {"cells": cells, "x2_links": x2_links, "topology": topology}


def apply_topology(scenario, template_id, params=None):
    """Return a copy of scenario with cells, x2_links, and topology replaced by the template."""
    updated = copy.deepcopy(scenario)
    generated = generate_topology(template_id, params)
    updated["cells"] = generated["cells"]
    updated["x2_links"] = generated["x2_links"]
    updated["topology"] = generated["topology"]
    cell_ids = {cell["id"] for cell in updated["cells"]}
    for ue in updated["ues"]:
        if ue.get("serving_cell") not in cell_ids:
            nearest = min(updated["cells"], key=lambda c: math.dist(c["position_m"][:2], ue["position_m"][:2]))
            ue["serving_cell"] = nearest["id"]
    return updated
