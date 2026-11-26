import csv
import tempfile
import unittest
from pathlib import Path

from app import create_app
from traffic.data import DATA, generate
from traffic.model import train
from traffic.network import NODES, ROADS, routes
from traffic.routing import Simulation, compare


class TrafficLabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = train()

    def test_reproducible_csvs(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / 'one', Path(tmp) / 'two'
            generate(first, 19, 7)
            generate(second, 19, 7)
            for file in first.glob('*.csv'):
                self.assertEqual(file.read_bytes(), (second / file.name).read_bytes())

    def test_all_simple_routes_exported(self):
        with (DATA / 'routes.csv').open(newline='') as f:
            recorded = {r['id'] for r in csv.DictReader(f)}
        expected = set()
        # Independent breadth-first expansion of partial paths.
        for origin in NODES:
            queue = [(origin,)]
            while queue:
                path = queue.pop(0)
                for road in ROADS.values():
                    if path[-1] not in (road.a, road.b):
                        continue
                    other = road.b if path[-1] == road.a else road.a
                    if other in path:
                        continue
                    extended = path + (other,)
                    expected.add('-'.join(extended))
                    queue.append(extended)
            for dest in NODES.keys() - {origin}:
                self.assertTrue(routes(origin, dest))
        self.assertEqual(expected, recorded)

    def test_time_split_and_heldout_baseline(self):
        m = self.model.metrics
        self.assertLess(m['train_end'], m['test_start'])
        self.assertEqual(m['history_rows'], m['train_rows'] + m['test_rows'])
        self.assertLess(m['mae_min'], m['free_flow_mae_min'])

    def test_predictions_and_rank_order(self):
        sim = Simulation(self.model)
        for road in ROADS.values():
            easy = self.model.minutes(road, (1,0,0,0), 6)
            busy = self.model.minutes(road, (10,0,2,0), 6)
            self.assertGreaterEqual(easy, road.free_min)
            self.assertGreater(busy, easy)
        opts, _, costs = sim.estimate('W', 'E')
        self.assertEqual([t for _,t in opts], sorted(t for _,t in opts))
        for route, t in opts:
            self.assertAlmostEqual(t, sum(costs[r] for r in route.roads))

    def test_reroute_and_release(self):
        sim = Simulation(self.model)
        first = sim.dispatch('W','E')
        self.assertEqual(first, routes('W', 'E')[0])
        self.assertEqual(sum(sim.occupied[first.roads[1]]), 0)
        self.assertEqual(sum(sim.committed[first.roads[1]]), 1)
        picked = {sim.dispatch('W', 'E').id for _ in range(30)}
        self.assertGreater(len(picked), 1)
        sim.advance(120)
        self.assertEqual(sim.finished, sim.sent)
        self.assertFalse(sim.events)
        self.assertFalse(any(sum(v) for v in (*sim.occupied.values(), *sim.committed.values())))

    def test_targeted_buildup_and_route_advice(self):
        sim = Simulation(self.model)
        before = sim.view('W', 'E', 'car')
        sim.add_traffic('R04')
        now = sim.view('W', 'E', 'car')
        advice, jam = now['advice'], now['jams']['R04']
        self.assertEqual((jam['cars'], advice['usual']), (24, before['routes'][0]['id']))
        self.assertEqual(jam['road_clear'], before['roads']['R04']['eta'])
        self.assertGreater(now['roads']['R04']['eta'], jam['road_clear'])
        self.assertNotIn('R04', now['routes'][0]['roads'])
        self.assertEqual(now['roads']['R03'], before['roads']['R03'])
        self.assertAlmostEqual(advice['saving'], advice['usual_now'] - now['routes'][0]['eta'], places=2)
        self.assertGreater(advice['saving'], 0)
        unaffected = sim.view('N', 'H', 'car')
        self.assertEqual(unaffected['routes'][0]['id'], unaffected['advice']['usual'])
        self.assertEqual(unaffected['advice']['saving'], 0)

    def test_staggered_queues_expire_independently(self):
        sim = Simulation(self.model)
        sim.add_traffic('R04')
        sim.advance(2)
        sim.add_traffic('R02')
        self.assertEqual((sim.extra_cars('R04'), sim.extra_cars('R02')), (18, 24))
        sim.advance(6)
        view = sim.view('W', 'E', 'car')
        self.assertEqual(set(view['jams']), {'R02'})
        self.assertEqual(view['jams']['R02']['cars'], 6)
        sim.advance(2)
        plain = Simulation(self.model)
        plain.advance(10)
        self.assertEqual(sim.view('W','E','car'), plain.view('W','E','car'))

    def test_top_up_does_not_delete_other_queues_or_delay_departures(self):
        sim = Simulation(self.model)
        sim.add_traffic('R04')
        sim.advance(.5)
        sim.add_traffic('R04')
        sim.add_traffic('R02')
        sim.advance(.5)
        self.assertEqual((sim.extra_cars('R04'), sim.extra_cars('R02')), (45, 24))
        sim.clear_traffic('R04')
        self.assertEqual(sim.extra_cars('R02'), 24)
        self.assertEqual(sim.extra_cars('R04'), 0)
        sim.clear_traffic()
        self.assertIsNone(sim.view('W','E','car')['advice'])

    def test_multi_road_rerouting(self):
        sim = Simulation(self.model)
        def view(): return sim.view('W','E','car')
        usual = view()['routes'][0]
        sim.add_traffic('R04')
        northern = view()['routes'][0]
        self.assertIn('R02', northern['roads'])
        sim.add_traffic('R02')
        both = view()
        best = both['routes'][0]
        self.assertTrue({'R04','R02'}.isdisjoint(best['roads']))
        self.assertEqual(both['advice']['usual'], usual['id'])
        times = {r['id']: r['eta'] for r in both['routes']}
        self.assertAlmostEqual(both['advice']['saving'], times[usual['id']] - best['eta'], places=2)
        sim.clear_traffic('R02')
        self.assertEqual(view()['routes'][0], northern)

    def test_buildup_slows_physical_road_entries(self):
        normal, jammed = Simulation(self.model), Simulation(self.model)
        jammed.add_traffic('R04')
        for sim in (normal, jammed):
            sim.dispatch('W', 'M', policy='distance')
        self.assertGreater(jammed.events[0][0], normal.events[0][0])
        scheduled = jammed.events[0][0]
        jammed.clear_traffic()
        self.assertEqual(jammed.events[0][0], scheduled)

    def test_buildup_api(self):
        client = create_app(self.model).test_client()
        def post(**values):
            return client.post('/api/simulation', json=values)
        self.assertEqual(post(action='buildup', road='R04').json['jams']['R04']['cars'], 24)
        self.assertEqual(len(post(action='buildup', road='R02').json['jams']), 2)
        for bad in (None, [], 'R99'):
            for action in ('buildup', 'clear_buildup'):
                self.assertEqual(post(action=action, road=bad).status_code, 400)
        tick = post(action='advance').json
        self.assertEqual([j['cars'] for j in tick['jams'].values()], [21, 21])
        cleared = post(action='clear_buildup', road='R02').json
        self.assertEqual(set(cleared['jams']), {'R04'})
        self.assertEqual(tick['minute'], cleared['minute'])
        self.assertFalse(post(action='clear_buildup').json['jams'])

    def test_individual_cars_keep_routes_and_predictions_after_clear(self):
        sim = Simulation(self.model)
        prediction = sim.view('W', 'E', 'car')['routes'][0]
        first = sim.send_car('W', 'E')
        self.assertEqual(round(first.predicted, 3), prediction['eta'])
        self.assertEqual(first.path.id, prediction['id'])
        sim.advance(1)
        self.assertTrue(0 < first.view(sim.now)['progress'] < 1)
        sim.add_traffic(first.path.roads[0])
        sim.add_traffic('R07')
        second = sim.send_car('W', 'E')
        self.assertNotEqual(first.path, second.path)
        def snapshot(): return sim.view('E', 'W', 'truck')['trips']
        before = snapshot()
        sim.clear_traffic('R07')
        sim.clear_traffic()
        self.assertEqual(before, snapshot())
        sim.advance(30)
        self.assertEqual(sim.finished, 2)
        self.assertEqual(set(sim.trips), set())
        self.assertEqual({v['id'] for v in snapshot()}, {first.id, second.id})
        self.assertAlmostEqual(sum(v['actual'] for v in snapshot()), sim.total_time, places=2)
        self.assertTrue(all(v['progress'] == 1 for v in snapshot()))

    def test_reverse_trip_api_and_fleet_isolation(self):
        client = create_app(self.model).test_client()
        def post(action, **kwargs):
            return client.post('/api/simulation', json=dict(action=action, origin='E', destination='W', vehicle='bus', **kwargs)).json
        s = post('send_car', count=20)
        self.assertEqual((s['sent'], len(s['trips'])), (1, 1))
        car = s['trips'][0]
        self.assertEqual((car['nodes'][0], car['nodes'][-1]), ('E', 'W'))
        self.assertEqual(car['progress'], 0)
        self.assertEqual(ROADS[car['roads'][0]].b, 'E')
        # The send-one action always adds one passenger car, not the fleet vehicle type.
        plain = Simulation(self.model).view('E','W','bus')['roads'][car['roads'][0]]['counts']
        self.assertEqual(s['roads'][car['roads'][0]]['counts'], [plain[0]+1, *plain[1:]])
        self.assertEqual(len(post('dispatch', count=3)['trips']), 1)
        self.assertGreater(post('advance')['trips'][0]['progress'], 0)
        self.assertFalse(post('reset')['trips'])

    def test_bounded_arrival_receipts(self):
        sim = Simulation(self.model)
        for _ in range(12):
            sim.send_car('W', 'M')
            sim.advance(15)
        self.assertEqual([r.id for r in sim.receipts], list(range(12, 2, -1)))

    def test_fair_comparison(self):
        result = compare(self.model)
        self.assertEqual(result, compare(self.model))
        for policy in ('adaptive','distance'):
            self.assertEqual(sum(result[policy]['used'].values()), result['vehicles'])
            self.assertGreater(result[policy]['mean_trip'], 0)
        self.assertLess(result['adaptive']['mean_trip'], result['distance']['mean_trip'])

    def test_ui_api_and_downloads(self):
        client = create_app(self.model).test_client()
        self.assertEqual(client.get('/').status_code, 200)
        self.assertEqual(len(client.get('/api/network').json['roads']), len(ROADS))
        for name in ('junctions','roads','routes','traffic_history'):
            with client.get(f'/data/{name}.csv') as response:
                self.assertIn('attachment', response.headers['Content-Disposition'])
        def post(**values):
            return client.post('/api/simulation', json=values)
        for invalid in ({'origin':'?'}, {'destination':'W'}, {'origin':{}}, {'action':'dispatch','count':41}, {'action':'typo'}):
            self.assertEqual(post(**invalid).status_code, 400)
        before = post().json
        self.assertEqual(post(action='dispatch',count=10).json['sent'], 10)
        after = post(action='compare').json
        self.assertEqual(after['sent'], 10)
        self.assertEqual(after['minute'], before['minute'])
        self.assertEqual(post(action='advance').json['minute'], before['minute']+1)
        reset = post(action='reset',period='Evening rush').json
        self.assertEqual(reset['sent'], 0)
        self.assertNotEqual(reset['minute'], before['minute'])


if __name__ == '__main__':
    unittest.main()
