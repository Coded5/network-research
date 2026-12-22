"""Analytical downlink estimates, independent of scheduling and recorded UE samples."""

import math

from .obstacles import Propagation, polygons, validate
from .scenario import fields, identifier, integer, number
from .topology import CELL_CLASSES


def _db(power):
    return 10 * math.log10(power) if power > 0 else None


def _point(point, dimensions):
    if not isinstance(point, list) or len(point) != dimensions:
        raise ValueError(f"Expected {dimensions} coordinates")
    for value in point:
        number(value, -10_000_000, 10_000_000)


def coverage(request):
    settings = fields(request, {
        "depth": 1, "resolution": 24, "transmission": True, "absorption": True,
        "obstacles": [], "source": "", "height_m": 1.5, "spacing_m": 2,
        "bounds_m": None, "point_m": None, "preview": False,
    }, ("carrier", "cells"))
    carrier = fields(settings["carrier"], {}, ("id", "frequency_hz", "bandwidth_hz"))
    frequency, bandwidth = carrier["frequency_hz"], carrier["bandwidth_hz"]
    integer(frequency, 400_000_000, 6_000_000_000)
    integer(bandwidth, 180_000, 49_140_000)
    integer(settings["depth"], 0, 2)
    integer(settings["resolution"], 8, 64)
    for key in ("transmission", "absorption", "preview"):
        if type(settings[key]) is not bool:
            raise ValueError(f"Invalid {key}")
    cells = settings["cells"]
    if not isinstance(cells, list) or not 1 <= len(cells) <= 1000:
        raise ValueError("Expected 1–1000 cells")
    ids, transmitters = [], []
    for cell in cells:
        identifier(cell["id"])
        if cell["id"] in ids:
            raise ValueError("Duplicate cell ID")
        ids.append(cell["id"])
        _point(cell["position_m"], 3)
        defaults = CELL_CLASSES.get(cell.get("cell_class"), {})
        power = cell.get("tx_power_dbm", defaults.get("tx_power_dbm", 46))
        gain = cell.get("antenna_gain_dbi", defaults.get("antenna_gain_dbi", 0))
        number(power, -10, 60)
        number(gain, -10, 30)
        transmitters.append((cell["position_m"], 10 ** ((power + gain) / 10)))
    source = settings["source"]
    chosen = ids.index(source) if source else None
    obstacles = validate(settings["obstacles"], set(ids))
    depth, resolution = settings["depth"], settings["resolution"]
    edges = sum(len(poly) for obj in obstacles for poly in polygons(obj, resolution))
    model = Propagation(obstacles, frequency, depth=depth, resolution=resolution,
                        transmission=settings["transmission"], absorption=settings["absorption"])
    noise_mw = 1.380649e-23 * 290 * bandwidth * 1000
    wavelength_factor = (299792458 / (4 * math.pi * frequency)) ** 2

    def sample(rx, paths=False):
        links = [model.link(tx, rx, paths=paths) for tx, _ in transmitters]
        powers = [link["gain"] * tx[1] for link, tx in zip(links, transmitters)]
        i = chosen if chosen is not None else max(range(len(powers)), key=powers.__getitem__)
        link, (tx, eirp) = links[i], transmitters[i]
        signal = powers[i]
        interference = sum(power for j, power in enumerate(powers) if j != i)
        free = eirp * wavelength_factor / max(math.dist(tx, rx), .001) ** 2
        if chosen is None and obstacles:
            free = max(p * wavelength_factor / max(math.dist(pos, rx), .001) ** 2
                       for pos, p in transmitters)
        gain_db = _db(link["gain"])
        result = {
            "cell": i, "power": _db(signal), "path_loss": -gain_db if gain_db is not None else None,
            "interference": _db(interference), "sinr": _db(signal / (interference + noise_mw)),
            "los": int(link["los"]), "direct": _db(link["direct"] * eirp),
            "reflected": _db(link["reflected"] * eirp), "difference": _db(signal / free),
        }
        if paths:
            result.update(paths=link["paths"], count=link["count"], loss_db=link["loss_db"],
                          direct_gain_db=_db(link["direct"]))
        return result

    # Bound the work as well as the image size: a double reflection considers pairs of faces.
    work = len(cells) * max(1, edges ** max(1, depth))
    if work > 500_000:
        raise ValueError("Too many ray paths. Reduce reflection depth or geometry resolution.")
    if settings["point_m"] is not None:
        _point(settings["point_m"], 3)
        return sample(settings["point_m"], paths=True)
    bounds = settings["bounds_m"]
    _point(bounds, 4)
    x, y, right, top = bounds
    width, height = right - x, top - y
    if width <= 0 or height <= 0:
        raise ValueError("Expected a positive coverage area")
    z, spacing = settings["height_m"], settings["spacing_m"]
    number(z, 0, 1_000_000)
    number(spacing, .1, 1_000_000)
    limit = min(16_384, 50_000 // len(cells), 500_000 // work)
    if settings["preview"]:
        limit = min(limit, 600)
    spacing = max(spacing, math.sqrt(width * height / limit))
    while True:
        nx, ny = math.ceil(width / spacing), math.ceil(height / spacing)
        if nx * ny <= limit:
            break
        spacing *= 1.05
    data = {}
    for j in range(ny):
        for i in range(nx):
            rx = [x + (i + .5) * width / nx, top - (j + .5) * height / ny, z]
            for key, value in sample(rx).items():
                data.setdefault(key, []).append(round(value, 5) if value is not None else None)
    return {"nx": nx, "ny": ny, "bounds": bounds, "values": data}
