// v53: the key destinations as pins on the map: where each pin and each name goes on the canvas, and which place a
// point of the canvas hits. Geometry only: no canvas, no page, no vehicle, no queue. view.js draws what this lays out.
export const PIN_R = 5, PIN_HIT = 11;
const overlap = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];

// Where the places go on a w x h canvas. project(xy) gives [x, y] on the canvas, textWidth(name) pixels.
// A pin is always drawn. A name goes under its pin, or above it, or to its right, or to its left: the first of
// those where it is whole on the canvas and covers no other name and no other pin. `places` comes largest first, so the bigger place takes
// its spot first; a place with no free spot shows its pin only, until the pointer is on it (`hover`, an id).
// A place without an id cannot be chosen (exploration mode plans no places): it has no pin, and its name is
// centred on the place as before v53.
export function layoutPins(places, project, w, h, textWidth, hover = null) {
  const hits = [], taken = [];
  for (const place of places) {
    const [x, y] = project(place.xy);
    if (x < -PIN_HIT || x > w + PIN_HIT || y < -PIN_HIT || y > h + PIN_HIT) continue;
    hits.push({place, x, y, box: null, pin: !!place.id, nameX: x, nameY: place.id ? y + PIN_R + 10 : y});
  }
  const dot = hit => [hit.x - PIN_R - 1, hit.y - PIN_R - 1, hit.x + PIN_R + 1, hit.y + PIN_R + 1];
  const dots = hits.filter(hit => hit.pin).map(hit => ({hit, box: dot(hit)}));
  for (const hit of hits) {
    const half = (hit.place.nameWidth ??= textWidth(hit.place.name)) / 2 + 3, side = PIN_R + 4 + half;
    const spots = hit.pin ? [[hit.x, hit.y + PIN_R + 10], [hit.x, hit.y - PIN_R - 10], [hit.x + side, hit.y], [hit.x - side, hit.y]] : [[hit.x, hit.y]];
    const boxAt = ([x, y]) => [x - half, y - 7, x + half, y + 7];
    const free = spot => {
      const box = boxAt(spot);
      if (hit.pin && (box[0] < 0 || box[2] > w || box[1] < 0 || box[3] > h)) return false;     // cut off by the edge of the map
      return !taken.some(other => overlap(box, other)) && !dots.some(other => other.hit !== hit && overlap(box, other.box));
    };
    const spot = spots.find(free) || (hit.pin && hit.place.id === hover ? spots[0] : null);
    if (!spot) continue;
    [hit.nameX, hit.nameY] = spot;
    hit.box = boxAt(spot);
    taken.push(hit.box);
  }
  return hits;
}

// The place whose pin (the nearest one within reach) or drawn name is at this point of the canvas, or null.
export function pinAt(hits, x, y) {
  let best = null, reach = PIN_HIT;
  for (const hit of hits) {
    if (!hit.pin) continue;
    const d = Math.hypot(hit.x - x, hit.y - y);
    if (d <= reach) {
      best = hit;
      reach = d;
    }
  }
  best ??= hits.find(hit => hit.pin && hit.box && x >= hit.box[0] && x <= hit.box[2] && y >= hit.box[1] && y <= hit.box[3]);
  return best?.place || null;
}
