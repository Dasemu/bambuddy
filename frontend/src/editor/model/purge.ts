import type { EditorObject } from './types';

/** Bambu Studio's "Flush into this object": the nozzle is purged into the
 *  object after a colour change, in place of the waste chute. */
const KEY = 'flush_into_objects';

export const isPurgeObject = (object: EditorObject): boolean =>
  object.settings.some(([key, value]) => key === KEY && value === '1');

export function asPurgeObject(object: EditorObject, purge: boolean): EditorObject {
  const settings = object.settings.filter(([key]) => key !== KEY);
  if (purge) settings.push([KEY, '1']);
  return { ...object, settings };
}
