// Map view state only. It never touches vehicle pose, routes or the queue.
export const MIN_ZOOM = .1, MAX_ZOOM = 8;

export class Camera {
  constructor() {
    this.follow = true;
    this.center = [0, 0];
    this.zoom = 1;
    this.before = null;
  }
  scale(w, h) {
    return Math.min(w / 120, h / 95) * this.zoom;
  }
  sync(car) {
    if (this.follow) this.center = [car[0], car[1]];
  }
  toScreen(p, w, h) {
    const s = this.scale(w, h);
    return [w / 2 + (p[0] - this.center[0]) * s, h / 2 - (p[1] - this.center[1]) * s];
  }
  toWorld(x, y, w, h) {
    const s = this.scale(w, h);
    return [this.center[0] + (x - w / 2) / s, this.center[1] - (y - h / 2) / s];
  }
  pan(dx, dy, w, h) {
    const s = this.scale(w, h);
    this.follow = false;
    this.center = [this.center[0] - dx / s, this.center[1] + dy / s];
  }
  // Free view keeps the point under the cursor fixed; follow keeps the car centered.
  // By hand the zoom stays within MIN_ZOOM..MAX_ZOOM; from an overview (below MIN_ZOOM) it can only come back in.
  zoomAt(factor, x, y, w, h) {
    const before = this.toWorld(x, y, w, h);
    this.zoom = Math.min(MAX_ZOOM, Math.max(Math.min(MIN_ZOOM, this.zoom), this.zoom * factor));
    if (this.follow) return;
    const after = this.toWorld(x, y, w, h);
    this.center = [this.center[0] + before[0] - after[0], this.center[1] + before[1] - after[1]];
  }
  // v53: all of the given points at once (the key destinations and the car), with `margin` pixels around them
  // and `top` pixels above them (the map's buttons lie over its top edge).
  // This usually needs a zoom below the hand limit. The zoom in use before is kept for recenter().
  overview(points, w, h, margin = 46, top = margin) {
    if (!points.length) return;
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const box = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const fit = Math.min((w - 2 * margin) / Math.max(1, box[1] - box[0]), (h - top - margin) / Math.max(1, box[3] - box[2]));
    this.before ??= {zoom: this.zoom};
    this.follow = false;
    this.zoom = Math.min(MAX_ZOOM, fit / Math.min(w / 120, h / 95));
    // The middle of the points goes to the middle of the free area, which is (top - margin) / 2 px below the canvas centre.
    this.center = [(box[0] + box[1]) / 2, (box[2] + box[3]) / 2 + (top - margin) / 2 / this.scale(w, h)];
  }
  // Back to the car. After an overview this also returns to the zoom in use before it, unless the view has
  // since been zoomed in closer than that by hand.
  recenter(car) {
    this.follow = true;
    this.center = [car[0], car[1]];
    if (this.before && this.zoom < this.before.zoom) this.zoom = this.before.zoom;
    this.before = null;
  }
}
