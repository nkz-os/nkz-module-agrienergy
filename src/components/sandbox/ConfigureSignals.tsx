/**
 * ConfigureSignals — Map algorithm context keys to platform entities/attributes.
 * Polished version with better grid layout, entity type icons, colored last values, clear buttons.
 */
import { fetchWithAuth } from '../../services/fetchWithAuth';
import React, { useState, useEffect, useCallback } from 'react';
import { Button } from '@nekazari/ui-kit';
import { useTranslation } from '@nekazari/sdk';
import {
  Sun,
  ThermometerSun,
  Wind,
  Droplets,
  Activity,
  Compass,
  Gauge,
  Zap,
  X,
} from 'lucide-react';

import {
  DEFAULT_SIGNAL_CONTEXT_KEYS,
  displayUnit,
  normalizeSignalContextKey,
} from '../../constants/signals';

const DEFAULT_CONTEXT_KEYS: string[] = [...DEFAULT_SIGNAL_CONTEXT_KEYS];

interface SignalSourceAttribute {
  name: string;
  last_value?: number | null;
  unit_code?: string | null;
  observed_at?: string | null;
}

interface SignalSource {
  entity_id: string;
  entity_name: string;
  type: string;
  device_id?: string | null;
  channel?: string | null;
  attributes: SignalSourceAttribute[];
}

interface MappingRow {
  contextKey: string;
  entityId: string;
  attribute: string;
  required?: boolean;
}

interface ConfigureSignalsProps {
  parkId: string | null;
  currentMapping: MappingRow[] | null | undefined;
  onSaved?: () => void;
}

/** Icon for context keys */
const CONTEXT_KEY_ICONS: Record<string, React.ReactNode> = {
  'weather.ghi': React.createElement(Sun, { size: 12, className: 'text-amber-500' }),
  'weather.dni': React.createElement(Sun, { size: 12, className: 'text-orange-500' }),
  'weather.dhi': React.createElement(Sun, { size: 12, className: 'text-yellow-500' }),
  'weather.temperature': React.createElement(ThermometerSun, { size: 12, className: 'text-red-500' }),
  'weather.wind_speed': React.createElement(Wind, { size: 12, className: 'text-blue-500' }),
  'weather.wind_direction': React.createElement(Compass, { size: 12, className: 'text-indigo-500' }),
  'weather.humidity': React.createElement(Droplets, { size: 12, className: 'text-cyan-500' }),
  'sensors.leaf_temperature': React.createElement(ThermometerSun, { size: 12, className: 'text-lime-500' }),
  'sensors.par_under_panel': React.createElement(Activity, { size: 12, className: 'text-purple-500' }),
  'tracker.angle': React.createElement(Gauge, { size: 12, className: 'text-blue-500' }),
  'power.production': React.createElement(Zap, { size: 12, className: 'text-emerald-500' }),
};

/** Color for last value display */
function getLastValueColor(value: number | undefined): string {
  if (value == null) return 'text-gray-400';
  if (value === 0) return 'text-gray-500 dark:text-gray-400';
  return 'text-emerald-600 dark:text-emerald-400';
}

/** Logger channels are named "Device name \u00B7 channel"; other sources keep their name. */
function sourceGroupLabel(s: SignalSource): string {
  if (s.type === 'DeviceMeasurement') {
    const idx = s.entity_name.indexOf(' \u00B7 ');
    return idx > 0 ? s.entity_name.slice(0, idx) : s.device_id || s.entity_name;
  }
  return s.type;
}

function sourceOptionLabel(s: SignalSource): string {
  if (s.type === 'DeviceMeasurement') {
    return s.channel || (s.entity_name.includes(' \u00B7 ') ? s.entity_name.split(' \u00B7 ').slice(1).join(' \u00B7 ') : s.entity_name);
  }
  return s.entity_name;
}

function formatAttr(a: SignalSourceAttribute): string {
  const parts: string[] = [a.name];
  if (a.last_value != null) {
    parts.push(`${a.last_value}${a.unit_code ? ' ' + displayUnit('', a.unit_code) : ''}`);
  }
  if (a.observed_at) {
    const d = new Date(a.observed_at);
    if (!Number.isNaN(d.getTime())) parts.push(d.toLocaleString());
  }
  return parts.join(' \u00B7 ');
}

export const ConfigureSignals: React.FC<ConfigureSignalsProps> = ({
  parkId,
  currentMapping,
  onSaved,
}) => {
  const { t } = useTranslation();
  const [sources, setSources] = useState<SignalSource[]>([]);
  const [loadingSources, setLoadingSources] = useState(false);
  const [rows, setRows] = useState<MappingRow[]>(() =>
    DEFAULT_CONTEXT_KEYS.map((contextKey) => ({
      contextKey,
      entityId: '',
      attribute: 'value',
      required: contextKey === 'weather.wind_speed',
    }))
  );
  const [saving, setSaving] = useState(false);
  const [saveStatus, setSaveStatus] = useState<'idle' | 'ok' | 'error'>('idle');

  const fetchSources = useCallback(async () => {
    setLoadingSources(true);
    try {
      const res = await fetchWithAuth('/api/agrienergy/signal-sources');
      if (res.ok) {
        const data = await res.json();
        setSources(data.sources || []);
      }
    } catch {
      setSources([]);
    } finally {
      setLoadingSources(false);
    }
  }, []);

  useEffect(() => {
    fetchSources();
  }, [fetchSources]);

  useEffect(() => {
    if (currentMapping && currentMapping.length > 0) {
      const byKey: Record<string, MappingRow> = {};
      currentMapping.forEach((m) => {
        const normalizedKey = normalizeSignalContextKey(m.contextKey);
        if (normalizedKey === 'crop.stress_index') return;
        byKey[normalizedKey] = { ...m, contextKey: normalizedKey };
      });
      setRows((prev) => prev.map((r) => byKey[r.contextKey] || r));
    }
  }, [currentMapping]);

  const setRow = (
    contextKey: string,
    field: 'entityId' | 'attribute' | 'required',
    value: string | boolean
  ) => {
    setRows((prev) =>
      prev.map((r) => (r.contextKey === contextKey ? { ...r, [field]: value } : r))
    );
    setSaveStatus('idle');
  };

  const clearRow = (contextKey: string) => {
    setRows((prev) =>
      prev.map((r) =>
        r.contextKey === contextKey ? { ...r, entityId: '', attribute: 'value' } : r
      )
    );
    setSaveStatus('idle');
  };

  const handleSave = async () => {
    if (!parkId) return;
    const payload = rows
      .filter((r) => r.entityId && r.attribute)
      .map((r) => ({
        contextKey: r.contextKey,
        entityId: r.entityId,
        attribute: r.attribute,
        ...(r.required ? { required: true } : {}),
      }));
    setSaving(true);
    setSaveStatus('idle');
    try {
      const res = await fetchWithAuth(
        `/api/agrienergy/parks/${encodeURIComponent(parkId)}/signal-mapping`,
        {
          method: 'PATCH',
          body: JSON.stringify({ signalMapping: payload }),
        }
      );
      if (res.ok) {
        setSaveStatus('ok');
        onSaved?.();
      } else {
        setSaveStatus('error');
      }
    } catch {
      setSaveStatus('error');
    } finally {
      setSaving(false);
    }
  };

  const groupedSources = React.useMemo(() => {
    const m = new Map<string, SignalSource[]>();
    sources.forEach((src) => {
      const g = sourceGroupLabel(src);
      m.set(g, [...(m.get(g) ?? []), src]);
    });
    return Array.from(m.entries());
  }, [sources]);

  const selectEntity = (contextKey: string, entityId: string) => {
    const src = sources.find((x) => x.entity_id === entityId);
    setRows((prev) =>
      prev.map((r) =>
        r.contextKey === contextKey
          ? { ...r, entityId, attribute: src?.attributes[0]?.name ?? 'value' }
          : r
      )
    );
    setSaveStatus('idle');
  };

  const getLabel = (key: string) =>
    t(`agrienergy.sensorLabels.${key}` as any, { defaultValue: key });

  // Only show rows for keys that are relevant (have at least basic keys)
  const activeRows = rows.filter(
    (r) => DEFAULT_CONTEXT_KEYS.includes(r.contextKey)
  );
  const mappedCount = activeRows.filter((r) => r.entityId).length;

  if (!parkId) return null;

  return (
    <div className="space-y-3">
      <p className="text-[10px] text-gray-500 dark:text-gray-400 rounded border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-900/40 px-2 py-1.5">
        {t('agrienergy.signals.biologyNote')}
      </p>

      <div className="flex items-center justify-between">
        <p className="text-xs text-gray-500 dark:text-gray-400">
          {t('agrienergy.signals.description')}
        </p>
        <span className="text-[10px] font-mono text-gray-400">
          {mappedCount}/{activeRows.length}
        </span>
      </div>

      {loadingSources && (
        <p className="text-xs text-gray-400">{t('common.loading')}</p>
      )}
      {!loadingSources && sources.length === 0 && (
        <p className="text-xs text-amber-600 dark:text-amber-400">{t('agrienergy.signals.noSources')}</p>
      )}

      {sources.length > 0 && (
        <>
          <div className="space-y-2">
            {activeRows.map((row) => {
              const selectedSource = sources.find((s) => s.entity_id === row.entityId);
              const selectedAttr = selectedSource?.attributes.find(
                (a) => a.name === row.attribute
              );
              const icon = CONTEXT_KEY_ICONS[row.contextKey] || React.createElement(Activity, { size: 12, className: 'text-gray-400' });

              return (
                <div
                  key={row.contextKey}
                  className="p-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 space-y-1.5"
                >
                  {/* Row header */}
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-1.5">
                      {icon}
                      <span className="text-xs font-medium text-gray-700 dark:text-gray-300">
                        {getLabel(row.contextKey)}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {row.entityId && (
                        <label className="flex items-center gap-1 text-[10px] text-gray-500 dark:text-gray-400">
                          <input
                            type="checkbox"
                            checked={Boolean(row.required)}
                            onChange={(e) => setRow(row.contextKey, 'required', e.target.checked)}
                            className="rounded border-gray-300"
                          />
                          {t('agrienergy.signals.required')}
                        </label>
                      )}
                      {selectedAttr?.last_value != null && (
                        <span
                          className={
                            'text-[10px] font-mono font-semibold ' +
                            getLastValueColor(selectedAttr.last_value)
                          }
                        >
                          {selectedAttr.last_value}
                          {' '}
                          {displayUnit(row.contextKey, selectedAttr.unit_code)}
                        </span>
                      )}
                      {row.entityId && (
                        <button
                          type="button"
                          onClick={() => clearRow(row.contextKey)}
                          className="p-0.5 rounded hover:bg-gray-100 dark:hover:bg-gray-700 transition-colors"
                          title={t('agrienergy.signals.clear')}
                        >
                          <X size={10} className="text-gray-400 hover:text-red-500" />
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Entity selector */}
                  <select
                    className="w-full rounded border border-gray-200 dark:border-gray-600 bg-gray-50 dark:bg-gray-700 px-2 py-1 text-[11px] text-gray-900 dark:text-gray-100"
                    value={row.entityId}
                    onChange={(e) => selectEntity(row.contextKey, e.target.value)}
                  >
                    <option value="">{t('agrienergy.signals.selectEntity')}</option>
                    {groupedSources.map(([group, items]) => (
                      <optgroup
                        key={group}
                        label={items[0].type === 'DeviceMeasurement' ? `${t('agrienergy.signals.logger')}: ${group}` : group}
                      >
                        {items.map((s) => (
                          <option key={s.entity_id} value={s.entity_id}>
                            {sourceOptionLabel(s)}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>

                  {/* Attribute selector — only show if entity selected */}
                  {row.entityId && (
                    <select
                      className="w-full rounded border border-gray-200 dark:border-gray-600 bg-gray-50 dark:bg-gray-700 px-2 py-1 text-[11px] text-gray-900 dark:text-gray-100"
                      value={row.attribute}
                      onChange={(e) => setRow(row.contextKey, 'attribute', e.target.value)}
                    >
                      <option value="">{t('agrienergy.signals.selectAttribute')}</option>
                      {selectedSource?.attributes.map((a) => (
                        <option key={a.name} value={a.name}>
                          {formatAttr(a)}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              );
            })}
          </div>

          <Button
            onClick={handleSave}
            disabled={saving}
            size="sm"
            className="w-full bg-blue-600 hover:bg-blue-700 text-white text-xs"
          >
            {saving ? t('common.loading') : t('agrienergy.signals.save')}
          </Button>

          {saveStatus === 'ok' && (
            <p className="text-xs text-emerald-600 dark:text-emerald-400">
              {t('agrienergy.signals.saved')}
            </p>
          )}
          {saveStatus === 'error' && (
            <p className="text-xs text-red-600 dark:text-red-400">
              {t('agrienergy.signals.error')}
            </p>
          )}
        </>
      )}
    </div>
  );
};
