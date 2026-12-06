"use client";

import { useRef, useState } from "react";
import { groundFor, HEIGHT, WORLD_WIDTH, type ArcadeLevel, type Ledge } from "@/lib/arcade";

const pct = (value: number, full: number) => `${value / full * 100}%`;
const bound = (value: number, low: number, high: number) => Math.min(high, Math.max(low, Math.round(value)));

export function LevelMap({ level, onMove }: { level: ArcadeLevel; onMove: (index: number, ledge: Ledge) => void }) {
  const map = useRef<HTMLDivElement>(null);
  const drag = useRef<{ index: number; firstX: number; firstY: number; original: Ledge; current: Ledge } | null>(null);
  const [preview, setPreview] = useState<{ index: number; ledge: Ledge } | null>(null);
  const position = (ledge: Ledge, dx: number, dy: number) => ({ ...ledge, x: bound(ledge.x + dx, 136, 2640), y: bound(ledge.y + dy, 252, 363) });

  return <section className="level-map-editor" aria-label="Visual level map">
    <h3>Level map</h3><p>Drag a platform, or focus it and use the arrow keys.</p>
    <div className="level-map" ref={map}>
      {groundFor(level).map((floor) => <span key={floor.x} className="level-map-floor" style={{ left: pct(floor.x, WORLD_WIDTH), width: pct(floor.width, WORLD_WIDTH) }} />)}
      <span className="level-map-anchor" style={{ left: pct(level.checkpoint, WORLD_WIDTH) }}>Flag</span>
      <span className="level-map-anchor" style={{ left: pct(level.exit, WORLD_WIDTH) }}>Exit</span>
      {level.platforms.map((original, index) => {
        const ledge = preview?.index === index ? preview.ledge : original;
        function clear() { drag.current = null; setPreview(null); }
        return <button type="button" key={index} aria-label={`Move platform ${index + 1}, x ${ledge.x}, y ${ledge.y}`}
          style={{ left: pct(ledge.x, WORLD_WIDTH), top: pct(ledge.y, HEIGHT), width: pct(ledge.width, WORLD_WIDTH) }}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            drag.current = { index, firstX: event.clientX, firstY: event.clientY, original, current: original };
          }} onPointerMove={(event) => {
            const active = drag.current;
            const bounds = map.current?.getBoundingClientRect();
            if (!active || active.index !== index || !bounds?.width || !bounds.height) return;
            active.current = position(active.original, (event.clientX - active.firstX) / bounds.width * WORLD_WIDTH,
              (event.clientY - active.firstY) / bounds.height * HEIGHT);
            setPreview({ index, ledge: active.current });
          }} onPointerUp={() => {
            const active = drag.current;
            if (active && active.index === index) onMove(index, active.current);
            clear();
          }} onPointerCancel={clear} onLostPointerCapture={clear} onKeyDown={(event) => {
            const moves: Record<string, [number, number]> = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -8], ArrowDown: [0, 8] };
            const move = moves[event.key];
            if (move) { event.preventDefault(); onMove(index, position(original, ...move)); }
          }}>{index + 1}</button>;
      })}
    </div>
  </section>;
}
