import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import en from '../i18n/en';
import es from '../i18n/es';

type Tree = { [key: string]: string | Tree };

function leaves(tree: Tree, prefix = ''): Map<string, string> {
  const out = new Map<string, string>();
  for (const [key, value] of Object.entries(tree)) {
    const full = prefix ? `${prefix}.${key}` : key;
    if (typeof value === 'string') out.set(full, value);
    else for (const [k, v] of leaves(value, full)) out.set(k, v);
  }
  return out;
}

const enKeys = leaves(en as Tree);
const esKeys = leaves(es as Tree);
const placeholders = (s: string) => [...s.matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]).sort();

function sources(dir: string): { file: string; text: string }[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const p = path.join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === '__tests__' || entry.name === 'i18n' ? [] : sources(p);
    return /\.tsx?$/.test(entry.name) ? [{ file: p, text: fs.readFileSync(p, 'utf8') }] : [];
  });
}

describe('editor i18n', () => {
  it('has the same keys in Spanish and English', () => {
    expect([...esKeys.keys()].sort()).toEqual([...enKeys.keys()].sort());
  });

  it('keeps the same placeholders in both languages', () => {
    for (const [key, value] of enKeys) expect(placeholders(esKeys.get(key) ?? ''), key).toEqual(placeholders(value));
  });

  it('defines every literal key the module code uses', () => {
    const dir = path.resolve(__dirname, '..');
    const known = new Set([...enKeys.keys()].map((k) => k.replace(/_(one|other)$/, '')));
    const missing: string[] = [];
    for (const { file, text } of sources(dir)) {
      for (const m of text.matchAll(/\bt\(\s*'([A-Za-z0-9_.]+)'/g)) {
        if (!known.has(m[1])) missing.push(`${path.relative(dir, file)}: ${m[1]}`);
      }
    }
    expect(missing).toEqual([]);
  });

  it('defines a name for every tool', () => {
    for (const tool of ['select', 'move', 'rotate', 'scale', 'face', 'cut']) expect(enKeys.has(`tools.${tool}`)).toBe(true);
  });

  it('uses every key it defines', () => {
    const code = sources(path.resolve(__dirname, '..')).map(({ text }) => text).join('\n');
    const unused = [...enKeys.keys()].filter((k) => !k.startsWith('tools.') && !code.includes(`'${k}'`) && !code.includes(`:${k}'`));
    expect(unused).toEqual([]);
  });
});
