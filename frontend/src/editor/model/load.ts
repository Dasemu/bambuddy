import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import type { StepWorkerResponse } from '../../workers/stepPreview.worker';
import { dropToBed, makePart, objectBox, objectFromParts, translated, weld } from './geometry';
import { read3mf, type Read3mf } from './read3mf';
import type { Bed } from './types';

const stem = (filename: string) => filename.replace(/\.[^.]+$/, '');

/** STEP is turned into triangles by the worker the 3D preview uses. */
function readStep(buffer: ArrayBuffer): Promise<{ positions: Float32Array; indices: Uint32Array | null }[]> {
  return new Promise((resolve, reject) => {
    const worker = new Worker(new URL('../../workers/stepPreview.worker.ts', import.meta.url), { type: 'module' });
    worker.onmessage = (event: MessageEvent<StepWorkerResponse>) => {
      worker.terminate();
      if (event.data.ok) resolve(event.data.meshes);
      else reject(new Error(event.data.reason));
    };
    worker.onerror = () => {
      worker.terminate();
      reject(new Error('error'));
    };
    worker.postMessage({ id: 1, buffer }, [buffer]);
  });
}

/** Read a model file into objects standing on the plate. */
export async function loadModel(filename: string, data: ArrayBuffer, bed: Bed, plate?: number): Promise<Read3mf> {
  if (/\.3mf$/i.test(filename)) {
    const read = await read3mf(data, plate);
    if (!read.objects.length) throw new Error('empty');
    return read;
  }
  const meshes = /\.(step|stp)$/i.test(filename)
    ? await readStep(data)
    : [{ positions: new STLLoader().parse(data).getAttribute('position').array as Float32Array, indices: null }];
  const parts = meshes
    .filter((mesh) => mesh.positions.length)
    .map((mesh) => {
      const welded = weld(mesh.positions, mesh.indices ?? undefined);
      return makePart(stem(filename), welded.positions, welded.indices);
    });
  if (!parts.length) throw new Error('empty');
  let object = dropToBed(objectFromParts(stem(filename), parts));
  const box = objectBox(object);
  object = translated(object, bed.x / 2 - (box.min.x + box.max.x) / 2, bed.y / 2 - (box.min.y + box.max.y) / 2, 0);
  return { projectSettings: null, colors: [], bed: null, plates: [], plate: null, objects: [object] };
}

