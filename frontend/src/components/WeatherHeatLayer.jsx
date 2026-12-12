
import { useEffect, useRef } from "react";
import L from "leaflet";
import { useMap } from "react-leaflet";
import { blendCorridor, createHeatKernel, paintHeat } from "../forecastHeat";

const PIXEL_SCALE = 2;
const METERS_PER_MILE = 1609.344;

export default function WeatherHeatLayer({ shapes, frame: preview, interval, metric, enabled }) {
  const map = useMap();
  const forecast = useRef({ shapes, preview, interval, metric, enabled });
  const scheduleDraw = useRef(null);

  useEffect(() => {
    const pane = map.getPane("forecast-heat") ?? map.createPane("forecast-heat");
    pane.style.zIndex = "420";
    pane.style.pointerEvents = "none";
    const canvas = L.DomUtil.create("canvas", "weather-heat-layer leaflet-layer leaflet-zoom-animated", pane);
    canvas.setAttribute("aria-hidden", "true");
    const context = canvas.getContext("2d");
    let frame = null;
    let image;
    let kernel;
    let previousRadius;
    let projected;
    let previousShapes;
    let previousZoom;

    function projectCorridors(shapes, zoom) {
      return shapes.map(({ segments }) => segments.map(({ positions, inRange }) => {
        if (!inRange || !positions) return null;
        let meters = 0;
        return positions.map((position, index) => {
          if (index) meters += map.distance(positions[index - 1], position);
          const { x, y } = map.project(position, zoom).divideBy(PIXEL_SCALE);
          return { x, y, meters };
        });
      }));
    }

    function draw() {
      frame = null;
      const { enabled, shapes, preview, interval, metric } = forecast.current;
      const { points } = preview;
      canvas.hidden = !enabled || points.length === 0;
      if (canvas.hidden) return;

      const size = map.getSize();
      if (!size.x || !size.y) return;
      const topLeft = map.containerPointToLayerPoint([0, 0]);
      L.DomUtil.setPosition(canvas, topLeft);
      canvas.style.width = size.x + "px";
      canvas.style.height = size.y + "px";
      const width = Math.ceil(size.x / PIXEL_SCALE);
      const height = Math.ceil(size.y / PIXEL_SCALE);
      if (!image || image.width !== width || image.height !== height) {
        canvas.width = width;
        canvas.height = height;
        image = context.createImageData(width, height);
      }

      const center = size.divideBy(2);
      const metersPerPixel = map.distance(map.containerPointToLatLng(center), map.containerPointToLatLng(center.add([1, 0])));
      const shortSide = Math.min(size.x, size.y);
      const earthFootprint = (28_000 + (interval ?? 25) * METERS_PER_MILE * 0.35) / metersPerPixel;
      const footprint = Math.min(104, shortSide * 0.20, Math.max(36, shortSide * 0.12, earthFootprint));
      const radius = Math.round(footprint / PIXEL_SCALE);
      if (radius !== previousRadius) {
        kernel = createHeatKernel(radius);
        previousRadius = radius;
      }

      const samples = [];
      for (const [lat, lon, value] of points) {
        const point = map.latLngToContainerPoint([lat, lon]);
        const x = Math.round(point.x / PIXEL_SCALE);
        const y = Math.round(point.y / PIXEL_SCALE);
        if (x >= -radius && y >= -radius && x < width + radius && y < height + radius) {
          samples.push({ x, y, value });
        }
      }
      const zoom = map.getZoom();
      if (shapes !== previousShapes || zoom !== previousZoom) {
        projected = projectCorridors(shapes, zoom);
        previousShapes = shapes;
        previousZoom = zoom;
      }
      const origin = map.getPixelBounds().min.divideBy(PIXEL_SCALE);
      const bounds = {
        left: origin.x - radius, top: origin.y - radius,
        right: origin.x + width + radius, bottom: origin.y + height + radius,
      };
      projected.forEach((paths, routeIndex) => {
        const readings = preview.routes[routeIndex].samples;
        paths.forEach((path, index) => {
          if (!path) return;
          const local = blendCorridor(path, readings[index].value, readings[index + 1].value, Math.max(2, radius * 0.38), bounds);
          for (const point of local) {
            samples.push({ x: Math.round(point.x - origin.x), y: Math.round(point.y - origin.y), value: point.value });
          }
        });
      });
      paintHeat(image, samples, metric, kernel);
      context.putImageData(image, 0, 0);
    }

    function schedule() {
      if (frame === null) frame = requestAnimationFrame(draw);
    }

    function animateZoom({ center, zoom }) {
      const scale = map.getZoomScale(zoom);
      const centerShift = map.project(map.getCenter(), zoom).subtract(map.project(center, zoom));
      const offset = map.getSize().multiplyBy((1 - scale) / 2)
        .add(centerShift).add(map.containerPointToLayerPoint([0, 0]));
      L.DomUtil.setTransform(canvas, offset, scale);
    }

    scheduleDraw.current = schedule;
    schedule();
    map.on("moveend zoomend resize", schedule);
    map.on("zoomanim", animateZoom);
    return () => {
      map.off("moveend zoomend resize", schedule);
      map.off("zoomanim", animateZoom);
      if (frame !== null) cancelAnimationFrame(frame);
      scheduleDraw.current = null;
      canvas.remove();
    };
  }, [map]);

  useEffect(() => {
    forecast.current = { shapes, preview, interval, metric, enabled };
    scheduleDraw.current?.();
  }, [shapes, preview, interval, metric, enabled]);

  return null;
}
