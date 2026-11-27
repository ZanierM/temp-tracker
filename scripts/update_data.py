#!/usr/bin/env python3
"""
Fetch global temperature data from official sources, put every dataset on the
same 1850-1900 (pre-industrial) baseline, work out headline metrics and write
data/data.json for the website.

Standard library only, so GitHub Actions needs no installs.
Each source has fallbacks. If a source fails, the last good copy in
data/data.json is kept, so the site never goes blank.
"""
import csv
import datetime as dt
import io
import json
import os
import re
import statistics
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "data.json")
NOW = dt.datetime.now(dt.timezone.utc)
YEAR = NOW.year

PRE_START, PRE_END = 1850, 1900      # pre-industrial reference period
ALIGN_START, ALIGN_END = 1991, 2020  # period used to align datasets that start after 1850
ERA5_PI_OFFSET = 0.88                # C3S: 1991-2020 is 0.88 °C above 1850-1900

MIRROR = "https://raw.githubusercontent.com/datasets/global-temp/main/data/monthly.csv"


def get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "global-temperature-tracker (GitHub Actions)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def first_ok(name, attempts):
    """attempts: list of (url, parser). Returns (series, url) or (None, None)."""
    for url, parser in attempts:
        try:
            series = parser(get(url))
            if series and len(series) > 100:
                print(f"  ok   {name}: {url} ({len(series)} rows, latest {max(series)})")
                return series, url
            print(f"  thin {name}: {url}")
        except Exception as e:  # noqa: BLE001
            print(f"  fail {name}: {url} -> {e}")
    return None, None


# ---------- parsers: each returns {"YYYY-MM": anomaly} ----------

def parse_hadcrut(text):
    out = {}
    for row in csv.reader(io.StringIO(text)):
        if row and re.match(r"^\d{4}-\d{2}$", row[0].strip()):
            out[row[0].strip()] = float(row[1])
    return out


def parse_noaa(text):
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(\d{4})(\d{2})\s*,\s*(-?\d+\.?\d*)", line)
        if m:
            out[f"{m.group(1)}-{m.group(2)}"] = float(m.group(3))
    return out


def parse_gistemp(text):
    out = {}
    for row in csv.reader(io.StringIO(text)):
        if row and re.match(r"^\d{4}$", row[0].strip()):
            y = row[0].strip()
            for i in range(12):
                v = row[i + 1].strip()
                if v and "*" not in v:
                    out[f"{y}-{i + 1:02d}"] = float(v)
    return out


def parse_berkeley(text):
    out = {}
    for line in text.splitlines():
        if line.startswith("%") or not line.strip():
            continue
        p = line.split()
        if len(p) < 3:
            continue
        try:
            y, m, a = int(p[0]), int(p[1]), p[2]
        except ValueError:
            continue
        key = f"{y}-{m:02d}"
        if key in out:      # second block (sea-ice variant) starts: stop
            break
        if a.lower() != "nan":
            out[key] = float(a)
    return out


def parse_mirror(source):
    def p(text):
        out = {}
        for row in csv.DictReader(io.StringIO(text)):
            if row.get("Source") == source:
                out[row["Year"][:7]] = float(row["Mean"])
        return out
    return p


# ---------- sources ----------

def fetch_temperature_sets():
    sets = {}
    print("Temperature datasets")
    s, u = first_ok("HadCRUT5", [
        ("https://www.metoffice.gov.uk/hadobs/hadcrut5/data/HadCRUT.5.1.0.0/analysis/diagnostics/HadCRUT.5.1.0.0.analysis.summary_series.global.monthly.csv", parse_hadcrut),
        ("https://www.metoffice.gov.uk/hadobs/hadcrut5/data/HadCRUT.5.0.2.0/analysis/diagnostics/HadCRUT.5.0.2.0.analysis.summary_series.global.monthly.csv", parse_hadcrut),
    ])
    if s:
        sets["HadCRUT5"] = {"series": s, "url": u, "org": "Met Office Hadley Centre / UEA"}

    s, u = first_ok("NOAAGlobalTemp", [
        (f"https://www.ncei.noaa.gov/access/monitoring/global-time-series/globe/land_ocean/1/0/1850-{YEAR}/data.csv", parse_noaa),
        (f"https://www.ncei.noaa.gov/access/monitoring/global-time-series/globe/land_ocean/all/1/1850-{YEAR}/data.csv", parse_noaa),
        (MIRROR, parse_mirror("GCAG")),
    ])
    if s:
        sets["NOAAGlobalTemp"] = {"series": s, "url": u, "org": "NOAA NCEI"}

    s, u = first_ok("GISTEMP", [
        ("https://data.giss.nasa.gov/gistemp/tabledata_v4/GLB.Ts+dSST.csv", parse_gistemp),
        (MIRROR, parse_mirror("GISTEMP")),
    ])
    if s:
        sets["GISTEMP"] = {"series": s, "url": u, "org": "NASA GISS"}

    s, u = first_ok("Berkeley Earth", [
        ("https://berkeley-earth-temperature.s3.us-west-1.amazonaws.com/Global/Land_and_Ocean_complete.txt", parse_berkeley),
    ])
    if s:
        sets["Berkeley Earth"] = {"series": s, "url": u, "org": "Berkeley Earth"}
    return sets


def fetch_era5_daily():
    """Copernicus Climate Pulse: near-real-time daily global air temperature."""
    print("ERA5 daily")
    url = "https://sites.ecmwf.int/data/climatepulse/data/series/era5_daily_series_2t_global.csv"
    try:
        lines = [l for l in get(url).splitlines() if l.strip() and not l.startswith("#")]
        rows = list(csv.DictReader(lines))
        ano_col = next(c for c in rows[0] if c.lower().startswith("ano_91"))
        abs_col = next((c for c in rows[0] if c.strip().lower() in ("2t", "t2m")), None)
        last = rows[-1]
        last30 = [float(r[ano_col]) for r in rows[-30:]]
        res = {
            "date": last["date"][:10],
            "anomaly_pi": round(float(last[ano_col]) + ERA5_PI_OFFSET, 2),
            "absolute_c": round(float(last[abs_col]), 2) if abs_col else None,
            "last30_pi": round(statistics.mean(last30) + ERA5_PI_OFFSET, 2),
            "url": url,
        }
        print(f"  ok   {res}")
        return res
    except Exception as e:  # noqa: BLE001
        print(f"  fail ERA5 daily -> {e}")
        return None


def fetch_co2():
    print("CO2")
    def p_gml(text):
        out = {}
        for row in csv.reader(l for l in text.splitlines() if l and not l.startswith("#")):
            if re.match(r"^\d{4}$", row[0].strip()):
                out[f"{int(row[0]):04d}-{int(row[1]):02d}"] = float(row[3])
        return out
    def p_mirror(text):
        return {r["Date"][:7]: float(r["Average"]) for r in csv.DictReader(io.StringIO(text)) if float(r["Average"]) > 0}
    s, u = first_ok("CO2", [
        ("https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_mm_mlo.csv", p_gml),
        ("https://raw.githubusercontent.com/datasets/co2-ppm/main/data/co2-mm-mlo.csv", p_mirror),
    ])
    if not s:
        return None
    k = max(s)
    y, m = k.split("-")
    prev = f"{int(y) - 1}-{m}"
    return {"month": k, "ppm": round(s[k], 1),
            "change_1y": round(s[k] - s[prev], 1) if prev in s else None,
            "preindustrial": 280, "url": u}


def fetch_enso():
    print("ENSO")
    url = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"
    try:
        rows = [l.split() for l in get(url).splitlines()[1:] if l.strip()]
        season, year, _, anom = rows[-1]
        a = float(anom)
        state = "El Niño" if a >= 0.5 else "La Niña" if a <= -0.5 else "Neutral"
        res = {"season": season, "year": int(year), "oni": a, "state": state, "url": url}
        print(f"  ok   {res}")
        return res
    except Exception as e:  # noqa: BLE001
        print(f"  fail ENSO -> {e}")
        return None


# ---------- maths ----------

def mean_between(series, y0, y1):
    vals = [v for k, v in series.items() if y0 <= int(k[:4]) <= y1]
    return statistics.mean(vals) if len(vals) >= 12 * (y1 - y0 + 1) * 0.9 else None


def rebaseline(sets):
    """Put every dataset on 1850-1900. Datasets without full 1850-1900 coverage are
    aligned to the mean of the long datasets over 1991-2020 (the WMO approach)."""
    long_sets = {}
    for name, d in sets.items():
        base = mean_between(d["series"], PRE_START, PRE_END)
        if base is not None:
            long_sets[name] = {k: v - base for k, v in d["series"].items()}
    if not long_sets:
        raise SystemExit("No dataset covers 1850-1900; cannot rebaseline.")
    ref_align = statistics.mean(mean_between(s, ALIGN_START, ALIGN_END) for s in long_sets.values())
    out = {}
    for name, d in sets.items():
        if name in long_sets:
            out[name] = long_sets[name]
        else:
            off = mean_between(d["series"], ALIGN_START, ALIGN_END)
            out[name] = {k: v - off + ref_align for k, v in d["series"].items()}
    return out


def linfit(xs, ys):
    mx, my = statistics.mean(xs), statistics.mean(ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    return slope, my - slope * mx


MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


def build(sets, era5, co2, enso):
    pi = rebaseline({k: v for k, v in sets.items()})
    names = list(pi)

    # consensus monthly series = mean of whatever datasets report that month
    all_months = sorted(set().union(*[set(s) for s in pi.values()]))
    monthly = {}
    for k in all_months:
        vals = [pi[n][k] for n in names if k in pi[n]]
        monthly[k] = (statistics.mean(vals), len(vals))

    # trust the latest month only if at least 2 datasets have it (or only 1 dataset exists)
    # (datasets more than 4 months behind the freshest one are treated as stale)
    def idx(k): return int(k[:4]) * 12 + int(k[5:])
    freshest = max(idx(max(pi[n])) for n in names)
    fresh = [n for n in names if idx(max(pi[n])) >= freshest - 4]
    need = min(2, len(fresh))
    reported = [k for k in all_months if sum(k in pi[n] for n in fresh) >= need]
    latest = reported[-1]
    ly, lm = int(latest[:4]), int(latest[5:])

    # annual consensus (complete years only)
    annual = {}
    for y in range(1850, ly + 1):
        ks = [f"{y}-{m:02d}" for m in range(1, 13)]
        if all(k in monthly for k in ks) and f"{y}-12" <= latest:
            annual[y] = statistics.mean(monthly[k][0] for k in ks)
    per_set_annual = {}
    for n in names:
        per_set_annual[n] = {}
        for y in range(1850, ly + 1):
            ks = [f"{y}-{m:02d}" for m in range(1, 13)]
            if all(k in pi[n] for k in ks):
                per_set_annual[n][y] = round(statistics.mean(pi[n][k] for k in ks), 3)

    last12_keys = [k for k in reported][-12:]
    last12 = statistics.mean(monthly[k][0] for k in last12_keys)
    latest_val = monthly[latest][0]

    same_month = sorted(((monthly[f"{y}-{lm:02d}"][0], y) for y in range(1850, ly + 1)
                         if f"{y}-{lm:02d}" in monthly), reverse=True)
    rank = [y for _, y in same_month].index(ly) + 1

    ytd_keys = [f"{ly}-{m:02d}" for m in range(1, lm + 1)]
    ytd = statistics.mean(monthly[k][0] for k in ytd_keys)
    prev_ytd = statistics.mean(monthly[f"{ly-1}-{m:02d}"][0] for m in range(1, lm + 1))

    yrs = [y for y in annual if y >= ly - 30]
    slope, icpt = linfit(yrs, [annual[y] for y in yrs])
    long_term_now = slope * (ly + 0.5) + icpt          # trend value today
    years_to_15 = (1.5 - long_term_now) / slope if slope > 0 else None
    avg20 = statistics.mean(annual[y] for y in annual if y > max(annual) - 20)

    warmest = sorted(annual.items(), key=lambda kv: -kv[1])[:5]

    # records in the last 36 months: months that were the warmest for that calendar month at the time
    record_months = 0
    for k in reported[-36:]:
        y, m = int(k[:4]), k[5:]
        prior = [monthly[f"{yy}-{m}"][0] for yy in range(1850, y) if f"{yy}-{m}" in monthly]
        if prior and monthly[k][0] > max(prior):
            record_months += 1

    spread = sorted((round(pi[n][latest], 2), n) for n in names if latest in pi[n])

    # plain-English summary
    month_name = MONTHS[lm - 1]
    rank_txt = "the warmest" if rank == 1 else f"the {ordinal(rank)} warmest"
    summary = (f"{month_name} {ly} was {latest_val:.2f}°C above pre-industrial levels, "
               f"{rank_txt} {month_name} on record. ")
    if lm == 12:
        summary += (f"Overall, {ly} was {annual[ly]:.2f}°C above pre-industrial, "
                    f"{'warmer' if ytd > prev_ytd else 'cooler'} than {ly-1}. ")
    elif ytd > prev_ytd:
        summary += f"So far, {ly} is running {ytd - prev_ytd:.2f}°C warmer than the same months of {ly-1}. "
    else:
        summary += f"So far, {ly} is running {prev_ytd - ytd:.2f}°C cooler than the same months of {ly-1}. "
    if enso:
        summary += {"El Niño": "El Niño conditions are adding extra heat for now.",
                    "La Niña": "La Niña conditions are holding temperatures down a little for now.",
                    "Neutral": "The Pacific is in a neutral state, so there is no El Niño boost."}[enso["state"]]

    return {
        "generated": NOW.strftime("%Y-%m-%dT%H:%MZ"),
        "baseline": "1850-1900",
        "latest_month": latest,
        "latest_month_label": f"{month_name} {ly}",
        "latest_month_anomaly": round(latest_val, 2),
        "latest_month_rank": rank,
        "latest_month_datasets": spread,
        "last12_avg": round(last12, 2),
        "last12_range": [last12_keys[0], last12_keys[-1]],
        "ytd": round(ytd, 2),
        "ytd_prev": round(prev_ytd, 2),
        "trend_per_decade": round(slope * 10, 2),
        "long_term_now": round(long_term_now, 2),
        "avg_last20": round(avg20, 2),
        "year_reach_1_5": round(ly + 0.5 + years_to_15) if years_to_15 and years_to_15 > 0 else None,
        "warmest_years": [[y, round(v, 2)] for y, v in warmest],
        "record_months_last36": record_months,
        "annual": [[y, round(v, 3)] for y, v in sorted(annual.items())],
        "annual_by_dataset": {n: [[y, v] for y, v in sorted(s.items())] for n, s in per_set_annual.items()},
        "this_year_monthly": [[k, round(monthly[k][0], 2)] for k in ytd_keys],
        "era5_daily": era5,
        "co2": co2,
        "enso": enso,
        "summary": summary.strip(),
        "sources": {n: {"org": sets[n]["org"], "url": sets[n]["url"],
                        "latest": max(sets[n]["series"])} for n in names},
    }


def ordinal(n):
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def main():
    old = {}
    if os.path.exists(OUT):
        with open(OUT) as f:
            old = json.load(f)
    sets = fetch_temperature_sets()
    if not sets:
        print("No temperature data reached; keeping previous data.json")
        return 0
    era5, co2, enso = fetch_era5_daily(), fetch_co2(), fetch_enso()
    data = build(sets, era5 or old.get("era5_daily"), co2 or old.get("co2"), enso or old.get("enso"))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
    print(f"Wrote {OUT}: latest {data['latest_month_label']} = {data['latest_month_anomaly']} °C, "
          f"12-mo {data['last12_avg']} °C")
    return 0


if __name__ == "__main__":
    sys.exit(main())
