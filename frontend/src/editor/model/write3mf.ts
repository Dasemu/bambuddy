import JSZip from 'jszip';
import type { Matrix4 } from 'three';
import { PAINT_KEYS, type EditorObject, type Part, type ProjectInfo } from './types';

const CORE = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02';
const REL = 'http://schemas.openxmlformats.org/package/2006/relationships';

/** The local slicing engine looks for this name (local_slicer/quirks.py) and
 *  then leaves the objects where they are; the slicer would rearrange them. */
export const PLAIN_APPLICATION = 'Bambuddy Editor';

export function escapeXml(text: string): string {
  return (
    text
      // Control characters are not allowed in XML at all.
      // eslint-disable-next-line no-control-regex
      .replace(/[\x00-\x1f]/g, ' ')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
  );
}

// A hundredth of a micron: far below what a printer can do.
const short = (n: number) => String(Math.round(n * 1e5) / 1e5 || 0);

const matrix3mf = ({ elements: e }: Matrix4) =>
  [e[0], e[1], e[2], e[4], e[5], e[6], e[8], e[9], e[10], e[12], e[13], e[14]]
    // More digits than a vertex: these are multiplied by the vertices.
    .map((n) => String(Math.round(n * 1e9) / 1e9 || 0).replace(/^(-?\d+(?:\.\d+)?)e-\d+$/, '0'))
    .join(' ');

/** Text pieces joined into bytes now and then, so a large model never exists
 *  as one string. */
class Writer {
  private parts: Uint8Array<ArrayBuffer>[] = [];
  private text: string[] = [];
  private size = 0;
  private readonly encoder = new TextEncoder();

  write(piece: string): void {
    this.text.push(piece);
    this.size += piece.length;
    if (this.size > 1 << 20) this.flush();
  }

  private flush(): void {
    this.parts.push(this.encoder.encode(this.text.join('')));
    this.text = [];
    this.size = 0;
  }

  bytes(): Uint8Array {
    this.flush();
    const out = new Uint8Array(this.parts.reduce((sum, p) => sum + p.length, 0));
    let at = 0;
    for (const part of this.parts) {
      out.set(part, at);
      at += part.length;
    }
    return out;
  }
}

function writeMesh(out: Writer, part: Part): void {
  out.write('<mesh><vertices>');
  const p = part.positions;
  for (let i = 0; i < p.length; i += 3) {
    out.write(`<vertex x="${short(p[i])}" y="${short(p[i + 1])}" z="${short(p[i + 2])}"/>`);
  }
  out.write('</vertices><triangles>');
  const t = part.indices;
  const paint = PAINT_KEYS.flatMap((key) => (part.paint[key]?.size ? [[key, part.paint[key]!] as const] : []));
  for (let i = 0; i < t.length; i += 3) {
    let extra = '';
    for (const [key, map] of paint) {
      const value = map.get(i / 3);
      if (value) extra += ` ${key}="${escapeXml(value)}"`;
    }
    out.write(`<triangle v1="${t[i]}" v2="${t[i + 1]}" v3="${t[i + 2]}"${extra}/>`);
  }
  out.write('</triangles></mesh>');
}

const meta = (key: string, value: string | number) =>
  `<metadata key="${escapeXml(key)}" value="${escapeXml(String(value))}"/>`;

/**
 * Write the plate as a 3MF.
 *
 * Objects that came from a Bambu Studio project are written the way Bambu
 * Studio does, with the project's settings, so colours, parts and per-object
 * settings survive. Without a project it is a plain 3MF: marked as Bambu
 * Studio's but with no settings inside, the slicer would refuse it.
 */
export async function write3mf(
  objects: EditorObject[],
  project: Pick<ProjectInfo, 'projectSettings'>,
  thumbnail: Uint8Array | null,
): Promise<Uint8Array<ArrayBuffer>> {
  const bambu = project.projectSettings !== null;
  const model = new Writer();
  const config: string[] = ['<?xml version="1.0" encoding="UTF-8"?>\n<config>'];
  const plate: string[] = [`<plate>${meta('plater_id', 1)}${meta('plater_name', '')}${meta('locked', 'false')}`];
  if (thumbnail) plate.push(meta('thumbnail_file', 'Metadata/plate_1.png'));
  const items: string[] = [];

  model.write(
    `<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="${CORE}"` +
      ' xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">' +
      `<metadata name="Application">${bambu ? 'BambuStudio-02.00.00.00' : PLAIN_APPLICATION}</metadata>` +
      (bambu ? '<metadata name="BambuStudio:3mfVersion">1</metadata>' : '') +
      '<resources>',
  );
  let id = 0;
  // Copies share their parts: written once, placed as many times as needed.
  // A copy with settings of its own is an object of its own.
  const written: { like: EditorObject; id: number; copies: number }[] = [];
  objects.forEach((object, index) => {
    let entry = written.find(
      ({ like }) =>
        like.parts === object.parts && like.settings === object.settings && like.extruder === object.extruder,
    );
    if (!entry) {
      const partIds = object.parts.map((part) => {
        id += 1;
        model.write(`<object id="${id}" name="${escapeXml(part.name || object.name)}" type="model">`);
        writeMesh(model, part);
        model.write('</object>');
        return id;
      });
      id += 1;
      entry = { like: object, id, copies: 0 };
      written.push(entry);
      model.write(
        `<object id="${id}" name="${escapeXml(object.name)}" type="model"><components>` +
          partIds.map((partId) => `<component objectid="${partId}"/>`).join('') +
          '</components></object>',
      );
      config.push(
        `<object id="${id}">${meta('name', object.name)}${meta('extruder', object.extruder)}`,
        ...object.settings.map(([key, value]) => meta(key, value)),
        ...object.parts.map(
          (part, i) =>
            `<part id="${partIds[i]}" subtype="${escapeXml(part.subtype)}">${meta('name', part.name || object.name)}` +
            meta('matrix', '1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1') +
            (part.extruder ? meta('extruder', part.extruder) : '') +
            part.settings.map(([key, value]) => meta(key, value)).join('') +
            '</part>',
        ),
        '</object>',
      );
    }
    items.push(`<item objectid="${entry.id}" transform="${matrix3mf(object.matrix)}" printable="1"/>`);
    plate.push(
      `<model_instance>${meta('object_id', entry.id)}${meta('instance_id', entry.copies)}` +
        `${meta('identify_id', index + 1)}</model_instance>`,
    );
    entry.copies += 1;
  });
  model.write(`</resources><build>${items.join('')}</build></model>`);

  const zip = new JSZip();
  zip.file(
    '[Content_Types].xml',
    '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
      '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>' +
      '<Default Extension="png" ContentType="image/png"/></Types>',
  );
  zip.file(
    '_rels/.rels',
    `<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="${REL}">` +
      '<Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>' +
      (thumbnail
        ? `<Relationship Target="/Metadata/plate_1.png" Id="rel-2" Type="${REL}/metadata/thumbnail"/>`
        : '') +
      '</Relationships>',
  );
  zip.file('3D/3dmodel.model', model.bytes());
  if (thumbnail) zip.file('Metadata/plate_1.png', thumbnail);
  if (bambu) {
    zip.file('Metadata/project_settings.config', project.projectSettings!);
    zip.file('Metadata/model_settings.config', `${config.join('')}${plate.join('')}</plate></config>`);
  }
  return zip.generateAsync({ type: 'uint8array', compression: 'DEFLATE', compressionOptions: { level: 3 } }) as Promise<
    Uint8Array<ArrayBuffer>
  >;
}
