import { useMemo, useState } from 'react';
import { Minus, Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Vector3 } from 'three';
import { Button } from '../../components/Button';
import { EDITOR_NS } from '../i18n/register';
import { mirrored, objectBox, rotated, scaled, translated } from '../model/geometry';
import { asPurgeObject, isPurgeObject } from '../model/purge';
import type { Bed, EditorObject } from '../model/types';
import { NumberField } from './NumberField';

const AXES = ['X', 'Y', 'Z'] as const;

interface ObjectPanelProps {
  object: EditorObject;
  colors: string[];
  bed: Bed;
  onChange: (object: EditorObject) => void;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <h3 className="text-xs font-medium text-bambu-gray-light">{title}</h3>
      {children}
    </div>
  );
}

/** Exact numbers for the selected object. */
export function ObjectPanel({ object, colors, bed, onChange }: ObjectPanelProps) {
  const { t } = useTranslation(EDITOR_NS);
  const [uniform, setUniform] = useState(true);
  const [angle, setAngle] = useState(90);
  const [percent, setPercent] = useState(100);
  const { center, size } = useMemo(() => {
    const box = objectBox(object);
    return { center: box.getCenter(new Vector3()), size: box.getSize(new Vector3()) };
  }, [object]);

  const resize = (axis: number, value: number) => {
    const factor = value / size.getComponent(axis);
    if (!Number.isFinite(factor) || factor <= 0) return;
    const factors: [number, number, number] = uniform ? [factor, factor, factor] : [1, 1, 1];
    factors[axis] = factor;
    onChange(scaled(object, factors));
  };

  return (
    <div className="space-y-4">
      <Section title={t('position')}>
        <div className="grid grid-cols-2 gap-2">
          <NumberField label="X" value={center.x} onCommit={(v) => onChange(translated(object, v - center.x, 0, 0))} />
          <NumberField label="Y" value={center.y} onCommit={(v) => onChange(translated(object, 0, v - center.y, 0))} />
        </div>
        <Button
          variant="secondary"
          size="sm"
          className="w-full"
          onClick={() => onChange(translated(object, bed.x / 2 - center.x, bed.y / 2 - center.y, 0))}
        >
          {t('center')}
        </Button>
      </Section>

      <Section title={t('size')}>
        <div className="grid grid-cols-3 gap-2">
          {AXES.map((axis, i) => (
            <NumberField key={axis} label={axis} value={size.getComponent(i)} min={0.01} onCommit={(v) => resize(i, v)} />
          ))}
        </div>
        <label className="flex items-center gap-2 text-sm text-bambu-gray">
          <input type="checkbox" checked={uniform} onChange={(e) => setUniform(e.target.checked)} />
          {t('uniform')}
        </label>
        <div className="flex items-center gap-2">
          <NumberField label={t('percent')} value={percent} min={0.1} max={100000} onCommit={setPercent} className="flex-1" />
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              const f = percent / 100;
              onChange(scaled(object, [f, f, f]));
              setPercent(100);
            }}
          >
            {t('apply')}
          </Button>
        </div>
      </Section>

      <Section title={t('tools.rotate')}>
        <NumberField label={t('angle')} value={angle} min={0.1} max={360} onCommit={setAngle} />
        <div className="grid grid-cols-3 gap-2">
          {AXES.map((axis, i) => (
            <div key={axis} className="flex items-center justify-between rounded bg-bambu-dark text-sm text-white">
              {[-angle, angle].map((degrees, side) => (
                <button
                  key={side}
                  type="button"
                  onClick={() => onChange(rotated(object, i as 0 | 1 | 2, degrees))}
                  aria-label={t('turn', { degrees, axis })}
                  title={t('turn', { degrees, axis })}
                  className={`p-2 text-bambu-gray hover:text-white ${side === 0 ? 'order-first' : 'order-last'}`}
                >
                  {side === 0 ? <Minus className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
                </button>
              ))}
              <span>{axis}</span>
            </div>
          ))}
        </div>
      </Section>

      <Section title={t('mirror')}>
        <div className="grid grid-cols-3 gap-2">
          {AXES.map((axis, i) => (
            <Button
              key={axis}
              variant="secondary"
              size="sm"
              aria-label={t('mirrorAxis', { axis })}
              onClick={() => onChange(mirrored(object, i as 0 | 1 | 2))}
            >
              {axis}
            </Button>
          ))}
        </div>
      </Section>

      {colors.length > 1 && (
        <Section title={t('filament')}>
          <div className="flex flex-wrap gap-2">
            {colors.map((color, i) => (
              <button
                key={i}
                type="button"
                aria-label={`${t('filament')} ${i + 1}`}
                aria-pressed={object.extruder === i + 1}
                onClick={() =>
                  onChange({
                    ...object,
                    extruder: i + 1,
                    parts: object.parts.map((part) => (part.extruder ? { ...part, extruder: 0 } : part)),
                  })
                }
                style={{ backgroundColor: color.slice(0, 7) }}
                className={`w-8 h-8 rounded-full border-2 text-xs font-semibold text-white [text-shadow:0_0_3px_#000] ${
                  object.extruder === i + 1 ? 'border-white' : 'border-bambu-dark-tertiary'
                }`}
              >
                {i + 1}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-2 pt-1 text-sm text-bambu-gray">
            <input
              type="checkbox"
              checked={isPurgeObject(object)}
              onChange={(e) => onChange(asPurgeObject(object, e.target.checked))}
            />
            {t('purge.use')}
          </label>
          {isPurgeObject(object) && <p className="text-xs text-bambu-gray">{t('purge.hint')}</p>}
        </Section>
      )}
    </div>
  );
}
