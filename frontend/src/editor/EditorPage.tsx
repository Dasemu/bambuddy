import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  Box,
  Cog,
  Copy,
  Eraser,
  Grid3x3,
  Home,
  Layers2,
  Loader2,
  MousePointer2,
  Move,
  Plus,
  Redo2,
  RotateCw,
  Save,
  Scaling,
  Scissors,
  Trash2,
  Undo2,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useNavigate, useParams } from 'react-router-dom';
import type { Box3, Matrix4, Plane, Vector3 } from 'three';
import { api, getAuthToken, type LibraryFileListItem } from '../api/client';
import { Button } from '../components/Button';
import { ConfirmModal } from '../components/ConfirmModal';
import { SliceModal } from '../components/SliceModal';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { useUiSettings } from '../hooks/useUiSettings';
import { CutPanel } from './components/CutPanel';
import { ModelPicker } from './components/ModelPicker';
import { ObjectPanel } from './components/ObjectPanel';
import { EDITOR_NS } from './i18n/register';
import { cutObject, type CutOptions } from './model/cut';
import { arrange, dropToBed, isOffBed, layOnFace, objectBox, translated } from './model/geometry';
import { loadModel } from './model/load';
import { isPurgeObject } from './model/purge';
import { DEFAULT_BED, newId, type EditorObject } from './model/types';
import { Viewport, type Tool } from './model/viewport';
import { write3mf } from './model/write3mf';
import { isDirty, reducer, type EditorState } from './state';

const TOOLS: { id: Tool; icon: typeof Move; key: string }[] = [
  { id: 'select', icon: MousePointer2, key: 'v' },
  { id: 'move', icon: Move, key: 'g' },
  { id: 'rotate', icon: RotateCw, key: 'r' },
  { id: 'scale', icon: Scaling, key: 's' },
  { id: 'face', icon: Layers2, key: 'f' },
  { id: 'cut', icon: Scissors, key: 'c' },
];

const stem = (filename: string) => filename.replace(/\.[^.]+$/, '');

function blank(name: string): EditorState {
  return {
    fileId: null,
    source: null,
    folderId: null,
    name,
    plates: [],
    plate: null,
    projectSettings: null,
    colors: [],
    bed: DEFAULT_BED,
    scene: { objects: [], selected: null },
    past: [],
    future: [],
    saved: null,
  };
}

/** The plate being edited, kept while the user looks at another page. */
let draft: EditorState | null = null;

async function download(id: number): Promise<ArrayBuffer> {
  const token = getAuthToken();
  const response = await fetch(api.getLibraryFileDownloadUrl(id), {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.arrayBuffer();
}

/** Edit models on a plate in the browser: move, rotate, scale, cut, combine,
 *  then save as a 3MF in the library and slice it. */
export function EditorPage() {
  const { t } = useTranslation(EDITOR_NS);
  const params = useParams();
  const fileId = params.fileId ? Number(params.fileId) : null;
  const { hasPermission } = useAuth();
  const { showToast } = useToast();
  const { data: settings } = useUiSettings();
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  const [state, dispatch] = useReducer(reducer, null, () =>
    // Asked for a file: only unsaved work is worth more than reading it again.
    draft && (fileId === null || isDirty(draft)) ? draft : blank(t('newName')),
  );
  const [tool, setTool] = useState<Tool>('select');
  const [busy, setBusy] = useState(false);
  const [picking, setPicking] = useState(false);
  const [sliceFile, setSliceFile] = useState<{ id: number; filename: string } | null>(null);
  const [confirm, setConfirm] = useState<{ message: string; run: () => void; cancel?: () => void } | null>(null);
  const [noWebgl, setNoWebgl] = useState(false);
  const holder = useRef<HTMLDivElement>(null);
  const viewport = useRef<Viewport | null>(null);
  const latest = useRef(state);
  latest.current = state;

  /** "Cat (edited)", also for a file that is one already. */
  const edited = useCallback(
    (filename: string) => {
      const name = stem(filename);
      const again = name.endsWith(t('editedName', { name: '' }));
      return again ? name : t('editedName', { name });
    },
    [t],
  );

  const { objects, selected } = state.scene;
  const current = objects.find((o) => o.id === selected);
  const dirty = isDirty(state);
  const canSave = hasPermission('library:upload') && objects.length > 0 && !busy;
  const canSlice = !!settings?.use_slicer_api;

  useEffect(() => {
    draft = state;
  }, [state]);

  const replace = useCallback((object: EditorObject) => {
    const { scene } = latest.current;
    dispatch({ type: 'edit', objects: scene.objects.map((o) => (o.id === object.id ? object : o)) });
  }, []);

  // --- 3D view ---------------------------------------------------------------

  useEffect(() => {
    if (!holder.current) return;
    let view: Viewport;
    try {
      view = new Viewport(holder.current, {
        onSelect: (id) => dispatch({ type: 'select', id }),
        onTransform: (id: number, matrix: Matrix4) => {
          const object = latest.current.scene.objects.find((o) => o.id === id);
          if (!object) return;
          // Dragged down to nothing: put it back.
          if (Math.abs(matrix.determinant()) < 1e-9) dispatch({ type: 'select', id });
          else replace(dropToBed({ ...object, matrix }));
        },
        onFace: (id: number, normal: Vector3) => {
          const object = latest.current.scene.objects.find((o) => o.id === id);
          if (!object) return;
          replace(layOnFace(object, normal));
          dispatch({ type: 'select', id });
          setTool('select');
        },
      });
    } catch {
      setNoWebgl(true);
      return;
    }
    viewport.current = view;
    return () => {
      viewport.current = null;
      view.dispose();
    };
  }, [replace]);

  useEffect(() => {
    viewport.current?.setBed(state.bed);
    viewport.current?.home();
  }, [state.bed]);

  useEffect(() => {
    viewport.current?.show(objects, state.colors, selected, tool);
  }, [objects, state.colors, state.bed, selected, tool]);

  const previewCut = useCallback((plane: Plane | null, around?: Box3) => viewport.current?.showCut(plane, around), []);

  // --- Opening ---------------------------------------------------------------

  const fail = useCallback(
    (error: unknown, name: string) => {
      const empty = error instanceof Error && error.message === 'empty';
      showToast(t(empty ? 'errors.empty' : 'errors.open', { name }), 'error');
    },
    [showToast, t],
  );

  const openPlate = useCallback(
    async (source: { name: string; data: ArrayBuffer }, base: EditorState, plate?: number) => {
      // The STEP reader takes the buffer for itself, so it gets a copy.
      const read = await loadModel(source.name, source.data.slice(0), DEFAULT_BED, plate);
      dispatch({
        type: 'load',
        state: {
          ...base,
          source: read.plates.length ? source : null,
          plates: read.plates,
          plate: read.plate,
          projectSettings: read.projectSettings,
          colors: read.colors,
          bed: read.bed ?? DEFAULT_BED,
          scene: { objects: read.objects, selected: null },
        },
      });
    },
    [],
  );

  useEffect(() => {
    if (fileId === null || latest.current.fileId === fileId) return;
    let cancelled = false;
    let name = `#${fileId}`;
    const open = async () => {
      setBusy(true);
      try {
        const file = await api.getLibraryFile(fileId);
        name = file.filename;
        const data = await download(fileId);
        if (cancelled) return;
        await openPlate(
          { name, data },
          { ...blank(edited(name)), fileId, folderId: file.folder_id },
        );
      } catch (error) {
        if (!cancelled) fail(error, name);
      } finally {
        if (!cancelled) setBusy(false);
      }
    };
    if (isDirty(latest.current)) {
      setConfirm({
        message: t('confirmOpen', { name: latest.current.name }),
        run: () => void open(),
        cancel: () => navigate('/editor', { replace: true }),
      });
    } else void open();
    return () => {
      cancelled = true;
      setBusy(false);
      setConfirm(null);
    };
  }, [edited, fileId, fail, navigate, openPlate, t]);

  const switchPlate = (plate: number) => {
    const run = async () => {
      if (!state.source) return;
      setBusy(true);
      try {
        await openPlate(
          state.source,
          { ...blank(state.name), fileId: state.fileId, folderId: state.folderId },
          plate,
        );
      } catch (error) {
        fail(error, state.source.name);
      } finally {
        setBusy(false);
      }
    };
    if (dirty) setConfirm({ message: t('switchPlate'), run });
    else void run();
  };

  const add = async (name: string, read: () => Promise<ArrayBuffer>) => {
    setPicking(false);
    setBusy(true);
    try {
      const { bed, scene } = latest.current;
      const model = await loadModel(name, await read(), bed);
      let added = model.objects;
      if (scene.objects.length) {
        // Beside what is already there, so nothing starts inside something else.
        const right = Math.max(...scene.objects.map((o) => objectBox(o).max.x));
        const left = Math.min(...added.map((o) => objectBox(o).min.x));
        added = added.map((o) => translated(o, right + 5 - left, 0, 0));
      }
      dispatch({
        type: 'add',
        objects: added,
        projectSettings: model.projectSettings,
        colors: model.colors,
        bed: model.bed,
        name: edited(name),
      });
    } catch (error) {
      fail(error, name);
    } finally {
      setBusy(false);
    }
  };

  // --- Editing ---------------------------------------------------------------

  const duplicate = () => {
    if (!current) return;
    const box = objectBox(current);
    const copy = { ...translated(current, box.max.x - box.min.x + 5, 0, 0), id: newId() };
    dispatch({ type: 'edit', objects: [...objects, copy], selected: copy.id });
  };

  const remove = () => {
    if (current) dispatch({ type: 'edit', objects: objects.filter((o) => o.id !== current.id), selected: null });
  };

  const cut = (plane: Plane, options: CutOptions) => {
    if (!current) return;
    try {
      const halves = cutObject(current, plane, options);
      if (halves.length === 1 && halves[0] === current) {
        showToast(t('cut.missed'), 'error');
        return;
      }
      dispatch({
        type: 'edit',
        objects: objects.flatMap((o) => (o.id === current.id ? halves : [o])),
        selected: halves[0]?.id ?? null,
      });
      setTool('select');
    } catch {
      showToast(t('errors.cut'), 'error');
    }
  };

  const clear = () => {
    const run = () => {
      dispatch({ type: 'load', state: blank(t('newName')) });
      navigate('/editor', { replace: true });
    };
    if (dirty) setConfirm({ message: t('confirmNew'), run });
    else run();
  };

  const save = async (): Promise<{ id: number; filename: string } | null> => {
    if (state.saved && !dirty) return state.saved;
    setBusy(true);
    try {
      const thumbnail = (await viewport.current?.snapshot()) ?? null;
      const data = await write3mf(objects, state, thumbnail);
      // Not valid in a file name on Windows, where Bambuddy may be running.
      const name = state.name.replace(/[<>:"/\\|?*]/g, ' ').trim() || t('newName');
      const file = new File([data], `${name.replace(/\.3mf$/i, '')}.3mf`, { type: 'model/3mf' });
      const result = await api.uploadLibraryFile(file, state.folderId);
      dispatch({ type: 'saved', saved: { objects, name: state.name, id: result.id, filename: result.filename } });
      queryClient.invalidateQueries({ queryKey: ['library-files'] });
      queryClient.invalidateQueries({ queryKey: ['library-stats'] });
      showToast(t('saved', { name: result.filename }), 'success');
      return { id: result.id, filename: result.filename };
    } catch (error) {
      showToast(t('errors.save', { message: error instanceof Error ? error.message : String(error) }), 'error');
      return null;
    } finally {
      setBusy(false);
    }
  };

  // --- Keys and leaving --------------------------------------------------------

  const actions = useRef({ duplicate, remove });
  actions.current = { duplicate, remove };
  const modalOpen = picking || !!sliceFile || !!confirm;
  useEffect(() => {
    if (modalOpen) return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (/^(INPUT|SELECT|TEXTAREA)$/.test(target.tagName) || target.isContentEditable) return;
      const key = e.key.toLowerCase();
      if (e.ctrlKey || e.metaKey) {
        if (key === 'z') dispatch({ type: e.shiftKey ? 'redo' : 'undo' });
        else if (key === 'y') dispatch({ type: 'redo' });
        else if (key === 'd') actions.current.duplicate();
        else return;
        e.preventDefault();
        return;
      }
      if (e.altKey) return;
      if (key === 'delete' || key === 'backspace') actions.current.remove();
      else if (key === 'escape') setTool('select');
      else {
        const found = TOOLS.find((tl) => tl.key === key);
        if (!found) return;
        setTool(found.id);
      }
      // Upstream's own one-key shortcuts must not fire as well.
      e.stopImmediatePropagation();
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [modalOpen]);

  useEffect(() => {
    if (!dirty) return;
    const onLeave = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', onLeave);
    return () => window.removeEventListener('beforeunload', onLeave);
  }, [dirty]);

  const offBed = objects.some((o) => isOffBed(objectBox(o), state.bed));
  const iconButton = 'p-2 rounded-lg text-bambu-gray hover:text-white hover:bg-bambu-dark-tertiary disabled:opacity-40';

  return (
    <div className="flex flex-col h-[calc(100dvh-3.5rem)] lg:h-dvh min-h-[480px]">
      <header className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-bambu-dark-tertiary bg-bambu-dark-secondary">
        <input
          value={state.name}
          onChange={(e) => dispatch({ type: 'rename', name: e.target.value })}
          aria-label={t('name')}
          className="flex-1 min-w-40 px-3 py-1.5 bg-bambu-dark border border-bambu-dark-tertiary rounded-lg text-white text-sm focus:border-bambu-green focus:outline-none"
        />
        {state.plates.length > 1 && (
          <select
            aria-label={t('plate')}
            value={state.plate ?? ''}
            disabled={busy}
            onChange={(e) => switchPlate(Number(e.target.value))}
            className="px-2 py-1.5 bg-bambu-dark border border-bambu-dark-tertiary rounded-lg text-white text-sm"
          >
            {state.plates.map((p) => (
              <option key={p.id} value={p.id}>
                {t('plateOption', { number: p.id })}
                {p.name ? ` · ${p.name}` : ''}
              </option>
            ))}
          </select>
        )}
        <button type="button" className={iconButton} disabled={!state.past.length} onClick={() => dispatch({ type: 'undo' })} aria-label={t('undo')} title={`${t('undo')} (Ctrl+Z)`}>
          <Undo2 className="w-5 h-5" />
        </button>
        <button type="button" className={iconButton} disabled={!state.future.length} onClick={() => dispatch({ type: 'redo' })} aria-label={t('redo')} title={`${t('redo')} (Ctrl+Y)`}>
          <Redo2 className="w-5 h-5" />
        </button>
        <button type="button" className={iconButton} onClick={() => viewport.current?.home()} aria-label={t('home')} title={t('home')}>
          <Home className="w-5 h-5" />
        </button>
        <button type="button" className={iconButton} disabled={!objects.length || busy} onClick={clear} aria-label={t('newPlate')} title={t('newPlate')}>
          <Eraser className="w-5 h-5" />
        </button>
        <Button variant="secondary" size="sm" disabled={!canSave} title={hasPermission('library:upload') ? undefined : t('noUpload')} onClick={() => void save()}>
          <Save className="w-4 h-4" />
          {t('save')}
        </Button>
        <Button
          size="sm"
          disabled={!canSave || !canSlice}
          title={canSlice ? undefined : t('sliceOff')}
          onClick={async () => {
            const file = await save();
            if (file) setSliceFile(file);
          }}
        >
          <Cog className="w-4 h-4" />
          {t('saveSlice')}
        </Button>
      </header>

      <div className="flex flex-1 min-h-0 flex-col md:flex-row">
        <nav aria-label={t('title')} className="flex md:flex-col gap-1 p-2 bg-bambu-dark-secondary border-b md:border-b-0 md:border-r border-bambu-dark-tertiary">
          {TOOLS.map(({ id, icon: Icon, key }) => (
            <button
              key={id}
              type="button"
              aria-label={t(`tools.${id}`)}
              aria-pressed={tool === id}
              title={`${t(`tools.${id}`)} (${key.toUpperCase()})`}
              onClick={() => setTool(id)}
              className={`p-2.5 rounded-lg ${tool === id ? 'bg-bambu-green text-white' : 'text-bambu-gray hover:text-white hover:bg-bambu-dark-tertiary'}`}
            >
              <Icon className="w-5 h-5" />
            </button>
          ))}
        </nav>

        <div className="relative flex-1 min-h-0 min-w-0">
          <div ref={holder} className="absolute inset-0 overflow-hidden" data-testid="editor-view" />
          {busy && (
            <div className="absolute inset-0 flex items-center justify-center gap-3 bg-black/40 text-white">
              <Loader2 className="w-6 h-6 animate-spin" />
              {objects.length === 0 && t('loading')}
            </div>
          )}
          {!busy && !objects.length && !noWebgl && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 p-6 text-center pointer-events-none">
              <Box className="w-10 h-10 text-bambu-gray" />
              <p className="text-white font-medium">{t('empty')}</p>
              <p className="text-sm text-bambu-gray">{t('emptyHint')}</p>
              <Button className="pointer-events-auto" onClick={() => setPicking(true)}>
                <Plus className="w-4 h-4" />
                {t('add')}
              </Button>
            </div>
          )}
          {noWebgl && <p className="absolute inset-0 flex items-center justify-center p-6 text-center text-red-400">{t('errors.webgl')}</p>}
          {offBed && (
            <p role="status" className="absolute bottom-3 left-3 px-3 py-1.5 rounded-lg bg-red-600/90 text-white text-sm">
              {t('offBed')}
            </p>
          )}
          {tool === 'face' && objects.length > 0 && (
            <p className="absolute top-3 left-1/2 -translate-x-1/2 px-3 py-1.5 rounded-lg bg-bambu-dark-secondary/90 text-white text-sm">{t('faceHint')}</p>
          )}
        </div>

        <aside className="md:w-72 max-h-[45%] md:max-h-none overflow-y-auto p-3 pb-20 space-y-4 bg-bambu-dark-secondary border-t md:border-t-0 md:border-l border-bambu-dark-tertiary">
          <section className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-white">{t('objects')}</h2>
              <Button variant="secondary" size="sm" disabled={busy} onClick={() => setPicking(true)}>
                <Plus className="w-4 h-4" />
                {t('add')}
              </Button>
            </div>
            <ul className="space-y-1 max-h-48 overflow-y-auto">
              {objects.map((o) => (
                <li key={o.id}>
                  <button
                    type="button"
                    aria-pressed={o.id === selected}
                    onClick={() => dispatch({ type: 'select', id: o.id })}
                    onDoubleClick={() => viewport.current?.focus(o)}
                    className={`w-full truncate px-2 py-1.5 rounded text-left text-sm ${
                      o.id === selected ? 'bg-bambu-green/20 text-white' : 'text-bambu-gray-light hover:bg-bambu-dark-tertiary'
                    }`}
                  >
                    {o.name}
                    {state.colors.length > 1 && isPurgeObject(o) && ` (${t('purge.mark')})`}
                  </button>
                </li>
              ))}
            </ul>
            <div className="flex gap-2">
              <Button variant="secondary" size="sm" className="flex-1" disabled={!objects.length} onClick={() => dispatch({ type: 'edit', objects: arrange(objects, state.bed) })}>
                <Grid3x3 className="w-4 h-4" />
                {t('arrange')}
              </Button>
              <Button variant="secondary" size="sm" disabled={!current} onClick={duplicate} aria-label={t('duplicate')} title={`${t('duplicate')} (Ctrl+D)`}>
                <Copy className="w-4 h-4" />
              </Button>
              <Button variant="secondary" size="sm" disabled={!current} onClick={remove} aria-label={t('remove')} title={t('remove')}>
                <Trash2 className="w-4 h-4" />
              </Button>
            </div>
          </section>
          {!current && objects.length > 0 && <p className="text-sm text-bambu-gray">{t('pick')}</p>}
          {current && tool === 'cut' && <CutPanel object={current} onPreview={previewCut} onCut={cut} />}
          {current && tool !== 'cut' && (
            <ObjectPanel key={current.id} object={current} colors={state.colors} bed={state.bed} onChange={replace} />
          )}
        </aside>
      </div>

      {picking && (
        <ModelPicker
          onClose={() => setPicking(false)}
          onLibraryFile={(file: LibraryFileListItem) => void add(file.filename, () => download(file.id))}
          onLocalFile={(file) => void add(file.name, () => file.arrayBuffer())}
        />
      )}
      {sliceFile && (
        <SliceModal source={{ kind: 'libraryFile', id: sliceFile.id, filename: sliceFile.filename }} onClose={() => setSliceFile(null)} />
      )}
      {confirm && (
        <ConfirmModal
          title={t('title')}
          message={confirm.message}
          onConfirm={() => {
            confirm.run();
            setConfirm(null);
          }}
          onCancel={() => {
            confirm.cancel?.();
            setConfirm(null);
          }}
        />
      )}
    </div>
  );
}
