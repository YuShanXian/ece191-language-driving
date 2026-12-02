// v52: the destination list. Every named place a checked route can end at, as the scene reply gives them
// (engine/places.py, catalog). Choosing a row queues one navigate_to step that carries the place's id:
// no language model and no name matching, and the same route search and checks as a typed "take me to ...".
// This module owns the list's own elements only; it never touches the vehicle, the queue or the map view.
import {directStage} from './pipeline.js';

export const GROUPS = [
  ['Hotels and casinos', ['hotel', 'casino']],
  ['Shopping malls', ['mall']],
  ['Attractions, venues and museums', ['attraction', 'venue', 'museum']],
  ['Food and drink', ['food']],
  ['Shops', ['shop']],
  ['Parking', ['parking']],
  ['Other places', []] // every kind not named above
];

export function groupOf(kind) {
  const i = GROUPS.findIndex(([, kinds]) => kinds.includes(kind));
  return i < 0 ? GROUPS.length - 1 : i;
}

// The step a chosen row becomes. `shared` says other rows carry the same name, so the big place beside it is added.
// v53: the same step for a key destination clicked on the map (`from` = 'map'); the note says where it was chosen.
export function destinationStage(place, shared = false, from = 'list') {
  return {
    ...directStage('navigate_to'),
    source_clause: `Take me to ${place.name}${shared && place.near ? ` (near ${place.near})` : ''}.`,
    place_text: place.name,
    place_role: 'destination',
    place_id: place.id,
    notes: [from === 'map' ? 'Chosen on the map.' : 'Chosen from the destination list.']
  };
}

export function distanceText(meters) {
  if (!Number.isFinite(meters)) return '';
  return meters < 995 ? `${Math.max(10, Math.round(meters / 10) * 10)} m` : `${(meters / 1000).toFixed(1)} km`;
}

export class DestinationMenu {
  // panel: the <details> element; position: () => [x, y] of the car;
  // onChoose: (place, shared) => false when nothing was queued (the map is still loading)
  constructor({panel, position, onChoose}) {
    this.panel = panel;
    this.position = position;
    this.onChoose = onChoose;
    this.places = [];
    this.rows = new Map();
    const find = selector => panel.querySelector(selector);
    this.count = find('#destinationCount');
    this.filter = find('#destinationFilter');
    this.order = find('#destinationOrder');
    this.status = find('#destinationStatus');
    this.groups = find('#destinationGroups');
    this.filter.addEventListener('input', () => this.arrange());
    this.order.addEventListener('change', () => this.arrange());
    panel.addEventListener('toggle', () => { if (panel.open) this.arrange(); });
    this.groups.addEventListener('click', event => {
      const button = event.target.closest('button.destination');
      const place = button && this.places.find(p => p.id === button.dataset.id);
      // Once a trip is queued the filter has done its work: the list is whole again the next time it is opened.
      if (place && this.onChoose(place, this.sharedNames.has(place.name)) !== false) {
        this.filter.value = '';
        this.arrange();
      }
    });
    this.setPlaces([], 'The map is still loading.');
  }
  setPlaces(places, message = '') {
    this.places = places;
    this.message = message;
    this.sharedNames = new Set(places.filter((p, i) => places.some((q, j) => i !== j && q.name === p.name)).map(p => p.name));
    this.rows.clear();
    this.groups.replaceChildren();
    this.sections = GROUPS.map(([title], index) => {
      const section = document.createElement('details');
      section.className = 'destination-group';
      section.dataset.group = index;
      section.open = index === 0;
      const summary = document.createElement('summary'), list = document.createElement('ul');
      section.append(summary, list);
      return {section, summary, list, title, places: []};
    });
    for (const place of places) {
      const group = this.sections[groupOf(place.kind)];
      const item = document.createElement('li'), button = document.createElement('button');
      const name = document.createElement('span'), meta = document.createElement('span');
      button.type = 'button';
      button.className = 'destination';
      button.dataset.id = place.id;
      name.className = 'destination-name';
      name.textContent = place.name;
      meta.className = 'destination-meta';
      button.append(name, meta);
      button.title = `Plan a checked route to ${place.name} and stop at its arrival point`;
      item.append(button);
      group.places.push(place);
      this.rows.set(place.id, {place, item, meta, group, text: `${place.name} ${place.near || ''} ${place.kind}`.toLowerCase()});
    }
    for (const group of this.sections) if (group.places.length) this.groups.append(group.section);
    // The box keeps its height (style.css), so a message goes inside it and the page below never moves.
    this.note = document.createElement('p');
    this.note.className = 'destination-empty';
    this.groups.append(this.note);
    this.filter.disabled = this.order.disabled = !places.length;
    this.count.textContent = places.length ? `· ${places.length} places` : '';
    this.panel.dataset.places = places.length;
    this.arrange();
  }
  measure() {
    const car = this.position();
    for (const row of this.rows.values()) {
      row.distance = Math.hypot(row.place.xy[0] - car[0], row.place.xy[1] - car[1]);
      const text = `${row.place.kind}${row.place.near ? ` · near ${row.place.near}` : ''} · ${distanceText(row.distance)}`;
      if (row.meta.textContent !== text) row.meta.textContent = text;
    }
    return car;
  }
  // Filter, order and counts. Rows are moved, not rebuilt.
  arrange() {
    this.measure();
    const words = this.filter.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const byName = this.order.value === 'name';
    let shown = 0;
    for (const group of this.sections) {
      const rows = group.places.map(place => this.rows.get(place.id)).filter(row => words.every(word => row.text.includes(word)));
      rows.sort((a, b) => byName ? a.place.name.localeCompare(b.place.name) || a.distance - b.distance : a.distance - b.distance || a.place.name.localeCompare(b.place.name));
      group.list.replaceChildren(...rows.map(row => row.item));
      group.summary.textContent = words.length ? `${group.title} · ${rows.length} of ${group.places.length}` : `${group.title} · ${group.places.length}`;
      group.section.hidden = !rows.length;
      // While a filter is typed, every group that has a match shows it; without one, the groups keep how they were left.
      if (words.length) {
        group.before ??= group.section.open;
        group.section.open = true;
      } else if (group.before != null) {
        group.section.open = group.before;
        group.before = null;
      }
      shown += rows.length;
    }
    this.status.textContent = words.length && this.places.length ? `${shown} of ${this.places.length} shown` : '';
    this.note.textContent = !this.places.length ? this.message : shown ? '' : 'No listed place matches these words.';
    this.note.hidden = !this.note.textContent;
    this.panel.dataset.shown = shown;
  }
  // Called about once a second: while the list is open the distances follow the car. The rows keep their order until the list
  // is opened again or the filter or the order is changed, so nothing moves under the reader or under a click.
  refresh() {
    if (this.panel.open && this.places.length) this.measure();
  }
}
