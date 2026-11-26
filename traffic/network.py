"""The bounded, two-way Alderwick network. Map geometry is schematic."""
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Junction:
    id: str
    name: str
    x: int
    y: int


@dataclass(frozen=True)
class Road:
    id: str
    name: str
    a: str
    b: str
    kind: str
    km: float
    speed_kph: int
    capacity_pcu: int
    bends: tuple

    @property
    def free_min(self):
        return 60 * self.km / self.speed_kph


NODES = {n.id: n for n in (
    Junction('W', 'West Station', 80, 192), Junction('N', 'Northgate', 238, 82),
    Junction('H', 'Hillcrest', 485, 78), Junction('E', 'East Docks', 682, 190),
    Junction('M', 'Market Square', 378, 195), Junction('S', 'Southbank', 238, 312),
    Junction('P', 'Orchard Park', 498, 310),
)}
ROADS = {r.id: r for r in (
    Road('R01', 'Station Rise', 'W', 'N', 'main', 1.45, 48, 44, ((126, 146), (174, 146))),
    Road('R02', 'North Avenue', 'N', 'H', 'main', 2.25, 55, 55, ((265, 55), (462, 55))),
    Road('R03', 'Dock Road', 'H', 'E', 'main', 1.55, 48, 44, ((542, 135), (627, 135))),
    Road('R04', 'Market Lane', 'W', 'M', 'shortcut', 1.54, 40, 15, ((139, 192), (170, 223), (350, 223))),
    Road('R05', 'Foundry Cut', 'M', 'E', 'shortcut', 1.42, 40, 14, ((424, 195), (446, 173), (610, 173), (627, 190))),
    Road('R06', 'South Quay', 'W', 'S', 'bypass', 1.80, 55, 52, ((80, 221), (150, 291), (217, 291))),
    Road('R07', 'Riverside Drive', 'S', 'P', 'bypass', 2.65, 65, 62, ((269, 343), (465, 343))),
    Road('R08', 'Orchard Way', 'P', 'E', 'bypass', 1.93, 58, 50, ((536, 272), (623, 272), (682, 213))),
    Road('R09', 'Clocktower Street', 'N', 'M', 'local', 1.17, 32, 20, ((278, 122), (305, 122))),
    Road('R10', 'Garden Walk', 'M', 'P', 'local', 1.25, 32, 20, ((378, 235), (447, 304), (492, 304))),
    Road('R11', 'Mill Street', 'M', 'S', 'local', 1.34, 32, 22, ((324, 249), (301, 249))),
)}


@dataclass(frozen=True)
class Route:
    nodes: tuple
    roads: tuple

    @property
    def id(self):
        return '-'.join(self.nodes)

    @property
    def km(self):
        return sum(ROADS[r].km for r in self.roads)

    @property
    def free_min(self):
        return sum(ROADS[r].free_min for r in self.roads)


@lru_cache(maxsize=None)
def routes(origin, destination):
    """Enumerate simple paths by DFS; deliberately limited to this small graph."""
    if origin not in NODES or destination not in NODES or origin == destination:
        raise ValueError('Choose two different junctions.')
    result = []

    def walk(nodes, edges):
        if nodes[-1] == destination:
            result.append(Route(nodes, edges))
            return
        for road in ROADS.values():
            if nodes[-1] not in (road.a, road.b):
                continue
            other = road.b if nodes[-1] == road.a else road.a
            if other not in nodes:
                walk(nodes + (other,), edges + (road.id,))

    walk((origin,), ())
    return tuple(sorted(result, key=lambda r: (r.km, r.id)))
