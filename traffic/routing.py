"""Score routes using committed traffic; move vehicles using actual occupancy."""
import heapq
import itertools
import json
from collections import Counter, deque
from dataclasses import dataclass

from .data import PERIODS, TYPES, background, pcu, traversal_minutes
from .network import ROADS, Route, routes


@dataclass
class CarTrip:
    id: int
    path: Route
    predicted: float
    departure: float
    leg: int = 0
    entered: float = 0.
    due: float = 0.
    arrived: float | None = None

    def view(self, now):
        return {'id': self.id, 'nodes': self.path.nodes, 'roads': self.path.roads,
                'predicted': round(self.predicted, 3), 'leg': self.leg,
                'progress': 1. if self.arrived is not None else (now - self.entered) / (self.due - self.entered),
                'actual': None if self.arrived is None else round(self.arrived - self.departure, 3)}


def with_vehicle(counts, vehicle):
    return tuple(n + int(i == vehicle) for i, n in enumerate(counts))


class Simulation:
    def __init__(self, model, period='Quiet morning'):
        self.model = model
        self.period = period
        self.now = PERIODS[period]
        self.occupied = {r: [0] * len(TYPES) for r in ROADS}
        self.committed = {r: [0] * len(TYPES) for r in ROADS}
        self.trip_ids = itertools.count(1)
        self.trips = {}
        self.receipts = deque(maxlen=10)
        self.events = []  # exit time, tie breaker, path, leg, vehicle, departure, optional trip
        self.serial = itertools.count()
        self.sent = self.finished = 0
        self.total_time = self.total_delay = 0.
        self.queues = {}  # road -> (cars at start, start minute)

    def extra_cars(self, road_id):
        if road_id not in self.queues:
            return 0
        cars, start = self.queues[road_id]
        return max(0, cars - 3 * int(self.now - start))

    def add_traffic(self, road_id):
        if road_id not in ROADS:
            raise ValueError('Unknown road.')
        # Topping up an active queue must not postpone its next departure.
        cars, start = self.queues[road_id] if self.extra_cars(road_id) else (0, self.now)
        self.queues[road_id] = (cars + 24, start)

    def clear_traffic(self, road_id=None):
        if road_id is None:
            self.queues.clear()
        else:
            self.queues.pop(road_id, None)

    def _counts(self, road, extras, include_buildup=True):
        ambient = list(background(road, self.now, int(self.now // 1440) % 7))
        if include_buildup:
            ambient[TYPES.index('car')] += self.extra_cars(road.id)
        return tuple(a + b for a, b in zip(ambient, extras[road.id]))

    def estimate(self, origin, destination, vehicle='car', *, include_buildup=True):
        kind = TYPES.index(vehicle)
        counts = {r.id: self._counts(r, self.committed, include_buildup) for r in ROADS.values()}
        samples = [(r, with_vehicle(counts[r.id], kind)) for r in ROADS.values()]
        costs = dict(zip(ROADS, self.model.minutes_many(samples, int(self.now // 60) % 24)))
        options = [(p, sum(costs[r] for r in p.roads)) for p in routes(origin, destination)]
        return sorted(options, key=lambda pair: (pair[1], pair[0].km, pair[0].id)), counts, costs

    def _enter(self, path, leg, kind, departure, trip):
        r = ROADS[path.roads[leg]]
        self.occupied[r.id][kind] += 1
        # Actual journey timing uses only vehicles physically on this road at entry.
        due = self.now + traversal_minutes(r, self._counts(r, self.occupied))
        if trip is not None:
            trip.leg, trip.entered, trip.due = leg, self.now, due
        heapq.heappush(self.events, (due, next(self.serial), path, leg, kind, departure, trip))

    def send_car(self, origin, destination):
        path, predicted = self.estimate(origin, destination, 'car')[0][0]
        trip = CarTrip(next(self.trip_ids), path, predicted, self.now)
        self.trips[trip.id] = trip
        self._depart(path, 'car', trip)
        return trip

    def dispatch(self, origin, destination, vehicle='car', policy='adaptive'):
        if policy == 'adaptive':
            path = self.estimate(origin, destination, vehicle)[0][0][0]
        elif policy == 'distance':
            path = routes(origin, destination)[0]
        else:
            raise ValueError('Unknown routing policy')
        self._depart(path, vehicle)
        return path

    def _depart(self, path, vehicle, trip=None):
        kind = TYPES.index(vehicle)
        for r in path.roads:
            self.committed[r][kind] += 1
        self.sent += 1
        self._enter(path, 0, kind, self.now, trip)

    def advance(self, minutes):
        if minutes < 0:
            raise ValueError('Simulation time cannot run backwards')
        end = self.now + minutes
        while self.events and self.events[0][0] <= end:
            self.now, _, path, leg, kind, departure, trip = heapq.heappop(self.events)
            r = path.roads[leg]
            self.occupied[r][kind] -= 1
            self.committed[r][kind] -= 1
            if leg + 1 < len(path.roads):
                self._enter(path, leg + 1, kind, departure, trip)
            else:
                if trip is not None:
                    trip.arrived = self.now
                    self.receipts.appendleft(self.trips.pop(trip.id))
                self.finished += 1
                self.total_time += self.now - departure
                self.total_delay += self.now - departure - path.free_min
        self.now = end

    def view(self, origin, destination, vehicle):
        options, counts, costs = self.estimate(origin, destination, vehicle)
        active = {r: cars for r in self.queues if (cars := self.extra_cars(r))}
        jams = {}
        advice = None
        if active:
            normal, _, clear_costs = self.estimate(origin, destination, vehicle, include_buildup=False)
            usual, usual_clear = normal[0]
            usual_now = sum(costs[r] for r in usual.roads)
            jams = {r: {'cars': cars, 'road_clear': round(clear_costs[r], 3)} for r, cars in active.items()}
            advice = {'usual': usual.id, 'usual_clear': round(usual_clear, 3), 'usual_now': round(usual_now, 3),
                      'saving': round(usual_now - options[0][1], 3)}
        return {
            'trips': [trip.view(self.now) for trip in itertools.chain(reversed(self.trips.values()), self.receipts)],
            'jams': jams, 'advice': advice, 'minute': int(self.now), 'period': self.period, 'sent': self.sent, 'finished': self.finished,
            'routes': [{'id': p.id, 'nodes': p.nodes, 'roads': p.roads, 'km': round(p.km, 2),
                        'eta': round(cost, 3), 'delay': round(cost - p.free_min, 3)} for p, cost in options],
            'roads': {r: {'load': round(pcu(c) / ROADS[r].capacity_pcu, 3), 'counts': c,
                          'committed': sum(self.committed[r]), 'on_road': sum(self.occupied[r]),
                          'eta': round(costs[r], 3)} for r, c in counts.items()},
        }


def compare(model, origin='W', destination='E', period='Quiet morning'):
    """Repeat the exact same arrivals under two policies, through the final arrival."""
    result = {}
    fleet = ('car', 'car', 'motorcycle', 'car', 'truck', 'car', 'bus', 'car') * 5
    for policy in ('distance', 'adaptive'):
        sim = Simulation(model, period)
        used = Counter()
        for vehicle in fleet:
            used[sim.dispatch(origin, destination, vehicle, policy).id] += 1
            sim.advance(.1)
        while sim.events:
            sim.advance(sim.events[0][0] - sim.now)
        result[policy] = {'mean_trip': round(sim.total_time / sim.finished, 3),
                          'mean_delay': round(sim.total_delay / sim.finished, 3), 'used': dict(used)}
    return {'vehicles': len(fleet), 'period': period, 'origin': origin, 'destination': destination, **result}


if __name__ == '__main__':
    from .model import train
    print(json.dumps(compare(train()), indent=2))
