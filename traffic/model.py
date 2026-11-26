"""Learn a monotone travel-time curve for each street class from historical CSV rows."""
import csv
import json
import math

import numpy as np
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error

from .data import DATA, TYPES, pcu

CLASSES = ('main', 'shortcut', 'bypass', 'local')


def features(kind, capacity, counts, hour):
    u = pcu(counts) / capacity
    # Nonnegative basis functions let learned delay grow monotonically with load.
    row = [1.0, u, (1 + math.cos((hour - 8) * math.tau / 24)) / 2]
    for group in CLASSES:
        row.extend((u ** 2, u) if kind == group else (0., 0.))
    return row


class TravelModel:
    def __init__(self, estimator, metrics):
        self.estimator = estimator
        self.metrics = metrics

    def minutes(self, road, counts, hour):
        return self.minutes_many([(road, counts)], hour)[0]

    def minutes_many(self, samples, hour):
        rows = [features(road.kind, road.capacity_pcu, counts, hour) for road, counts in samples]
        delays = self.estimator.predict(rows)
        return [float(road.free_min * (1 + max(0, delay))) for (road, _), delay in zip(samples, delays)]


def train(path=DATA / 'traffic_history.csv'):
    with path.open(newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    days = sorted({row['date'] for row in rows})
    if len(days) < 2:
        raise ValueError('Model training needs observations from at least two days.')
    boundary = days[max(1, int(len(days) * .8))]
    inputs, actual, free = [], [], []
    for row in rows:
        counts = tuple(int(row[k]) for k in TYPES)
        inputs.append(features(row['class'], float(row['capacity_pcu']), counts, int(row['hour'])))
        actual.append(float(row['travel_min']))
        free.append(60 * float(row['km']) / float(row['speed_kph']))
    x, y, ff = np.array(inputs), np.array(actual), np.array(free)
    holdout = np.array([r['date'] >= boundary for r in rows])
    # Fit fractional delay rather than raw minutes so longer roads scale naturally.
    est = LinearRegression(positive=True, fit_intercept=False).fit(x[~holdout], (y / ff - 1)[~holdout])
    predicted = ff[holdout] * (1 + est.predict(x[holdout]))
    return TravelModel(est, {
        'history_rows': len(rows), 'train_rows': int((~holdout).sum()), 'test_rows': int(holdout.sum()),
        'train_end': days[days.index(boundary) - 1], 'test_start': boundary, 'test_end': days[-1],
        'mae_min': float(mean_absolute_error(y[holdout], predicted)),
        'free_flow_mae_min': float(mean_absolute_error(y[holdout], ff[holdout])),
    })


if __name__ == '__main__':
    print(json.dumps(train().metrics, indent=2))
