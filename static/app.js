'use strict';
const $ = id => document.getElementById(id);
const svgNS = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs) => {
  const el = document.createElementNS(svgNS, tag);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  return el;
};
const fmt = n => n.toFixed(1);
const nodes = new Map(), roads = new Map(), marks = new Map();
let playing = false, state, selectedRoad, queue = Promise.resolve(), pending = 0;
const name = id => nodes.get(id).name;
const pathName = p => p.nodes.map(name).join(' → ');

function fillTable(id, rows) {
  const fragment = document.createDocumentFragment();
  for (const values of rows) {
    const tr = document.createElement('tr');
    for (const value of values) {
      const td = document.createElement('td'); td.textContent = value; tr.append(td);
    }
    fragment.append(tr);
  }
  $(id).replaceChildren(fragment);
}
function roadNote(id) {
  if (!state || !id) return;
  const r = roads.get(id), reading = state.roads[id];
  $('mapnote').textContent = `${r.name} · ${r.kind} · ${r.km} km · ${Math.round(reading.load * 100)}% load · ${reading.committed} committed (${reading.on_road} on road) · ${fmt(reading.eta)} min ETA`;
}
function buildMap() {
  for (const r of roads.values()) {
    const a = nodes.get(r.a), b = nodes.get(r.b);
    const points = [[a.x, a.y], ...r.bends, [b.x,b.y]].map(pair => pair.join(',')).join(' ');
    const line = svg('polyline', {points, class:'street', 'aria-hidden':'true'});
    const hit = svg('polyline', {points, class:'roadtarget', tabindex:'0', role:'button', 'aria-label':`Add 24 cars to ${r.name}`});
    const title = svg('title', {}); hit.append(title);
    const inspect = () => { selectedRoad = r.id; roadNote(r.id); };
    const add = () => { inspect(); $('jamroad').value = r.id; act('buildup', {road:r.id}); };
    hit.addEventListener('click', add); hit.addEventListener('focus', inspect);
    hit.addEventListener('mouseenter', () => roadNote(r.id));
    hit.addEventListener('mouseleave', () => selectedRoad ? roadNote(selectedRoad) : $('mapnote').textContent = 'Tap any street to add 24 cars, even while the clock is running.');
    hit.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (!e.repeat) add(); } });
    $('streets').append(line, hit); marks.set(r.id, {line, title});
  }
  for (const n of nodes.values()) {
    const g = svg('g', {id:`node-${n.id}`, class:'junction'});
    const label = svg('text', {x:n.x, y:n.y-15, 'text-anchor':'middle'}); label.textContent = n.name;
    g.append(svg('circle', {cx:n.x,cy:n.y,r:6}), label); $('stops').append(g);
  }
}
function drawQueues(s) {
  const markerLayer = $('jammarkers'), carLayer = $('queuecars'), list = $('jamlist');
  markerLayer.replaceChildren(); carLayer.replaceChildren();
  for (const row of [...list.children]) if (!(row.dataset.road in s.jams)) row.remove();
  const entries = Object.entries(s.jams);
  for (const [id, jam] of entries) {
    const street = roads.get(id), line = marks.get(id).line, length = line.getTotalLength();
    const mid = line.getPointAtLength(length/2);
    // Use bounded texture on the street. The badge always gives the exact count.
    for (let i = 0; i < Math.min(jam.cars, 24); i++) {
      const dist = length * (.08 + .84 * i / 23);
      const p = line.getPointAtLength(dist), next = line.getPointAtLength(dist + 1);
      const angle = Math.atan2(next.y-p.y, next.x-p.x) * 180 / Math.PI;
      carLayer.append(svg('rect', {class:'queuecar', x:-3, y:-2.5, width:6, height:5, rx:1.2, transform:`translate(${p.x} ${p.y}) rotate(${angle})`}));
    }
    const marker = svg('g', {transform:`translate(${mid.x} ${mid.y})`});
    const value = `+${jam.cars}`, width = value.length * 9 + 10;
    const label = svg('text', {'text-anchor':'middle',y:5}); label.textContent = value;
    marker.append(svg('rect', {x:-width/2,y:-10,width,height:20,rx:5}),label); markerLayer.append(marker);
    // Keep each Clear button mounted while time advances, including keyboard focus.
    let row = $(`jam-${id}`);
    if (!row) {
      row = document.createElement('div'); row.id=`jam-${id}`; row.className='jamitem'; row.dataset.road=id;
      const desc=document.createElement('div'), heading=document.createElement('strong'), details=document.createElement('small');
      const clear=document.createElement('button'); clear.type='button'; clear.className='minor'; clear.textContent='Clear jam';
      clear.setAttribute('aria-label',`Clear added traffic on ${street.name}`); clear.onclick=()=>act('clear_buildup',{road:id});
      desc.append(heading,details); row.append(desc,clear); list.append(row);
    }
    row.querySelector('strong').textContent=`${street.name} · +${jam.cars} cars`;
    row.querySelector('small').textContent=`Road ETA: ${fmt(jam.road_clear)} min normally → ${fmt(s.roads[id].eta)} min now`;
  }
  $('clearjam').disabled = !entries.length;
  $('jamstatus').textContent = entries.length ? `Active streets: ${entries.length}` : 'No added traffic';
}
function drawAdvice(s, best) {
  drawQueues(s);
  $('decision').textContent = best.roads.map(id => roads.get(id).name).join(' → ');
  $('roadchange').textContent = `Predicted journey: ${fmt(best.eta)} min.`;
  const advice = s.advice;
  if (!advice) {
    $('decisionlabel').textContent = 'RECOMMENDED NOW';
    $('routechange').textContent = 'Add traffic to the blue route. Does a detour become faster?';
    return;
  }
  const usual = s.routes.find(p => p.id === advice.usual), reroute = usual.id !== best.id;
  $('decisionlabel').textContent = reroute ? 'TAKE A DETOUR' : 'KEEP YOUR ROUTE';
  $('routechange').textContent = reroute
    ? `Your usual route via ${usual.roads.map(id => roads.get(id).name).join(' → ')} now takes ${fmt(advice.usual_now)} min. The blue route saves ${fmt(advice.saving)} min.`
    : `This is still the quickest route. ${best.roads.some(id => id in s.jams) ? 'Even with the extra traffic, switching would not save time.' : 'The added traffic is on other streets.'}`;
}
function drawTrips(trips) {
  const layer = $('tripmarkers'), list = $('triplist'), rows = document.createDocumentFragment();
  layer.replaceChildren();
  if (!trips.length) { list.textContent = 'Send a car, then press Play or +1 min to follow its numbered marker.'; return; }
  const stacks = new Map();
  for (const trip of trips) {
    const arrived = trip.actual !== null, road = roads.get(trip.roads[trip.leg]);
    if (!arrived) {
      const line = marks.get(road.id).line;
      const forward = trip.nodes[trip.leg] === road.a;
      const p = line.getPointAtLength(line.getTotalLength() * (forward ? trip.progress : 1 - trip.progress));
      const key = `${Math.round(p.x)},${Math.round(p.y)}`, stack = stacks.get(key) || 0;
      stacks.set(key, stack+1);
      const group = svg('g', {class:'tripbadge', transform:`translate(${p.x} ${p.y})`});
      // Offset labels for cars departing the same junction in the same minute.
      const dx=stack ? (stack%2 ? 1 : -1)*Math.ceil(stack/2)*25 : 0;
      const width=12+String(trip.id).length*8;
      const label=svg('text', {x:dx,y:5,'text-anchor':'middle'}); label.textContent=trip.id;
      group.append(svg('rect',{x:dx-width/2,y:-9,width,height:18,rx:6}),label); layer.append(group);
    }
    const row=document.createElement('p'), heading=document.createElement('strong'), detail=document.createElement('small');
    heading.textContent=`Car ${trip.id} · ${arrived ? `Arrived at ${name(trip.nodes.at(-1))}` : `On ${road.name} toward ${name(trip.nodes[trip.leg+1])}`}`;
    const times = `Predicted ${fmt(trip.predicted)} min${arrived ? ` · Actual ${fmt(trip.actual)} min` : ' at departure'}`;
    detail.textContent=`${times} · ${trip.roads.map(r=>roads.get(r).name).join(' → ')}`;
    row.append(heading,detail); rows.append(row);
  }
  list.replaceChildren(rows);
}
function draw(s, query) {
  state = s;
  drawTrips(s.trips);
  const best = s.routes[0], shortest = s.routes.reduce((min,p) => p.km < min.km ? p : min);
  const minute = s.minute % 1440;
  $('clock').textContent = `${String(Math.floor(minute/60)).padStart(2,'0')}:${String(minute%60).padStart(2,'0')}`;
  $('fleet').textContent = `${s.sent-s.finished} in transit · ${s.finished} arrived`;
  $('bestpath').textContent = pathName(best); $('bestroads').textContent = best.roads.map(id => roads.get(id).name).join(' / ');
  $('eta').textContent = `${fmt(best.eta)} min`;
  const tradeoff = best.km > shortest.km ? `Going ${fmt(best.km - shortest.km)} km farther saves an estimated ${fmt(shortest.eta-best.eta)} min over the shortest route.` : 'The shortest distance is also the quickest choice right now.';
  $('reason').textContent = `${fmt(best.km)} km · ${fmt(best.delay)} min traffic delay. ${tradeoff}`;
  drawAdvice(s, best);
  $('pathcount').textContent = `${s.routes.length} routes`;
  $('alternates').textContent = `Compare all ${s.routes.length} routes by ETA`;
  fillTable('routerows', s.routes.map(p => [pathName(p), fmt(p.km), `${fmt(p.delay)} min`, `${fmt(p.eta)} min`]));
  fillTable('roadrows', [...roads.values()].map(r => [r.name, `${Math.round(s.roads[r.id].load*100)}%`, s.roads[r.id].committed, `${fmt(s.roads[r.id].eta)} min`]));
  for (const r of roads.values()) {
    const {line, title} = marks.get(r.id), live = s.roads[r.id];
    line.classList.toggle('chosen', best.roads.includes(r.id)); line.classList.toggle('congested', live.load >= 1);
    title.textContent = `${r.name}: ${Math.round(live.load*100)}% load, ${fmt(live.eta)} min`;
  }
  for (const id of nodes.keys()) $(`node-${id}`).classList.toggle('end', [query.origin, query.destination].includes(id));
  roadNote(selectedRoad);
  if (s.dispatch) {
    const split = Object.entries(s.dispatch).map(([id,n]) => `${n} via ${id.split('-').map(name).join(' → ')}`).join('; ');
    $('notice').textContent = `Dispatched: ${split}.`;
  } else if (query.action === 'reset') $('notice').textContent = 'New run. Each departure gets a fresh recommendation.';
  if (s.comparison) showComparison(s.comparison);
}
function showComparison(c) {
  const box = $('comparison'); box.replaceChildren();
  const title = document.createElement('h3'); title.className = 'comparetitle';
  title.textContent = `${name(c.origin)} → ${name(c.destination)} / ${c.period}`;
  const table = document.createElement('table'), header = table.createTHead().insertRow();
  for (const value of ['Policy','Mean trip','Mean delay','Paths used']) { const th=document.createElement('th'); th.textContent=value; header.append(th); }
  const body = table.createTBody();
  for (const [label, policy] of [['Distance only',c.distance],['Traffic-aware',c.adaptive]]) {
    const row = body.insertRow();
    for (const v of [label, `${fmt(policy.mean_trip)} min`, `${fmt(policy.mean_delay)} min`, Object.keys(policy.used).length]) row.insertCell().textContent = v;
  }
  const delta = c.distance.mean_trip-c.adaptive.mean_trip, note = document.createElement('p');
  note.textContent = Math.abs(delta)<.05 ? 'Mean trip times are equal to the nearest tenth of a minute.' : `Traffic-aware trips averaged ${fmt(Math.abs(delta))} min ${delta>0?'faster':'slower'} in this simulated run.`;
  box.append(title, table, note);
}
function error(msg) { $('error').hidden = !msg; $('error').textContent = msg || ''; }
function act(action, extra={}) {
  const q = {action, origin:$('origin').value, destination:$('destination').value, vehicle:$('vehicle').value,...extra};
  pending++;
  queue = queue.then(async () => {
    const response = await fetch('/api/simulation', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(q)});
    const s = await response.json(); if(!response.ok) throw new Error(s.error || 'Request failed.');
    error(''); draw(s, q);
  }).catch(e => error(`Simulator: ${e.message}`)).finally(() => pending--);
  return queue;
}
function addOptions(id, values) { for (const [value,label] of values) $(id).add(new Option(label,value)); }
function distinct(changed) {
  const other = changed === 'origin' ? 'destination' : 'origin';
  for (const option of $(other).options) option.disabled = option.value === $(changed).value;
}
async function init() {
  const response = await fetch('/api/network'); if (!response.ok) throw new Error('Could not load road network.');
  const data = await response.json(); data.nodes.forEach(n => nodes.set(n.id,n)); data.roads.forEach(r => roads.set(r.id,r));
  const stops = data.nodes.map(n => [n.id,n.name]); addOptions('origin',stops);addOptions('destination',stops);
  addOptions('period',data.periods.map(p=>[p,p]));addOptions('vehicle',data.vehicles.map(v=>[v,v[0].toUpperCase()+v.slice(1)]));
  addOptions('jamroad', data.roads.map(r => [r.id, r.name]));
  $('jamroad').value='R04';
  $('sendcar').onclick = () => act('send_car');
  $('jam').onclick = () => act('buildup', {road:$('jamroad').value});
  $('clearjam').onclick = () => act('clear_buildup');
  for (const button of document.querySelectorAll('[data-add]')) button.onclick = () => {
    $('jamroad').value = button.dataset.add; act('buildup', {road:button.dataset.add});
  };
  $('origin').value='W';$('destination').value='E'; distinct('origin');distinct('destination');buildMap();
  const m=data.metrics;
  $('modelinfo').textContent=`${m.history_rows.toLocaleString()} observations · Held-out road ETA error: ${m.mae_min.toFixed(2)} min (free-flow baseline: ${m.free_flow_mae_min.toFixed(2)} min).`;
  await act('view'); if (state) $('period').value=state.period;
  for (const id of ['origin','destination','vehicle']) $(id).onchange = () => { if(id !== 'vehicle') {distinct(id); $('comparison').replaceChildren();} act('view'); };
  $('period').onchange = () => { $('comparison').replaceChildren(); act('reset',{period:$('period').value}); };
  $('reset').onclick = () => act('reset',{period:$('period').value});
  $('send').onclick = () => {if ($('count').reportValidity() && $('count').value) act('dispatch',{count:$('count').valueAsNumber});};
  $('step').onclick = () => act('advance'); $('compare').onclick = () => act('compare');
  $('play').onclick = () => {playing=!playing; $('play').textContent=playing?'Pause':'Resume'; $('play').setAttribute('aria-pressed',String(playing));};
  setInterval(() => { if(playing && !document.hidden && !pending) act('advance'); }, 4000);
}
init().catch(e => error(e.message));
