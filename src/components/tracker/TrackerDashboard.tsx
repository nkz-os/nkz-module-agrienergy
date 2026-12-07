/**
 * TrackerDashboard — Main dashboard for a selected AgriEnergyTracker entity.
 * Shows gauges, orientation compass, power comparison, and sensor grid.
 */
import React from 'react';
import { Card } from '@nekazari/ui-kit';
import { useTranslation } from '@nekazari/sdk';
import { GaugeCard } from '../ui/GaugeCard';
import { StatusBadge } from '../ui/StatusBadge';
import { displayUnit } from '../../constants/signals';
import {
  Gauge,
  Sun,
  Zap,
  Compass,
  Activity,
  ThermometerSun,
  Wind,
  Droplets,
  Leaf,
  Send,
  AlertTriangle,
} from 'lucide-react';

interface TrackerStatus {
  tracker_id: string;
  orientation: { tilt: number; azimuth: number };
  power: { measured_w?: number; expected_w?: number };
  storage?: { soc?: number };
  sensors: Record<string, number>;
  signal_mapping?: { contextKey: string; entityId: string; attribute: string }[] | null;
  active_algorithm_id?: string | null;
  control_status?: string | null;
  signal_faults?: string[];
  crop_shade?: { fraction: number; observed_at: string } | null;
  timestamp: string;
  sensor_units?: Record<string, string>;
  park_id?: string | null;
  axis_azimuth?: number | null;
  measured_angle?: number | null;
  would_send?: {
    angle: number | null;
    tilt?: number | null;
    azimuth?: number | null;
    control_status?: string | null;
    assumed_inputs?: string[];
    error?: 'tracker_without_location' | 'evaluation_failed' | null;
  } | null;
}

interface TrackerDashboardProps {
  status: TrackerStatus;
}

/** Determine tracker status from control state and timestamp freshness */
function getTrackerHealth(
  timestamp: string,
  controlStatus?: string | null
): 'ok' | 'warning' | 'offline' | 'critical' {
  if (controlStatus === 'degraded') return 'critical';
  const age = Date.now() - new Date(timestamp).getTime();
  if (age < 60_000) return 'ok';
  if (age < 300_000) return 'warning';
  return 'offline';
}

/** Simple SVG compass showing the panel azimuth direction (0=N, clockwise) */
const MiniCompass: React.FC<{ azimuth: number }> = ({ azimuth }) => {
  // The needle points up (North) at rotation 0, so the rotation equals the
  // azimuth. SVG rotate() is clockwise on screen, matching the compass.
  return (
    <svg width="64" height="64" viewBox="0 0 64 64" className="mx-auto">
      {/* Outer ring */}
      <circle cx="32" cy="32" r="28" fill="none" stroke="#d1d5db" strokeWidth="1.5" className="dark:stroke-gray-600" />
      {/* Cardinal marks */}
      <text x="32" y="8" textAnchor="middle" fontSize="7" className="fill-gray-400 dark:fill-gray-500" fontWeight="600">N</text>
      <text x="58" y="35" textAnchor="middle" fontSize="7" className="fill-gray-400 dark:fill-gray-500">E</text>
      <text x="32" y="60" textAnchor="middle" fontSize="7" className="fill-gray-400 dark:fill-gray-500">S</text>
      <text x="6" y="35" textAnchor="middle" fontSize="7" className="fill-gray-400 dark:fill-gray-500">W</text>
      {/* Panel direction needle */}
      <g transform={`rotate(${azimuth}, 32, 32)`}>
        <line x1="32" y1="32" x2="32" y2="14" stroke="#3b82f6" strokeWidth="2.5" strokeLinecap="round" />
        <polygon points="32,8 28,16 36,16" fill="#3b82f6" />
      </g>
      {/* Center dot */}
      <circle cx="32" cy="32" r="2.5" fill="#3b82f6" />
    </svg>
  );
};

/** Units per sensor context key (UN/CEFACT-friendly display units) */
const SENSOR_UNITS: Record<string, string> = {
  'weather.ghi': 'W/m\u00B2',
  'weather.dni': 'W/m\u00B2',
  'weather.dhi': 'W/m\u00B2',
  'weather.temperature': '\u00B0C',
  'weather.wind_speed': 'm/s',
  'weather.humidity': '%',
  'sensors.leaf_temperature': '\u00B0C',
  'sensors.par_under_panel': '\u00B5mol/m\u00B2/s',
  'crop.leaf_temperature': '\u00B0C',
  'crop.par': '\u00B5mol/m\u00B2/s',
};

/** Display precision per sensor context key */
const SENSOR_DECIMALS: Record<string, number> = {
  'weather.ghi': 0,
  'weather.dni': 0,
  'weather.dhi': 0,
  'sensors.par_under_panel': 0,
  'crop.par': 0,
  'crop.stress_index': 2,
};

/** Format a sensor value with its unit; missing values render as an em dash */
function formatSensorValue(key: string, value: number, unitCode?: string): string {
  if (value == null || !Number.isFinite(value)) return '\u2014';
  const decimals = SENSOR_DECIMALS[key] ?? 1;
  const unit = unitCode ? displayUnit(key, unitCode) : (SENSOR_UNITS[key] ?? '');
  const formatted = value.toFixed(decimals);
  return unit ? `${formatted} ${unit}` : formatted;
}

/** Icon mapping for known sensor context keys */
const SENSOR_ICONS: Record<string, React.ReactNode> = {
  'weather.ghi': React.createElement(Sun, { size: 12, className: 'text-amber-500' }),
  'weather.dni': React.createElement(Sun, { size: 12, className: 'text-orange-500' }),
  'weather.dhi': React.createElement(Sun, { size: 12, className: 'text-yellow-500' }),
  'weather.temperature': React.createElement(ThermometerSun, { size: 12, className: 'text-red-500' }),
  'weather.wind_speed': React.createElement(Wind, { size: 12, className: 'text-blue-500' }),
  'weather.humidity': React.createElement(Droplets, { size: 12, className: 'text-cyan-500' }),
  'sensors.leaf_temperature': React.createElement(ThermometerSun, { size: 12, className: 'text-lime-500' }),
  'sensors.par_under_panel': React.createElement(Activity, { size: 12, className: 'text-purple-500' }),
  'crop.stress_index': React.createElement(Leaf, { size: 12, className: 'text-green-500' }),
  'crop.leaf_temperature': React.createElement(ThermometerSun, { size: 12, className: 'text-lime-500' }),
  'crop.par': React.createElement(Activity, { size: 12, className: 'text-purple-500' }),
};

/** Color thresholds for known sensor values */
function getSensorColor(key: string, value: number): string {
  if (key === 'weather.temperature') {
    if (value > 35) return 'text-red-600 dark:text-red-400';
    if (value < 2) return 'text-blue-600 dark:text-blue-400';
    return 'text-gray-900 dark:text-gray-100';
  }
  if (key === 'weather.wind_speed') {
    if (value > 15) return 'text-red-600 dark:text-red-400';
    if (value > 10) return 'text-amber-600 dark:text-amber-400';
    return 'text-gray-900 dark:text-gray-100';
  }
  if (key === 'crop.stress_index') {
    if (value > 0.8) return 'text-red-600 dark:text-red-400';
    if (value > 0.5) return 'text-amber-600 dark:text-amber-400';
    return 'text-gray-900 dark:text-gray-100';
  }
  return 'text-gray-900 dark:text-gray-100';
}

/** Relative age of a shade measurement (minutes under 2 h, otherwise hours) */
function formatShadeAge(observedAt: string, t: (key: string, opts?: any) => string): string {
  const ms = Date.now() - new Date(observedAt).getTime();
  if (!Number.isFinite(ms)) return '';
  const minutes = Math.max(0, Math.round(ms / 60_000));
  if (minutes < 120) return t('agrienergy.dashboard.shadeAgeMinutes', { n: minutes });
  return t('agrienergy.dashboard.shadeAgeHours', { n: Math.round(minutes / 60) });
}

/** Park conditions always shown on the dashboard, in this order. */
const CONDITION_ROWS: { key: string; labelKey: string; decimals: number; icon: React.ReactNode }[] = [
  { key: 'weather.temperature', labelKey: 'agrienergy.sensorLabels.weather.temperature', decimals: 1, icon: React.createElement(ThermometerSun, { size: 12, className: 'text-red-500' }) },
  { key: 'weather.wind_speed', labelKey: 'agrienergy.sensorLabels.weather.wind_speed', decimals: 1, icon: React.createElement(Wind, { size: 12, className: 'text-blue-500' }) },
  { key: 'weather.wind_direction', labelKey: 'agrienergy.sensorLabels.weather.wind_direction', decimals: 0, icon: React.createElement(Compass, { size: 12, className: 'text-indigo-500' }) },
  { key: 'tracker.angle', labelKey: 'agrienergy.sensorLabels.tracker.angle', decimals: 1, icon: React.createElement(Gauge, { size: 12, className: 'text-blue-500' }) },
  { key: 'power.production', labelKey: 'agrienergy.sensorLabels.power.production', decimals: 1, icon: React.createElement(Zap, { size: 12, className: 'text-emerald-500' }) },
];
const CONDITION_KEYS = CONDITION_ROWS.map((r) => r.key);

export const TrackerDashboard: React.FC<TrackerDashboardProps> = ({ status }) => {
  const { t } = useTranslation();
  const health = getTrackerHealth(status.timestamp, status.control_status);

  const healthLabel =
    health === 'critical'
      ? t('agrienergy.dashboard.statusDegraded')
      : health === 'ok'
        ? t('agrienergy.dashboard.statusOk')
        : health === 'warning'
          ? t('agrienergy.dashboard.statusWarning')
          : t('agrienergy.dashboard.statusOffline');

  const efficiency =
    status.power.measured_w != null && status.power.expected_w != null && status.power.expected_w > 0
      ? ((status.power.measured_w / status.power.expected_w) * 100).toFixed(0)
      : null;

  const ghi = status.sensors['weather.ghi'] ?? null;
  const maxPower = Math.max(status.power.expected_w ?? 0, status.power.measured_w ?? 0, 1000);

  const sensorEntries = Object.entries(status.sensors).filter(([k]) => !CONDITION_KEYS.includes(k));
  const ws = status.would_send ?? null;
  const measuredAngle = status.measured_angle ?? status.sensors['tracker.angle'] ?? null;

  return (
    <div className="space-y-3">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 min-w-0">
          <Zap size={16} className="text-emerald-500 flex-shrink-0" />
          <span className="text-sm font-semibold text-gray-900 dark:text-gray-100 truncate">
            {status.tracker_id}
          </span>
        </div>
        <StatusBadge status={health} label={healthLabel} />
      </div>

      {status.control_status === 'degraded' && (status.signal_faults?.length ?? 0) > 0 && (
        <div className="rounded-lg border border-red-200 dark:border-red-800 bg-red-50 dark:bg-red-900/20 px-3 py-2">
          <p className="text-[10px] font-semibold text-red-700 dark:text-red-300">
            {t('agrienergy.dashboard.signalFaults')}
          </p>
          <ul className="mt-1 space-y-0.5">
            {status.signal_faults!.map((key) => (
              <li key={key} className="text-[10px] font-mono text-red-600 dark:text-red-400">
                {t(`agrienergy.sensorLabels.${key}` as any, { defaultValue: key })}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Would-send card */}
      <Card className="bg-white dark:bg-gray-800 border border-blue-200 dark:border-blue-700">
        <div className="p-3">
          <div className="flex items-center gap-1.5 mb-2">
            <Send size={14} className="text-blue-500" />
            <span className="text-xs font-semibold text-gray-700 dark:text-gray-300">
              {t('agrienergy.wouldSend.title')}
            </span>
          </div>
          {ws && ws.angle != null && !ws.error ? (
            <p className="font-mono text-2xl font-bold text-blue-600 dark:text-blue-400">
              {ws.angle.toFixed(1)}{t('agrienergy.panel.deg')}
            </p>
          ) : (
            <p className="text-xs text-gray-500 dark:text-gray-400">{t('agrienergy.wouldSend.noAngle')}</p>
          )}
          {ws?.error && (
            <div className="mt-1.5 flex items-start gap-1.5 text-[10px] text-red-600 dark:text-red-400">
              <AlertTriangle size={12} className="flex-shrink-0 mt-px" />
              <span>{t(`agrienergy.wouldSend.errors.${ws.error}` as any, { defaultValue: ws.error })}</span>
            </div>
          )}
          {ws && (ws.assumed_inputs?.length ?? 0) > 0 && (
            <div className="mt-1.5">
              <p className="text-[10px] font-semibold text-amber-600 dark:text-amber-400">
                {t('agrienergy.wouldSend.assumedInputs')}
              </p>
              <ul className="mt-0.5 space-y-0.5">
                {ws.assumed_inputs!.map((key) => (
                  <li key={key} className="text-[10px] font-mono text-amber-600 dark:text-amber-400">
                    {t(`agrienergy.sensorLabels.${key}` as any, { defaultValue: key })}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="mt-2 text-[10px] text-gray-500 dark:text-gray-400">
            {t('agrienergy.wouldSend.notSent')}
          </p>
        </div>
      </Card>

      {/* Park conditions */}
      <Card className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700">
        <div className="p-3">
          <div className="flex items-center gap-1.5 mb-2">
            <Activity size={14} className="text-purple-500" />
            <span className="text-xs font-semibold text-gray-700 dark:text-gray-300">
              {t('agrienergy.dashboard.parkConditions')}
            </span>
          </div>
          <div className="space-y-1.5">
            {CONDITION_ROWS.map((row) => {
              const raw = row.key === 'tracker.angle' ? measuredAngle : status.sensors[row.key];
              const has = raw != null && Number.isFinite(raw);
              const unit = displayUnit(row.key, status.sensor_units?.[row.key]);
              return (
                <div key={row.key} className="flex items-center gap-1.5 text-xs">
                  {row.icon}
                  <span className="text-gray-500 dark:text-gray-400 flex-1">{t(row.labelKey as any)}</span>
                  <span className={'font-mono font-semibold ' + (has ? 'text-gray-900 dark:text-gray-100' : 'text-gray-400 italic')}>
                    {has ? `${raw!.toFixed(row.decimals)}${unit ? ' ' + unit : ''}` : t('agrienergy.panel.noDataShort')}
                  </span>
                </div>
              );
            })}
            <div className="flex items-center gap-1.5 text-xs">
              <Compass size={12} className="text-gray-400" />
              <span className="text-gray-500 dark:text-gray-400 flex-1">{t('agrienergy.dashboard.axisAzimuth')}</span>
              <span className="font-mono font-semibold text-gray-900 dark:text-gray-100">
                {status.axis_azimuth != null
                  ? `${status.axis_azimuth.toFixed(0)}${t('agrienergy.panel.deg')}`
                  : t('agrienergy.panel.noDataShort')}
              </span>
            </div>
          </div>
        </div>
      </Card>

      {/* Gauge row */}
      <div className="grid grid-cols-3 gap-2">
        <GaugeCard
          label={t('agrienergy.dashboard.tilt')}
          value={status.orientation.tilt}
          min={-60}
          max={60}
          unit={t('agrienergy.panel.deg')}
          color="#3b82f6"
          icon={React.createElement(Gauge, { size: 12 })}
        />
        <GaugeCard
          label={t('agrienergy.dashboard.power')}
          value={status.power.measured_w ?? null}
          max={maxPower}
          unit={t('agrienergy.panel.W')}
          color="#10b981"
          icon={React.createElement(Zap, { size: 12 })}
        />
        <GaugeCard
          label="GHI"
          value={ghi}
          max={1200}
          unit="W/m\u00B2"
          color="#f59e0b"
          icon={React.createElement(Sun, { size: 12 })}
        />
      </div>

      {/* Orientation card */}
      <Card className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700">
        <div className="p-3">
          <div className="flex items-center gap-1.5 mb-2">
            <Compass size={14} className="text-blue-500" />
            <span className="text-xs font-semibold text-gray-700 dark:text-gray-300">
              {t('agrienergy.dashboard.orientation')}
            </span>
          </div>
          <div className="flex items-center gap-3">
            <MiniCompass azimuth={status.orientation.azimuth} />
            <div className="flex-1 space-y-1">
              <div className="flex justify-between text-xs">
                <span className="text-gray-500 dark:text-gray-400">{t('agrienergy.panel.tilt')}</span>
                <span className="font-mono font-semibold text-gray-900 dark:text-gray-100">
                  {status.orientation.tilt.toFixed(1)}{t('agrienergy.panel.deg')}
                </span>
              </div>
              <div className="flex justify-between text-xs">
                <span className="text-gray-500 dark:text-gray-400">{t('agrienergy.panel.azimuth')}</span>
                <span className="font-mono font-semibold text-gray-900 dark:text-gray-100">
                  {status.orientation.azimuth.toFixed(1)}{t('agrienergy.panel.deg')}
                </span>
              </div>
              {status.storage?.soc != null && (
                <div className="flex justify-between text-xs">
                  <span className="text-gray-500 dark:text-gray-400">{t('agrienergy.dashboard.battery')}</span>
                  <span className="font-mono font-semibold text-gray-900 dark:text-gray-100">
                    {status.storage.soc.toFixed(0)}%
                  </span>
                </div>
              )}
            </div>
          </div>
        </div>
      </Card>

      {/* Power card */}
      <Card className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700">
        <div className="p-3">
          <div className="flex items-center gap-1.5 mb-2">
            <Zap size={14} className="text-emerald-500" />
            <span className="text-xs font-semibold text-gray-700 dark:text-gray-300">
              {t('agrienergy.dashboard.powerDetails')}
            </span>
          </div>
          <div className="space-y-1.5">
            <div className="flex justify-between text-xs">
              <span className="text-gray-500 dark:text-gray-400">{t('agrienergy.panel.measuredPower')}</span>
              <span className="font-mono font-semibold text-emerald-600 dark:text-emerald-400">
                {status.power.measured_w != null ? `${status.power.measured_w.toFixed(0)} ${t('agrienergy.panel.W')}` : '\u2014'}
              </span>
            </div>
            <div className="flex justify-between text-xs">
              <span className="text-gray-500 dark:text-gray-400">{t('agrienergy.panel.expectedPower')}</span>
              <span className="font-mono font-semibold text-blue-600 dark:text-blue-400">
                {status.power.expected_w != null ? `${status.power.expected_w.toFixed(0)} ${t('agrienergy.panel.W')}` : '\u2014'}
              </span>
            </div>
            {efficiency != null && (
              <div className="flex justify-between text-xs">
                <span className="text-gray-500 dark:text-gray-400">{t('agrienergy.dashboard.efficiency')}</span>
                <span
                  className={
                    'font-mono font-bold ' +
                    (Number(efficiency) >= 90
                      ? 'text-emerald-600 dark:text-emerald-400'
                      : Number(efficiency) >= 70
                        ? 'text-amber-600 dark:text-amber-400'
                        : 'text-red-600 dark:text-red-400')
                  }
                >
                  {efficiency}%
                </span>
              </div>
            )}
            {/* Power bar */}
            {status.power.measured_w != null && status.power.expected_w != null && (
              <div className="mt-1">
                <div className="h-2 w-full bg-gray-200 dark:bg-gray-700 rounded-full overflow-hidden">
                  <div
                    className="h-full bg-emerald-500 rounded-full transition-all duration-500"
                    style={{
                      width: `${Math.min(100, status.power.expected_w > 0 ? (status.power.measured_w / status.power.expected_w) * 100 : 0)}%`,
                    }}
                  />
                </div>
              </div>
            )}
          </div>
        </div>
      </Card>

      {/* Sensors card */}
      {sensorEntries.length > 0 && (
        <Card className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700">
          <div className="p-3">
            <div className="flex items-center gap-1.5 mb-2">
              <Activity size={14} className="text-purple-500" />
              <span className="text-xs font-semibold text-gray-700 dark:text-gray-300">
                {t('agrienergy.panel.sensors')}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-x-3 gap-y-1.5">
              {sensorEntries.map(([key, value]) => {
                const sensorLabel = t(`agrienergy.sensorLabels.${key}` as any, { defaultValue: key });
                const icon = SENSOR_ICONS[key] || React.createElement(Activity, { size: 12, className: 'text-gray-400' });
                const colorClass = getSensorColor(key, value);
                const displayVal = formatSensorValue(key, value, status.sensor_units?.[key]);

                return (
                  <div key={key} className="flex items-center gap-1.5 text-xs">
                    {icon}
                    <span className="text-gray-500 dark:text-gray-400 truncate flex-1">{sensorLabel}</span>
                    <span className={'font-mono font-semibold ' + colorClass}>{displayVal}</span>
                  </div>
                );
              })}
            </div>
          </div>
        </Card>
      )}

      {sensorEntries.length === 0 && (
        <p className="text-xs text-gray-500 dark:text-gray-400 italic px-1">
          {t('agrienergy.signals.configureHint')}
        </p>
      )}

      {status.crop_shade && (
        <div className="flex items-center justify-between px-1 text-xs">
          <span className="text-gray-500 dark:text-gray-400">{t('agrienergy.dashboard.measuredShade')}</span>
          <span className="font-mono font-semibold text-gray-900 dark:text-gray-100">
            {(status.crop_shade.fraction * 100).toFixed(0)}%
            <span className="ml-1 font-normal text-gray-400 dark:text-gray-500">
              {formatShadeAge(status.crop_shade.observed_at, t)}
            </span>
          </span>
        </div>
      )}

      {/* Last update */}
      <p className="text-[10px] text-gray-400 dark:text-gray-500 text-right px-1">
        {t('agrienergy.panel.lastUpdate')}: {status.timestamp ? new Date(status.timestamp).toLocaleTimeString() : '\u2014'}
      </p>
    </div>
  );
};
