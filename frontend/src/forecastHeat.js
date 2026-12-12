
import { weatherScore } from "./forecastVisualization.js";

export function heatAppearance(value, metric) {
  const score = weatherScore(value, metric);
  if (score === null || value === 0) return null;
  // The palette uses the measured band. Opacity controls visibility independently.
  const strength = Math.min(value / metric.limit, 1);
  return { color: metric.heatColors[score], alpha: 0.23 + 0.42 * Math.sqrt(strength) };
}

function visibleFraction(a, b, bounds) {
  let start = 0;
  let end = 1;
  for (const [axis, low, high] of [["x", bounds.left, bounds.right], ["y", bounds.top, bounds.bottom]]) {
    const delta = b[axis] - a[axis];
    if (delta === 0) {
      if (a[axis] < low || a[axis] > high) return null;
      continue;
    }
    const first = (low - a[axis]) / delta;
    const last = (high - a[axis]) / delta;
    start = Math.max(start, Math.min(first, last));
    end = Math.min(end, Math.max(first, last));
  }
  return start <= end ? [start, end] : null;
}

export function blendCorridor(path, startValue, endValue, spacing, bounds) {
  if (!Number.isFinite(startValue) || !Number.isFinite(endValue) || (startValue === 0 && endValue === 0)) return [];
  const samples = [];
  const length = path.at(-1)?.meters;
  if (!length) return samples;

  let traversed = 0;
  let lastSample = -1;
  for (let index = 1; index < path.length; index += 1) {
    const a = path[index - 1];
    const b = path[index];
    const span = Math.hypot(b.x - a.x, b.y - a.y);
    if (!span) continue;
    const visible = visibleFraction(a, b, bounds);
    if (visible) {
      const first = Math.max(lastSample + 1, Math.ceil((traversed + span * visible[0]) / spacing));
      const last = Math.floor((traversed + span * visible[1]) / spacing);
      for (let step = first; step <= last; step += 1) {
        const fraction = (step * spacing - traversed) / span;
        const progress = (a.meters + (b.meters - a.meters) * fraction) / length;
        samples.push({
          x: Math.round(a.x + (b.x - a.x) * fraction),
          y: Math.round(a.y + (b.y - a.y) * fraction),
          value: startValue + (endValue - startValue) * progress,
        });
        lastSample = step;
      }
    }
    traversed += span;
  }
  return samples;
}

export function createHeatKernel(radius) {
  const rows = [];
  for (let y = -radius; y <= radius; y += 1) {
    const extent = Math.floor(Math.sqrt(radius * radius - y * y));
    const weights = [];
    for (let x = -extent; x <= extent; x += 1) {
      const remaining = 1 - (x * x + y * y) / (radius * radius);
      weights.push(remaining * remaining);
    }
    rows.push({ y, extent, weights });
  }
  return rows;
}

export function paintHeat(image, samples, metric, kernel) {
  const { data, width, height } = image;
  data.fill(0);
  // Paint the strongest influence at each pixel without adding overlapping samples.
  for (const { x, y, value } of [...samples].sort((a, b) => b.value - a.value)) {
    const appearance = heatAppearance(value, metric);
    if (!appearance) continue;
    const rgb = parseInt(appearance.color.slice(1), 16);
    const centerAlpha = appearance.alpha * 255;
    for (const row of kernel) {
      const py = y + row.y;
      if (py < 0 || py >= height) continue;
      const first = Math.max(-row.extent, -x);
      const last = Math.min(row.extent, width - x - 1);
      for (let dx = first; dx <= last; dx += 1) {
        const index = (py * width + x + dx) * 4;
        const alpha = Math.round(centerAlpha * row.weights[dx + row.extent]);
        if (alpha <= data[index + 3]) continue;
        data[index] = rgb >> 16;
        data[index + 1] = (rgb >> 8) & 255;
        data[index + 2] = rgb & 255;
        data[index + 3] = alpha;
      }
    }
  }
}
