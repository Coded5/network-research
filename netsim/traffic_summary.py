"""Across-seed statistics of per-seed traffic.json contents."""

import math

# Two-sided 95% Student t critical values, df 1..30.
T95 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
       2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
       2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)


def t95(df):
    return T95[df-1] if df <= 30 else 1.96


def stats(values):
    """Mean, sample std, min, max and 95% CI half-width; the interval is None for one value."""
    n = len(values)
    mean = math.fsum(values)/n
    std = math.sqrt(math.fsum((v-mean)**2 for v in values)/(n-1)) if n > 1 else None
    return dict(n=n, mean=mean, std=std, min=min(values), max=max(values),
                ci95_half_width=t95(n-1)*std/math.sqrt(n) if n > 1 else None)


def summarize_seeds(per_seed):
    """per_seed: {seed: traffic.json contents}. Classes are matched by (name, direction)."""
    seeds = list(per_seed)
    groups = {}
    for seed in seeds:
        for cls in per_seed[seed]["classes"]:
            groups.setdefault((cls["name"], cls["direction"]), {})[seed] = cls
    classes = []
    for (name, direction), rows in groups.items():
        fields = {}
        for field in dict.fromkeys(k for row in rows.values() for k in row):
            if field in ("name", "direction"):
                continue
            raw = [row.get(field) for row in rows.values()]
            raw = [v for v in raw if v is not None]
            if any(isinstance(v, bool) for v in raw):
                entry = dict(n=len(raw), pass_fraction=sum(map(bool, raw))/len(raw)) if raw else dict(n=0)
            else:
                nums = [v for v in raw if isinstance(v, (int, float))]
                entry = stats(nums) if nums else dict(n=0)
            entry["n_missing"] = len(rows) - entry["n"]
            fields[field] = entry
        classes.append(dict(name=name, direction=direction, n_seeds=len(rows),
                            seeds=list(rows), fields=fields))
    return dict(seeds=seeds, n_seeds=len(seeds), classes=classes,
                note="ci95_half_width uses Student t (df=n-1; 1.96 above 30); null with one value")
