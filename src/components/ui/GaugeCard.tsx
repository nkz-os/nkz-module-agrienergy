/**
 * GaugeCard — Reusable radial semi-circular gauge with SVG.
 * Compact card designed for sidebar (320-400px) context panels.
 */
import React from 'react';

interface GaugeCardProps {
  label: string;
  /** Current value; null/NaN renders the "no data" state instead of a false zero */
  value: number | null;
  max: number;
  unit: string;
  color?: string;
  icon?: React.ReactNode;
  /** Optional minimum value (for bipolar gauges like tilt -60..60) */
  min?: number;
}

const GAUGE_RADIUS = 36;
const GAUGE_STROKE = 6;
const GAUGE_CX = 44;
const GAUGE_CY = 44;
const ARC_START_ANGLE = Math.PI;
const ARC_END_ANGLE = 0;

function polarToCartesian(cx: number, cy: number, r: number, angle: number) {
  return {
    x: cx + r * Math.cos(angle),
    y: cy - r * Math.sin(angle),
  };
}

function describeArc(cx: number, cy: number, r: number, startAngle: number, endAngle: number) {
  const start = polarToCartesian(cx, cy, r, startAngle);
  const end = polarToCartesian(cx, cy, r, endAngle);
  const largeArc = startAngle - endAngle > Math.PI ? 1 : 0;
  // sweep=1: clockwise on screen. polarToCartesian uses the math convention
  // (y up), so sweep=0 would draw the arc through the BOTTOM of the circle and
  // off the viewBox; sweep=1 draws the intended top semicircle.
  return `M ${start.x.toFixed(3)} ${start.y.toFixed(3)} A ${r} ${r} 0 ${largeArc} 1 ${end.x.toFixed(3)} ${end.y.toFixed(3)}`;
}

export const GaugeCard: React.FC<GaugeCardProps> = ({
  label,
  value,
  max,
  unit,
  color = '#10b981',
  icon,
  min = 0,
}) => {
  const hasValue = value != null && Number.isFinite(value);
  const range = max - min;
  const clampedValue = hasValue ? Math.max(min, Math.min(max, value)) : min;
  const fraction = hasValue && range > 0 ? (clampedValue - min) / range : 0;

  // Arc goes from PI (left) to 0 (right) — semicircle
  const fillAngle = ARC_START_ANGLE - fraction * (ARC_START_ANGLE - ARC_END_ANGLE);

  const bgPath = describeArc(GAUGE_CX, GAUGE_CY, GAUGE_RADIUS, ARC_START_ANGLE, ARC_END_ANGLE);
  // Skip the fill arc when there is no value or the fraction is degenerate
  // (a zero-length arc renders erratically).
  const showFill = hasValue && fraction > 0;
  const fillPath = showFill
    ? describeArc(GAUGE_CX, GAUGE_CY, GAUGE_RADIUS, ARC_START_ANGLE, fillAngle)
    : null;

  const displayValue = hasValue ? (value as number) : null;
  const formattedValue =
    displayValue == null
      ? '\u2014'
      : Math.abs(displayValue) >= 100
        ? displayValue.toFixed(0)
        : displayValue.toFixed(1);

  return (
    <div className="flex flex-col items-center p-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 min-w-0">
      <svg width="88" height="52" viewBox="0 0 88 52" className="overflow-visible">
        {/* Background arc */}
        <path
          d={bgPath}
          fill="none"
          stroke="#e5e7eb"
          strokeWidth={GAUGE_STROKE}
          strokeLinecap="round"
          className="dark:stroke-gray-600"
        />
        {/* Filled arc up to the current value */}
        {fillPath && (
          <path
            d={fillPath}
            fill="none"
            stroke={color}
            strokeWidth={GAUGE_STROKE}
            strokeLinecap="round"
          />
        )}
      </svg>
      <div className="flex items-center gap-1 -mt-1">
        {icon && <span className="text-gray-500 dark:text-gray-400">{icon}</span>}
        <span className="font-mono text-sm font-bold text-gray-900 dark:text-gray-100">
          {formattedValue}
        </span>
        <span className="text-[10px] text-gray-500 dark:text-gray-400">{unit}</span>
      </div>
      <span className="text-[10px] text-gray-500 dark:text-gray-400 mt-0.5 text-center leading-tight truncate max-w-full">
        {label}
      </span>
    </div>
  );
};
