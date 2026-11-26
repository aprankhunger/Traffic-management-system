"""Single-user, loopback-only traffic lab. State resets on restart."""
from dataclasses import asdict
from threading import Lock

from flask import Flask, jsonify, render_template, request, send_from_directory

from traffic.data import DATA, PERIODS, TYPES
from traffic.model import train
from traffic.network import NODES, ROADS
from traffic.routing import Simulation, compare


def create_app(model=None):
    app = Flask(__name__)
    predictor = model or train()
    simulation = Simulation(predictor)
    lock = Lock()

    @app.get('/')
    def index():
        return render_template('index.html')

    @app.get('/api/network')
    def network():
        return jsonify(nodes=[asdict(n) for n in NODES.values()], roads=[asdict(r) for r in ROADS.values()],
                       periods=list(PERIODS), vehicles=TYPES, metrics=predictor.metrics)

    @app.get('/data/<name>')
    def download(name):
        if name not in ('junctions.csv', 'roads.csv', 'routes.csv', 'traffic_history.csv'):
            return jsonify(error='Unknown dataset.'), 404
        return send_from_directory(DATA, name, as_attachment=True)

    @app.post('/api/simulation')
    def change():
        nonlocal simulation
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error='Expected a JSON object.'), 400
        origin, dest = payload.get('origin', 'W'), payload.get('destination', 'E')
        vehicle, action = payload.get('vehicle', 'car'), payload.get('action', 'view')
        if not all(isinstance(v, str) for v in (origin, dest, vehicle, action)) or origin not in NODES or dest not in NODES or origin == dest or vehicle not in TYPES:
            return jsonify(error='Choose two different listed junctions and a valid vehicle.'), 400
        with lock:
            feedback = {}
            if action == 'reset':
                period = payload.get('period', simulation.period)
                if not isinstance(period, str) or period not in PERIODS:
                    return jsonify(error='Unknown traffic period.'), 400
                simulation = Simulation(predictor, period)
            elif action == 'buildup' or (action == 'clear_buildup' and 'road' in payload):
                road_id = payload.get('road')
                if not isinstance(road_id, str) or road_id not in ROADS:
                    return jsonify(error='Choose a road on the map.'), 400
                if action == 'buildup':
                    simulation.add_traffic(road_id)
                else:
                    simulation.clear_traffic(road_id)
            elif action == 'clear_buildup':
                simulation.clear_traffic()
            elif action == 'send_car':
                simulation.send_car(origin, dest)
            elif action == 'dispatch':
                count = payload.get('count', 1)
                if type(count) is not int or not 1 <= count <= 40:
                    return jsonify(error='Dispatch between 1 and 40 vehicles.'), 400
                group = {}
                for _ in range(count):
                    p = simulation.dispatch(origin, dest, vehicle)
                    group[p.id] = group.get(p.id, 0) + 1
                feedback['dispatch'] = group
            elif action == 'advance':
                simulation.advance(1)
            elif action == 'compare':
                feedback['comparison'] = compare(predictor, origin, dest, simulation.period)
            elif action != 'view':
                return jsonify(error='Unknown action.'), 400
            return jsonify(**simulation.view(origin, dest, vehicle), **feedback)

    return app


if __name__ == '__main__':
    create_app().run(host='127.0.0.1', port=5000, debug=False)
