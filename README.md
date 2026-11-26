# Routeflow · Traffic management with machine learning

A local, interactive routing lab for the fictional town of Alderwick. A scikit-learn model estimates the time to traverse each road from the vehicles using it. The planner recommends the route with the lowest **predicted total travel time**, not necessarily the shortest distance or the fewest cars. A busier motorway can still be quicker than a slow side street.

## Start the app (Windows PowerShell)

From `D:\AIML Project`, with Python 3.10 or newer:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open **http://127.0.0.1:5000**. If the dependencies are already installed in your current Python environment, `python app.py` is sufficient. The four CSVs are included. The model fits at startup; no map service, API key, external frontend assets, or model download is required. Stop with `Ctrl+C`.

## Try it: when does a shortcut stop helping?

1. Leave the trip at **West Station → East Docks** and press **Play**. Click **+ Market Lane** below the map. The shortcut slows and the blue recommendation moves to a faster route.
2. Click **+ North Avenue** while Market Lane still has traffic. Both queues stay on the map. Watch the **Active streets** list and compare the blue route's ETA to staying on the usual route under **all** current traffic. Click either street again to add another 24 cars there, or click any other road directly. Tab to a road and press Enter or Space to do the same with a keyboard. The street picker provides the same control by name.
3. Each street drains **three cars per simulated minute**, independently. **Pause** freezes time (you can still edit), **+1 min** advances one step, **Clear** removes only the chosen street's added cars, and **Clear all** leaves background traffic, fleet and clock intact. Queue badges show the exact number of added cars; the before/after times in the list show each street's predicted travel time without/with its queue. These are two-way streets with shared capacity, not separate directional lanes.
4. Under **Fleet & traffic settings** you can dispatch simulated drivers, choose a different time of day, or reset the run. Use **Run comparison** for an independent 40-vehicle experiment starting with *no* added buildup. Download the source CSVs from **How the model works**.

## Follow one car

1. Choose **From** and **To** and click **Send one car**. The numbered car takes the quickest predicted route at departure; the blue line continues to show advice for the *next* driver. **Play** moves the cars, or use **+1 min** to step while paused.
2. Add a jam on the first car's route and send a second car. Their **Car trips** entries show their individual routes and predictions. Each stays on its own assigned path.
3. Use **Clear jam** next to a street or **Clear all jams** at any time. These remove only manually added cars, not background traffic or vehicles in transit. Clearing does not advance the clock or restart a trip. A car already on a road keeps its scheduled exit time; new road entries see the cleared traffic.
4. On arrival, compare the departure prediction with the actual simulated duration. The app keeps the last 10 arrival receipts. Bulk dispatch is still available under **Fleet & traffic settings** and does not create individual car markers.

## Dataset

Four generated files live in `data/`:

| File | Default size | Columns / meaning |
|---|---:|---|
| `junctions.csv` | 7 junctions | ID, place name, schematic map x/y (not GPS). |
| `roads.csv` | 11 roads | ID, street name, two endpoints, class (main / bypass / shortcut / local), length in km, free-flow speed in km/h, shared occupancy capacity in passenger-car equivalents (PCU). Every road is two-way. |
| `routes.csv` | 510 directed paths | ID (ordered junction IDs, e.g. `W-M-E`), origin, destination, ordered road IDs, total km and free-flow minutes. Includes **every loop-free route** for every ordered pair of different junctions. Loops are excluded because they cannot improve a route with positive fixed edge costs. |
| `traffic_history.csv` | 9,240 observations | 35 days × 24 hours × 11 roads. Date, hour, weekday (Monday=0), road ID/class, length, speed, capacity, concurrent counts of **cars, motorcycles, buses and trucks**, and noisy observed traversal minutes. No personal data. |

PCU weights are 1.0 for cars, 0.5 for motorcycles, 2.5 for buses and 2.0 for trucks. Capacity here means nominal **concurrent occupancy**, not vehicles per hour or a hard admission limit. Road times increase when load exceeds capacity. `traffic/network.py` defines the graph used by both the generator and the app; edit that source and regenerate rather than hand-editing exported graph CSVs.

## Training and routing

- **Targets:** observed travel time, converted to fractional delay over free flow. Features use only road class, current vehicle mix relative to capacity, and hour. The model uses nonnegative least-squares regression on linear and quadratic load features; learned delays cannot decrease as more vehicles are added under otherwise identical conditions.
- **Evaluation:** fit on the earliest 28 days, evaluate on the last 7 with no date overlap. On the included data, mean absolute error per road is **0.060 minutes**, versus **0.333 minutes** for predicting free-flow time alone. These figures measure fit to *synthetic* observations, not accuracy on real streets.
- **Recommendation:** sum learned edge times over each possible path, including the next vehicle's own load. Inputs include background counts plus outstanding commitments. A driver reserves all remaining roads on their assigned path; this conservative approximation discourages sending everyone down the same shortcut. New drivers get new advice; drivers already dispatched finish their assigned path.
- **Simulation:** the event queue moves vehicles from road to road. Actual simulated traversal times use the separate congestion law in `traffic/data.py`, evaluated using physical occupancy at each road entry, **not** the model's ETA. Existing vehicles keep their assigned road exit times. Delay is trip duration minus the free-flow time of the path actually taken.

## Reproduce the experiment

With dependencies installed, run these from the project directory (use your environment's Python):

```sh
python -m traffic.data --seed 42 --days 35  # regenerate the four CSVs
python -m traffic.model                     # print holdout metrics
python -m traffic.routing                   # run the default comparison
python -m unittest discover -s tests -v     # run all tests
```

The comparison starts two empty simulations with the same background demand, origin/destination, vehicle mix and departure times: 40 vehicles, one every six simulated seconds. Only the routing policy changes. Both simulations run until every vehicle has arrived.

**Default result: West Station → East Docks, quiet morning**

| Policy | Paths used | Mean simulated trip | Mean congestion delay |
|---|---:|---:|---:|
| Shortest distance every time | 1 | 13.07 min | 8.63 min |
| Traffic-aware recommendation | 3 | 6.49 min | 0.76 min |

The outcome depends on demand and road choices. This experiment measures the dispatched fleet, not delay to every background driver. It is a demonstration of congestion-aware routing, **not** a guarantee of system-wide improvement. The app is for one local user with one tab: tabs share server state and active tabs drive the clock. There are no real-time feeds, intersection queues, turn restrictions or GPS directions. Exhaustive path enumeration is intentionally limited to this small network.
