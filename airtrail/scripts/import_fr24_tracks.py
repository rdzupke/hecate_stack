#!/usr/bin/env python3
"""Attach FlightRadar24 KML tracks to AirTrail flights that have no track.

Matches each KML to a flight by flight number + date (+/-1 day), then upserts a
row into flight_track exactly as AirTrail's own importer does (coordinates are
[lon, lat, alt_m], plus aligned times / groundSpeedKt / trackDeg arrays).

Dry run by default. Use --apply to write.
Usage: import_fr24_tracks.py [--apply] [--dir ~/Downloads] [files...]
"""
import argparse, glob, json, os, re, subprocess, sys
from datetime import datetime, timedelta, timezone

DB = ["docker", "exec", "-i", "airtrail_db", "psql", "-U", "airtrail", "-d", "airtrail", "-v", "ON_ERROR_STOP=1"]


def psql(sql, tuples=False):
    cmd = DB + (["-At"] if tuples else [])
    r = subprocess.run(cmd, input=sql, capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr)
    return r.stdout


def parse_kml(path):
    # Regex parse: FR24 KML is regular, and some Python builds ship without expat.
    s = open(path, encoding="utf-8").read()
    title = re.search(r"<name>(.*?)</name>", s).group(1)  # e.g. "UA717/UAL717"
    coords, times, speed, hdg = [], [], [], []
    for pm in re.findall(r"<Placemark>.*?</Placemark>", s, re.S):
        c = re.search(r"<coordinates>(.*?)</coordinates>", pm)
        w = re.search(r"<when>(.*?)</when>", pm)
        if not c or not w:
            continue
        lon, lat, alt = (float(x) for x in c.group(1).strip().split(","))
        sp = re.search(r"Speed:</b></span> <span>([\d.]+) kt", pm)
        hd = re.search(r"Heading:</b></span> <span>([\d.]+)", pm)
        coords.append([lon, lat, alt])
        times.append(int(datetime.fromisoformat(w.group(1)).timestamp()))
        speed.append(float(sp.group(1)) if sp else 0.0)
        hdg.append(float(hd.group(1)) if hd else 0.0)
    return title.split("/")[0].upper(), coords, times, speed, hdg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--dir", default=os.path.expanduser("~/Downloads"))
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    files = a.files or sorted(glob.glob(os.path.join(a.dir, "*.kml")))

    rows = psql("select f.id, f.date, upper(replace(coalesce(f.flight_number,''),' ','')), t.flight_id is not null "
                "from flight f left join flight_track t on t.flight_id=f.id", True).splitlines()
    flights = [r.split("|") for r in rows]

    for path in files:
        name = os.path.basename(path)
        try:
            fn, coords, times, speed, hdg = parse_kml(path)
        except Exception as e:
            print(f"SKIP {name}: {e}"); continue
        if len(coords) < 2:
            print(f"SKIP {name}: <2 points"); continue
        day = datetime.fromtimestamp(times[0], timezone.utc).date()
        near = {str(day + timedelta(d)) for d in (-1, 0, 1)}
        hits = [f for f in flights if f[2] == fn and f[1] in near]
        if len(hits) != 1:
            print(f"SKIP {name}: {fn} on {day} matched {len(hits)} flights {[h[:2] for h in hits]}"); continue
        fid, fdate, _, has = hits[0]
        if has == "t":
            print(f"SKIP {name}: flight {fid} already has a track"); continue
        print(f"{'WRITE' if a.apply else 'would write'} {name}: {fn} {day} -> flight {fid} ({fdate}), {len(coords)} pts")
        if a.apply:
            track = {"coordinates": coords, "times": times, "groundSpeedKt": speed, "trackDeg": hdg}
            src = re.sub(r"'", "''", name)
            psql(f"insert into flight_track (flight_id, track, source_format, source_name, point_count) "
                 f"values ({int(fid)}, $j${json.dumps(track, separators=(',', ':'))}$j$::jsonb, 'kml', '{src}', {len(coords)}) "
                 f"on conflict (flight_id) do update set track=excluded.track, source_format='kml', "
                 f"source_name=excluded.source_name, point_count=excluded.point_count, updated_at=now()")


main()
