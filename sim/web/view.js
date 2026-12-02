import {motionStatus} from './motion-status.js';
import {stopStatus} from './stop-status.js';
import {Camera, MIN_ZOOM, MAX_ZOOM} from './camera.js';
// v53: a key destination on the map is a pin and, where there is room, its name. Both can be clicked.
import {layoutPins, pinAt, PIN_R} from './place-pins.js';
const NAME_FONT = '600 11px system-ui, sans-serif';
const labels = {
  parsing: 'Parsing language',
  braking_reverse: 'Stopping before reverse',
  braking_maneuver: 'Stopping to maneuver',
  queued: 'Queued',
  planning: 'Checking route',
  waiting: 'Waiting',
  approaching: 'Approaching',
  executing: 'Executing',
  completed: 'Completed',
  applied: 'Applied',
  blocked: 'Route ended',
  timed_out: 'Not executed: timeout',
  error: 'Request failed',
  unsupported: 'Needs clarification',
  cancelled: 'Cancelled',
  skipped: 'Skipped',
  stopping: 'Stopping'
};
export class View {
  constructor(vehicle, pipeline) {
    this.vehicle = vehicle;
    this.pipeline = pipeline;
    this.roads = [];
    this.bounds = [];
    this.roadsCoarse = [];
    this.roadLayer = null;
    this.roadLayerKey = null;
    this.roadsVersion = 0;
    this.canvas = document.querySelector('#map');
    this.ctx = this.canvas.getContext('2d');
    this.lastUI = 0;
    this.layoutShifts = 0;
    this.stall = 0;
    this.longestStall = 0;
    this.queueFocusSignature = null;
    document.querySelector('#followQueue').addEventListener('change',()=>{this.queueFocusSignature=null;});
    this.camera = new Camera();
    this.mapStatus = null;
    // v53: the key destinations (scene reply, engine/places.py labels), where each was last drawn, the one under
    // the pointer, and what a click on one does (set by app.js: this module never touches the queue itself).
    this.places = [];
    this.placeHits = [];
    this.hover = null;
    this.onPlace = null;
    this.bindMapControls();
    try {
      new PerformanceObserver(list => {
        for (const e of list.getEntries())
          if (!e.hadRecentInput) this.layoutShifts += e.value > .01 ? 1 : 0;
      }).observe({
        type: 'layout-shift',
        buffered: true
      });
    } catch {}
  }
  bindMapControls() {
    const canvas = this.canvas, camera = this.camera, $ = id => document.getElementById(id);
    const size = () => [canvas.clientWidth, canvas.clientHeight];
    let drag = null;
    canvas.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      drag = {id: e.pointerId, x: e.clientX, y: e.clientY, moved: false};
      canvas.setPointerCapture(e.pointerId);
    });
    const at = e => {
      const box = canvas.getBoundingClientRect();
      return [e.clientX - box.left, e.clientY - box.top];
    };
    canvas.addEventListener('pointermove', e => {
      if (!drag) this.setHover(this.placeAt(...at(e)));
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      // A click with a slightly unsteady hand must not drop out of follow mode.
      if (!drag.moved && Math.hypot(dx, dy) < 3) return;
      drag.moved = true;
      drag.x = e.clientX;
      drag.y = e.clientY;
      camera.pan(dx, dy, ...size());
      canvas.classList.add('dragging');
      this.setHover(null);
    });
    const release = e => {
      if (!drag || e.pointerId !== drag.id) return;
      // v53: a press and release without a drag, on a destination's pin or name, chooses that destination.
      const place = !drag.moved && e.type === 'pointerup' ? this.placeAt(...at(e)) : null;
      drag = null;
      canvas.classList.remove('dragging');
      if (place) this.onPlace?.(place);
    };
    canvas.addEventListener('pointerup', release);
    canvas.addEventListener('pointercancel', release);
    canvas.addEventListener('pointerleave', () => this.setHover(null));
    canvas.addEventListener('wheel', e => {
      e.preventDefault();
      const box = canvas.getBoundingClientRect();
      camera.zoomAt(Math.exp(-e.deltaY * .0015), e.clientX - box.left, e.clientY - box.top, ...size());
    }, {passive: false});
    const step = factor => {
      const [w, h] = size();
      camera.zoomAt(factor, w / 2, h / 2, w, h);
    };
    $('mapZoomIn').addEventListener('click', () => step(1.25));
    $('mapZoomOut').addEventListener('click', () => step(.8));
    $('mapFollow').addEventListener('click', () => camera.recenter(this.vehicle.pose.xy));
    // v53: every key destination and the car in one view, to choose one with a click.
    // The buttons lie over the top of the map, so the pins are kept below them.
    $('mapPlaces').addEventListener('click', () => camera.overview([...this.places.filter(p => p.id).map(p => p.xy), this.vehicle.pose.xy], ...size(), 46, 72));
  }
  // The key destination whose pin (first) or drawn name is at this point of the canvas, as last drawn.
  placeAt(x, y) {
    return pinAt(this.placeHits, x, y);
  }
  setHover(place) {
    const id = place?.id || null;
    if (id === this.hover) return;
    this.hover = id;
    this.canvas.classList.toggle('pointing', !!id);
    this.canvas.title = place ? `Drive to ${place.full || place.name}` : '';
  }
  setPlaces(places) {
    this.places = places || [];
    this.placeHits = [];
    this.setHover(null);
    this.mapStatus = null;
  }
  // A new scene starts centered on its car; the chosen zoom level is kept.
  recenterMap() {
    this.camera.recenter(this.vehicle.pose.xy);
  }
  renderMapStatus() {
    const c = this.camera, percent = c.zoom < .1 ? Number((c.zoom * 100).toFixed(1)) : Math.round(c.zoom * 100);
    const pins = this.places.filter(p => p.id).length, signature = `${c.follow}|${percent}|${pins}`;
    const canvas = this.canvas;
    canvas.dataset.follow = c.follow;
    canvas.dataset.zoom = c.zoom;
    canvas.dataset.center = c.center.join(',');
    if (signature === this.mapStatus) return;
    this.mapStatus = signature;
    const $ = id => document.getElementById(id);
    $('mapStatus').textContent = `${c.follow ? 'Following car' : 'Free view'} · ${percent}%`;
    $('mapFollow').setAttribute('aria-pressed', c.follow);
    $('mapFollow').classList.toggle('active', c.follow);
    $('mapFollow').textContent = c.follow ? 'Following car' : 'Follow car';
    $('mapZoomIn').disabled = c.zoom >= MAX_ZOOM;
    $('mapZoomOut').disabled = c.zoom <= MIN_ZOOM;
    $('mapPlaces').disabled = !pins;
    $('mapPlaces').textContent = pins ? `Show all ${pins} destinations` : 'No destinations';
  }
  setRoads(roads) {
    this.roads = roads;
    this.bounds = roads.map(p => p.reduce((b, q) => [Math.min(b[0], q[0]), Math.max(b[1], q[0]), Math.min(b[2], q[1]), Math.max(b[3], q[1])], [Infinity, -Infinity, Infinity, -Infinity]));
    // v53: for the far view (below 5%, where a pixel is 4 m and more) every fourth point of an outline is enough.
    this.roadsCoarse = roads.map(p => p.filter((q, i) => i % 4 === 0 || i === p.length - 1));
    this.roadLayerKey = null;
    this.roadsVersion = (this.roadsVersion || 0) + 1;
  }
  render(now, dt, moved) {
    const v = this.vehicle,
      canvas = this.canvas,
      ctx = this.ctx,
      w = canvas.clientWidth,
      h = canvas.clientHeight,
      dpr = devicePixelRatio;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const camera = this.camera, car = v.pose.xy;
    camera.sync(car);
    const scale = camera.scale(w, h), center = camera.center;
    const trace = (points, target = ctx) => {
      points.forEach((p, i) => {
        const x = w / 2 + (p[0] - center[0]) * scale,
          y = h / 2 - (p[1] - center[1]) * scale;
        i ? target.lineTo(x, y) : target.moveTo(x, y);
      });
    };
    const drawLine = (points, color, width) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.beginPath();
      trace(points);
      ctx.stroke();
    };
    // One path for all visible roads, so a zoomed-out map stays smooth.
    const reachX = w / 2 / scale + 15, reachY = h / 2 / scale + 15;
    const drawRoads = target => {
      // v53: far out (the overview of all destinations) a lane is a fraction of a pixel wide and its outline all
      // but vanishes, so the roads are drawn darker there, from the thinned outlines.
      const list = camera.zoom < .05 ? this.roadsCoarse : this.roads;
      target.strokeStyle = camera.zoom < .05 ? '#8fa3b3' : camera.zoom < .1 ? '#aebdc9' : '#ccd7e0';
      target.lineWidth = 1;
      target.beginPath();
      for (let i = 0; i < list.length; i++) {
        const b = this.bounds[i];
        if (b[1] > center[0] - reachX && b[0] < center[0] + reachX && b[3] > center[1] - reachY && b[2] < center[1] + reachY) trace(list[i], target);
      }
      target.stroke();
    };
    if (camera.follow) drawRoads(ctx);
    else {
      // v53: a free view stands still while the car drives, and the overview shows every road of the map
      // (150,000 outline points). The roads are drawn once into their own bitmap and copied until the view changes.
      const key = [canvas.width, canvas.height, camera.zoom, center[0], center[1], this.roadsVersion].join('|');
      if (key !== this.roadLayerKey) {
        const layer = this.roadLayer ??= document.createElement('canvas');
        if (layer.width !== canvas.width || layer.height !== canvas.height) {
          layer.width = canvas.width;
          layer.height = canvas.height;
        }
        const paint = layer.getContext('2d');
        paint.setTransform(dpr, 0, 0, dpr, 0, 0);
        paint.clearRect(0, 0, w, h);
        drawRoads(paint);
        this.roadLayerKey = key;
      }
      ctx.drawImage(this.roadLayer, 0, 0, w, h);
    }
    // v50: names of the big places (from OpenStreetMap), so a destination can be picked by looking at the map.
    // v53: each is a pin that can be clicked (and its name, where one is drawn). The list comes largest place
    // first, so where two names would overlap the bigger place keeps its name; a pin is always drawn.
    let hits = [], shown = 0;
    if (this.places.length) {
      ctx.font = NAME_FONT;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      hits = layoutPins(this.places, xy => camera.toScreen(xy, w, h), w, h, name => ctx.measureText(name).width, this.hover);
      const drawName = (hit, color) => {
        ctx.lineWidth = 3;
        ctx.strokeStyle = '#fbfdfe';
        ctx.strokeText(hit.place.name, hit.nameX, hit.nameY);
        ctx.fillStyle = color;
        ctx.fillText(hit.place.name, hit.nameX, hit.nameY);
      };
      const drawPin = (hit, radius, color) => {
        ctx.beginPath();
        ctx.arc(hit.x, hit.y, radius, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#ffffff';
        ctx.stroke();
      };
      for (const hit of hits) if (hit.box && (!hit.pin || hit.place.id !== this.hover)) {
        drawName(hit, hit.pin ? '#5b7282' : '#7b8f9c');
        shown++;
      }
      for (const hit of hits) if (hit.pin && hit.place.id !== this.hover) drawPin(hit, PIN_R, '#3b7ea1');
      // The one under the pointer, on top: a filled plate behind its name, so it reads over anything.
      const pointed = this.hover && hits.find(hit => hit.pin && hit.place.id === this.hover);
      if (pointed) {
        ctx.fillStyle = '#ffffff';
        ctx.strokeStyle = '#c2410c';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.rect(pointed.box[0] - 2, pointed.box[1] - 1, pointed.box[2] - pointed.box[0] + 4, pointed.box[3] - pointed.box[1] + 2);
        ctx.fill();
        ctx.stroke();
        drawName(pointed, '#7c2d12');
        drawPin(pointed, PIN_R + 2, '#c2410c');
        shown++;
      } else if (this.hover) this.setHover(null);     // the view moved it off the canvas
      ctx.textAlign = 'start';
    }
    this.placeHits = hits;
    canvas.dataset.placeLabels = shown;
    canvas.dataset.placePins = hits.filter(hit => hit.pin).length;
    canvas.dataset.hoverPlace = this.hover || '';
    if (v.route) {
      // The whole remaining route, since the view can now reach all of it.
      const p = v.route.points.filter((point, i) => v.route.arc[i] >= v.distance - 8);
      drawLine(p, v.route.reverse ? '#8854b8' : '#128995', 2.5);
      if (!v.route.reverse) for (const segment of v.route.segments) {
        if (!segment.node_id.startsWith('J_')) continue;
        const visible = v.route.points.filter((point, i) =>
          v.route.arc[i] >= Math.max(segment.start, v.distance - 8) &&
          v.route.arc[i] <= segment.end);
        drawLine(visible, '#d48714', 3);
      }
    }
    const [carX, carY] = camera.toScreen(car, w, h);
    // True 4.8 m x 2.0 m size when zoomed in; never smaller than the usual marker.
    const carLength = Math.max(24, 4.8 * scale), carWidth = Math.max(12, 2 * scale);
    ctx.save();
    ctx.translate(carX, carY);
    ctx.rotate(-v.pose.heading);
    ctx.fillStyle = '#123e59';
    ctx.fillRect(-carLength / 2, -carWidth / 2, carLength, carWidth);
    ctx.fillStyle = '#b7e5ef';
    ctx.fillRect(carLength * .125, -carWidth / 3, carLength * .21, carWidth * 2 / 3);
    ctx.restore();
    // v50: where a route to a named place ends. Drawn after the car, as a ring, so it is still seen on arrival.
    // v53: the ring of a finished trip stays only when the car arrived; a cancelled or failed trip leaves none.
    const last = this.pipeline.rows.at(-1);
    const place = (this.pipeline.current || (last?.status === 'completed' ? last : null))?.destination;
    canvas.dataset.destination = place?.xy ? place.name : '';
    canvas.dataset.destinationName = '';
    if (place?.xy) {
      const [px, py] = camera.toScreen(place.xy, w, h);
      const ring = Math.max(9, carLength * .75);
      ctx.beginPath();
      ctx.arc(px, py, ring, 0, Math.PI * 2);
      ctx.lineWidth = 5;
      ctx.strokeStyle = '#ffffff';
      ctx.stroke();
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = '#c2410c';
      ctx.stroke();
      ctx.font = '600 12px system-ui, sans-serif';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      // v53: far out, the ring sits on the place's own pin, and its name would be printed a second time beside the
      // pin's, over the names of the neighbours. While the named pin is that close to the ring, the pin's name is
      // the one that stays; zoomed in, where the arrival point and the pin are apart, the ring keeps its name.
      const named = hits.find(hit => hit.box && hit.place.id === place.id);
      const beside = !!named && Math.hypot(named.x - px, named.y - py) < ring + 30;
      canvas.dataset.destinationName = beside ? 'pin' : 'ring';
      if (!beside) {
        ctx.lineWidth = 4;
        ctx.strokeStyle = '#ffffff';
        ctx.strokeText(place.name, px + ring + 6, py);
        ctx.fillStyle = '#7c2d12';
        ctx.fillText(place.name, px + ring + 6, py);
      }
    }
    const shouldMove = !v.paused && v.route && !v.ended && v.target > .1;
    this.stall = shouldMove && moved < .0001 ? this.stall + dt : 0;
    this.longestStall = Math.max(this.longestStall, this.stall);
    this.renderMapStatus();
    if (now - this.lastUI < 100) return;
    this.lastUI = now;
    this.renderUI();
  }
  renderUI() {
    const v = this.vehicle,
      p = this.pipeline,
      row = p.current,
      $ = id => document.getElementById(id);
    $('motionStatus').textContent = motionStatus(v);
    if (row?.phases) $('motionStatus').textContent += ` · Phase ${row.phaseIndex+1}/${row.phases.length}`;
    $('driveMonitor').textContent = `Moving time ${v.movingSeconds.toFixed(1)} s · Distance ${v.totalDistance.toFixed(1)} m · Position (${v.pose.xy.map(x=>x.toFixed(2)).join(', ')}) · Speed ${(v.speed*3.6).toFixed(1)} km/h · Position jumps ${v.jumps} · Layout shifts ${this.layoutShifts} · Longest stall ${this.longestStall.toFixed(1)} s · Last plan ${p.lastLatency.toFixed(0)} ms`;
    const stopped=stopStatus(v.route);
    $('state').textContent = v.paused ? 'Paused' : v.ended ? stopped.title : row ? `${labels[row.status]} · ${row.stage.source_clause}` : v.speed > .05 ? 'Following the road' : 'Ready for an instruction';
    $('detail').textContent = v.paused ? 'Playback is paused. Play resumes from the same position.' : v.ended ? stopped.detail : row?.reason || (v.speed > .05 ? 'The vehicle keeps moving while the next instruction is planned.' : 'Choose a direct command or enter a driving instruction.');
    $('pause').textContent = v.paused ? 'Play' : 'Pause';
    $('pipelineSummary').textContent = row ? `Step ${p.index+1}/${p.rows.length} · ${labels[row.status]||row.status}` + (row.status === 'approaching' ? ` · ${Math.max(0,row.begin-v.distance).toFixed(1)} m to maneuver` : ['waiting', 'planning'].includes(row.status) ? ` · ${Math.max(0,row.timeout-row.waited).toFixed(1)} s left` : '') : `Pipeline finished · ${p.rows.filter(r=>['completed','applied'].includes(r.status)).length}/${p.rows.length} steps completed`;
    $('retryQueue').disabled = $('skipQueue').disabled = !p.blocked;
    const parent = $('pipelineRows');
    while (parent.children.length > p.rows.length) parent.lastChild.remove();
    p.rows.forEach((item, i) => {
      let element = parent.children[i];
      if (!element) {
        element = document.createElement('div');
        parent.append(element);
      }
      element.dataset.stageId = item.id;
      if (i === p.index) element.setAttribute('aria-current','step');
      else element.removeAttribute('aria-current');
      const signature = JSON.stringify([item.stage.source_clause, item.status, item.reason,item.taskSteps,item.planReason]);
      if (element.dataset.signature === signature) return;
      element.dataset.signature = signature;
      element.className = 'row ' + item.status;
      element.replaceChildren();
      const name = document.createElement('strong');
      name.textContent = `${i+1}. ${item.stage.source_clause}`;
      const status = document.createElement('span');
      status.textContent = labels[item.status] || item.status;
      const reason = document.createElement('small');
      reason.textContent = item.reason || 'Starts when the preceding step finishes or times out.';
      element.append(name, status, reason);
      if (item.planReason && item.planReason !== item.reason && item.taskSteps?.length) {
        // The plan's summary (route length, turns, what was assumed) stays readable while the steps run.
        const plan = document.createElement('small');
        plan.className = 'plan-summary';
        plan.textContent = item.planReason;
        element.append(plan);
      }
      if (item.taskSteps?.length) {
        const steps=document.createElement('ol');steps.className='task-steps';
        for(const step of item.taskSteps){const li=document.createElement('li');li.className=step.status;
          li.textContent=step.label+' · '+({pending:'Pending',active:'In progress',completed:'Completed'}[step.status]);steps.append(li);}
        element.append(steps);
      }
    });
    const focusIndex=Math.min(p.index,p.rows.length-1),focus=parent.children[focusIndex];
    if (focus && $('followQueue').checked) {
      const signature=JSON.stringify([p.generation,focus.dataset.stageId,p.current?.status,parent.scrollHeight,focus.offsetHeight]);
      if (signature!==this.queueFocusSignature) {
        // Scroll only the queue, never the page or map. Manual history browsing
        // remains possible between state transitions, or with follow unchecked.
        parent.scrollTop=Math.max(0,focus.offsetTop-8);
        this.queueFocusSignature=signature;
      }
    }
  }
}
