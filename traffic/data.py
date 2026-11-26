"""Generate a repeatable synthetic sensor history. No external data or services."""
import argparse
import csv
import math
import random
from dataclasses import astuple
from datetime import date, timedelta
from pathlib import Path

from .network import NODES, ROADS, routes

DATA = Path(__file__).resolve().parents[1] / 'data'
TYPES = ('car', 'motorcycle', 'bus', 'truck')
WEIGHTS = (1.0, 0.5, 2.5, 2.0)  # passenger-car equivalents (PCU)
PERIODS = {'Quiet morning': 360, 'Morning rush': 495, 'Midday': 750, 'Evening rush': 1035}


def pcu(counts):
    return sum(n * weight for n, weight in zip(counts, WEIGHTS))


def background(road, minute, weekday=0, multiplier=1.0):
    """Ambient occupancy, shared by both directions; changes on the sim clock."""
    hour = (minute % 1440) / 60
    peak = max(math.exp(-((hour - 8.25) / 1.45) ** 2), math.exp(-((hour - 17.25) / 1.7) ** 2))
    if weekday >= 5:
        peak *= 0.52
    rush = {'shortcut': 1.24, 'main': .62, 'local': .78, 'bypass': .32}[road.kind]
    ripple = .05 * math.sin(minute / 17 + int(road.id[1:]))
    volume = road.capacity_pcu * max(.05, (.19 + peak * rush + ripple) * multiplier)
    # Fractions of PCU, not fractions of the vehicle headcount.
    return tuple(round(volume * share / weight) for share, weight in zip((.68, .10, .12, .10), WEIGHTS))


def traversal_minutes(road, counts):
    """Simulator's ground truth, never called by the ML predictor."""
    u = pcu(counts) / road.capacity_pcu
    friction = {'shortcut': .79, 'local': .69, 'main': .51, 'bypass': .43}[road.kind]
    return road.free_min * (1 + friction * u ** 2)


def write_csv(path, columns, rows):
    with path.open('w', newline='', encoding='utf-8') as out:
        writer = csv.writer(out)
        writer.writerow(columns)
        writer.writerows(rows)


def observations(seed, days):
    rng = random.Random(seed)
    start = date(2025, 1, 6)
    for index in range(days):
        day = start + timedelta(days=index)
        daily = rng.uniform(.8, 1.2)
        for hour in range(24):
            for road in ROADS.values():
                demand = daily * rng.uniform(.65, 1.48)
                if rng.random() < .06:  # temporary heavy demand in the history
                    demand += rng.uniform(.65, 2.2)
                counts = background(road, hour * 60, day.weekday(), demand)
                measured = max(road.free_min, traversal_minutes(road, counts) + rng.gauss(0, .09))
                yield (day.isoformat(), hour, day.weekday(), road.id, road.kind, road.km,
                       road.speed_kph, road.capacity_pcu, *counts, round(measured, 4))


def generate(directory=DATA, seed=42, days=35):
    if days < 7:
        raise ValueError('Generate at least 7 days for a chronological holdout.')
    directory.mkdir(parents=True, exist_ok=True)
    write_csv(directory / 'junctions.csv', ('id', 'name', 'map_x', 'map_y'), (astuple(n) for n in NODES.values()))
    write_csv(directory / 'roads.csv', ('id', 'name', 'from', 'to', 'class', 'km', 'speed_kph', 'capacity_pcu'),
              (astuple(r)[:-1] for r in ROADS.values()))
    write_csv(directory / 'routes.csv', ('id', 'origin', 'destination', 'road_ids', 'km', 'free_flow_min'),
              ((r.id, a, b, '|'.join(r.roads), round(r.km, 2), round(r.free_min, 4))
               for a in NODES for b in NODES if a != b for r in routes(a, b)))
    write_csv(directory / 'traffic_history.csv',
              ('date', 'hour', 'weekday', 'road_id', 'class', 'km', 'speed_kph', 'capacity_pcu', *TYPES, 'travel_min'),
              observations(seed, days))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--days', type=int, default=35)
    parser.add_argument('--output', type=Path, default=DATA)
    args = parser.parse_args()
    generate(args.output, args.seed, args.days)
    print(f'Wrote four datasets to {args.output}')
