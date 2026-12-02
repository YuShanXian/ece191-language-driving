// v53: the destination pins on the map: where pins and names go, and which place a click hits.
//   node --test tests/place_pins.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import {layoutPins, pinAt, PIN_R, PIN_HIT} from '../web/place-pins.js';
import {Camera} from '../web/camera.js';
import {destinationStage} from '../web/destinations.js';
const W = 900, H = 530, width = name => name.length * 6;
const flat = xy => xy;                                  // canvas coordinates given directly
const place = (id, name, x, y) => ({id, name, full: name + ' Resort', xy: [x, y]});
const fresh = list => list.map(p => ({...p}));          // layoutPins caches the name width on the place
const overlap = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
const dot = hit => [hit.x - PIN_R, hit.y - PIN_R, hit.x + PIN_R, hit.y + PIN_R];
// No drawn name covers another drawn name, or the pin of another place.
function clean(hits) {
  for (const a of hits) for (const b of hits) {
    if (a === b || !a.box) continue;
    if (b.box && overlap(a.box, b.box)) return false;
    if (b.pin && overlap(a.box, dot(b))) return false;
  }
  return true;
}
// A place whose four name spots are each under the pin of a neighbour listed before it.
function boxedIn() {
  const half = width('Middle') / 2 + 3, side = PIN_R + 4 + half, x = 400, y = 300;
  return fresh([place('s', 'S', x, y + PIN_R + 10), place('n', 'N', x, y - PIN_R - 10), place('e', 'E', x + side, y), place('w', 'W', x - side, y),
                place('middle', 'Middle', x, y)]);
}

test('every place on the canvas gets a pin; one off the canvas gets none', () => {
  const hits = layoutPins(fresh([place('a', 'Alpha', 100, 100), place('b', 'Beta', 500, 300), place('c', 'Gamma', 2000, 100)]), flat, W, H, width);
  assert.deepEqual(hits.map(h => h.place.id), ['a', 'b']);
  assert(hits.every(h => h.pin && h.box));
});
test('with room, a name sits under its pin, centred on it', () => {
  const [a] = layoutPins(fresh([place('a', 'Alpha', 100, 100)]), flat, W, H, width);
  assert(a.box[1] >= a.y + PIN_R, 'the name starts below the pin');
  assert.equal((a.box[0] + a.box[2]) / 2, a.x);
  assert.deepEqual([a.nameX, a.nameY], [a.x, a.y + PIN_R + 10]);
});
test('two places close together both keep pin and name: the names take different sides and cover nothing', () => {
  const hits = layoutPins(fresh([place('big', 'Big Place', 100, 100), place('small', 'Small Place', 110, 104)]), flat, W, H, width);
  assert(hits.every(h => h.pin && h.box));
  assert(clean(hits));
});
test('a name never covers the pin of another place: it moves to another side of its own pin', () => {
  const hits = layoutPins(fresh([place('a', 'A long name here', 100, 100), place('b', 'B', 110, 100 + PIN_R + 10)]), flat, W, H, width);
  assert(hits[0].box, 'the bigger place keeps its name');
  assert(hits[0].nameY < hits[0].y, 'above its pin, because the spot below holds the other pin');
  assert(clean(hits));
  assert.equal(pinAt(hits, 110, 100 + PIN_R + 10).id, 'b');
});
test('in a row of pins along a street, no name covers a pin or another name', () => {
  const row = fresh(Array.from({length: 9}, (_, i) => place('p' + i, 'Resort number ' + i, 300 + (i % 2) * 14, 60 + i * 22)));
  const hits = layoutPins(row, flat, W, H, width);
  assert.equal(hits.filter(h => h.pin).length, 9);
  assert(hits.filter(h => h.box).length >= 6);
  assert(clean(hits));
});
test('a name is never cut off by the edge of the map: beside the left edge it goes to the right of its pin', () => {
  const [edge] = layoutPins(fresh([place('edge', 'A name of some length', 20, 250)]), flat, W, H, width);
  assert(edge.box && edge.box[0] >= 0 && edge.box[2] <= W);
  const [corner] = layoutPins(fresh([place('corner', 'A name of some length', 20, H - 12)]), flat, W, H, width);
  assert(corner.box && corner.box[0] >= 0 && corner.box[3] <= H);
  assert(corner.nameX > corner.x && corner.nameY === corner.y, 'to the right of the pin');
});
test('a place with no free side shows its pin only; under the pointer it shows its name all the same', () => {
  const hits = layoutPins(boxedIn(), flat, W, H, width);
  const middle = hits.find(h => h.place.id === 'middle');
  assert(middle.pin && middle.box === null);
  const hovered = layoutPins(boxedIn(), flat, W, H, width, 'middle').find(h => h.place.id === 'middle');
  assert(hovered.box, 'the hovered place is named');
});
test('a click on a pin, or within reach of it, chooses that place; the nearest pin wins', () => {
  const hits = layoutPins(fresh([place('a', 'Alpha', 100, 100), place('b', 'Beta', 112, 100)]), flat, W, H, width);
  assert.equal(pinAt(hits, 100, 100).id, 'a');
  assert.equal(pinAt(hits, 100 - PIN_HIT + 1, 100).id, 'a');
  assert.equal(pinAt(hits, 107, 100).id, 'b');
  assert.equal(pinAt(hits, 105, 100).id, 'a');
});
test('a click on a drawn name chooses its place; a click on empty map chooses nothing', () => {
  const hits = layoutPins(fresh([place('a', 'Alpha', 100, 100)]), flat, W, H, width);
  assert.equal(pinAt(hits, 100 + 12, hits[0].nameY).id, 'a');
  assert.equal(pinAt(hits, 400, 400), null);
  assert.equal(pinAt(hits, 100 + PIN_HIT + 30, 100), null);
});
test('a name that was not drawn cannot be clicked', () => {
  const hits = layoutPins(boxedIn(), flat, W, H, width);
  const middle = hits.find(h => h.place.id === 'middle');
  assert.equal(middle.box, null);
  // Where the name would have been, under the pin, at its left end: beyond the reach of every pin.
  const x = middle.x - width('Middle') / 2, y = middle.y + PIN_R + 16;
  assert(hits.every(h => Math.hypot(h.x - x, h.y - y) > PIN_HIT));
  assert(hits.every(h => !h.box || !(x >= h.box[0] && x <= h.box[2] && y >= h.box[1] && y <= h.box[3])), 'no other name lies there');
  assert.equal(pinAt(hits, x, y), null);
});
test('a place without an id (exploration mode) is a name only and is never chosen', () => {
  const hits = layoutPins(fresh([{name: 'Alpha', xy: [100, 100]}]), flat, W, H, width);
  assert.equal(hits[0].pin, false);
  assert.deepEqual([hits[0].nameX, hits[0].nameY], [100, 100]);
  assert.equal(pinAt(hits, 100, 100), null);
});
test('with the overview of the camera every pin is on the canvas, below the buttons, and can be hit where it is drawn', () => {
  const places = fresh([place('n', 'North', 150, 2900), place('s', 'South', -300, -2400), place('m', 'Middle', 0, 0)]);
  const camera = new Camera();
  camera.sync([0, 0]);
  camera.overview([...places.map(p => p.xy), [0, 0]], W, H, 46, 72);
  const hits = layoutPins(places, xy => camera.toScreen(xy, W, H), W, H, width);
  assert.equal(hits.length, 3);
  for (const hit of hits) {
    assert(hit.x >= 46 - 1e-6 && hit.x <= W - 46 + 1e-6 && hit.y >= 72 - 1e-6 && hit.y <= H - 46 + 1e-6);
    assert.equal(pinAt(hits, hit.x, hit.y).id, hit.place.id);
  }
});
test('the step a clicked pin queues carries the id and says it was chosen on the map', () => {
  const stage = destinationStage({id: 'way/1', name: 'Bellagio Hotel & Casino'}, false, 'map');
  assert.equal(stage.action, 'navigate_to');
  assert.equal(stage.place_id, 'way/1');
  assert.equal(stage.place_role, 'destination');
  assert.equal(stage.source_clause, 'Take me to Bellagio Hotel & Casino.');
  assert.deepEqual(stage.notes, ['Chosen on the map.']);
  assert.deepEqual(destinationStage({id: 'way/1', name: 'X'}).notes, ['Chosen from the destination list.']);
});
