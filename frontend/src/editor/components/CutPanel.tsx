import { useEffect, useMemo, useState } from 'react';
import { Scissors } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Vector3, type Box3, type Plane } from 'three';
import { Button } from '../../components/Button';
import { EDITOR_NS } from '../i18n/register';
import { cutPlane, type CutOptions } from '../model/cut';
import { objectBox } from '../model/geometry';
import type { EditorObject } from '../model/types';
import { NumberField } from './NumberField';

const AXES = ['X', 'Y', 'Z'] as const;
type Keep = 'both' | 'below' | 'above';

interface CutPanelProps {
  object: EditorObject;
  onPreview: (plane: Plane | null, around?: Box3) => void;
  onCut: (plane: Plane, options: CutOptions) => void;
}

/** Where to cut the selected object, shown in the 3D view as it changes. */
export function CutPanel({ object, onPreview, onCut }: CutPanelProps) {
  const { t } = useTranslation(EDITOR_NS);
  const [axis, setAxis] = useState<0 | 1 | 2>(2);
  const [share, setShare] = useState(0.5);
  const [tilt, setTilt] = useState<[number, number]>([0, 0]);
  const [keep, setKeep] = useState<Keep>('both');
  const [layFlat, setLayFlat] = useState(true);

  const box = useMemo(() => objectBox(object), [object]);
  const length = box.getSize(new Vector3()).getComponent(axis);
  const plane = useMemo(() => {
    const point = box.getCenter(new Vector3());
    point.setComponent(axis, box.min.getComponent(axis) + length * share);
    return cutPlane(axis, point, [(tilt[0] * Math.PI) / 180, (tilt[1] * Math.PI) / 180]);
  }, [axis, box, length, share, tilt]);

  useEffect(() => {
    onPreview(plane, box);
    return () => onPreview(null);
  }, [plane, box, onPreview]);

  const others = [AXES[(axis + 1) % 3], AXES[(axis + 2) % 3]];
  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <h3 className="text-xs font-medium text-bambu-gray-light">{t('cut.axis')}</h3>
        <div className="grid grid-cols-3 gap-2">
          {AXES.map((name, i) => (
            <Button
              key={name}
              size="sm"
              variant={axis === i ? 'primary' : 'secondary'}
              aria-pressed={axis === i}
              onClick={() => setAxis(i as 0 | 1 | 2)}
            >
              {name}
            </Button>
          ))}
        </div>
      </div>
      <div className="space-y-1.5">
        <input
          type="range"
          min={0.001}
          max={0.999}
          step={0.001}
          value={share}
          onChange={(e) => setShare(Number(e.target.value))}
          aria-label={t('cut.height')}
          className="w-full accent-bambu-green"
        />
        <NumberField
          label={t('cut.height')}
          value={length * share}
          min={0}
          max={length}
          onCommit={(v) => setShare(v / length)}
        />
      </div>
      <div className="space-y-1.5">
        <h3 className="text-xs font-medium text-bambu-gray-light">{t('cut.tilt')}</h3>
        <div className="grid grid-cols-2 gap-2">
          {others.map((name, i) => (
            <NumberField
              key={name}
              label={name}
              value={tilt[i]}
              min={-89}
              max={89}
              onCommit={(v) => setTilt(i === 0 ? [v, tilt[1]] : [tilt[0], v])}
            />
          ))}
        </div>
      </div>
      <label className="block space-y-1.5 text-xs font-medium text-bambu-gray-light">
        <span>{t('cut.keep')}</span>
        <select
          value={keep}
          onChange={(e) => setKeep(e.target.value as Keep)}
          className="w-full px-2 py-1.5 bg-bambu-dark border border-bambu-dark-tertiary rounded text-white text-sm"
        >
          <option value="both">{t('cut.both')}</option>
          <option value="below">{t('cut.below')}</option>
          <option value="above">{t('cut.above')}</option>
        </select>
      </label>
      <label className="flex items-center gap-2 text-sm text-bambu-gray">
        <input type="checkbox" checked={layFlat} onChange={(e) => setLayFlat(e.target.checked)} />
        {t('cut.layFlat')}
      </label>
      <Button
        className="w-full"
        onClick={() => onCut(plane, { keepBelow: keep !== 'above', keepAbove: keep !== 'below', layFlat })}
      >
        <Scissors className="w-4 h-4" />
        {t('cut.run')}
      </Button>
    </div>
  );
}
