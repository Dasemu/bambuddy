import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Box, Loader2, Upload, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api, type LibraryFileListItem } from '../../api/client';
import { Button } from '../../components/Button';
import { ScrollableModalOverlay } from '../../components/ScrollableModalOverlay';
import { EDITOR_NS } from '../i18n/register';
import { isEditableFile } from '../model/editable';

interface ModelPickerProps {
  onLibraryFile: (file: LibraryFileListItem) => void;
  onLocalFile: (file: File) => void;
  onClose: () => void;
}

const SHOWN = 60;

/** Choose a model to add: from this device or from the library. */
export function ModelPicker({ onLibraryFile, onLocalFile, onClose }: ModelPickerProps) {
  const { t } = useTranslation(EDITOR_NS);
  const [search, setSearch] = useState('');
  const input = useRef<HTMLInputElement>(null);
  const files = useQuery({ queryKey: ['library-files', 'editor-picker'], queryFn: () => api.getLibraryFiles(null, false) });
  const shown = useMemo(() => {
    const wanted = search.trim().toLowerCase();
    return (files.data ?? [])
      .filter((f) => isEditableFile(f) && `${f.filename} ${f.print_name ?? ''}`.toLowerCase().includes(wanted))
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .slice(0, SHOWN);
  }, [files.data, search]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <ScrollableModalOverlay className="bg-black/60" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t('picker.title')}
        className="w-full max-w-xl bg-bambu-dark-secondary rounded-xl border border-bambu-dark-tertiary"
      >
        <div className="flex items-center justify-between px-4 py-3 border-b border-bambu-dark-tertiary">
          <h2 className="text-lg font-semibold text-white">{t('picker.title')}</h2>
          <button type="button" onClick={onClose} className="p-2 text-bambu-gray hover:text-white" aria-label={t('common.close')}>
            <X className="w-5 h-5" />
          </button>
        </div>
        <div className="p-4 space-y-3">
          <input
            ref={input}
            type="file"
            accept=".3mf,.stl,.step,.stp"
            className="hidden"
            data-testid="editor-file-input"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) onLocalFile(file);
            }}
          />
          <Button variant="secondary" className="w-full" onClick={() => input.current?.click()}>
            <Upload className="w-4 h-4" />
            {t('picker.computer')}
          </Button>
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t('picker.search')}
            aria-label={t('picker.search')}
            className="w-full px-3 py-2 bg-bambu-dark border border-bambu-dark-tertiary rounded-lg text-white text-sm focus:border-bambu-green focus:outline-none"
          />
          <div className="max-h-80 overflow-y-auto divide-y divide-bambu-dark-tertiary">
            {files.isLoading && <Loader2 className="w-5 h-5 mx-auto my-6 animate-spin text-bambu-gray" />}
            {files.isError && <p className="py-4 text-sm text-red-400">{t('picker.failed')}</p>}
            {files.data && shown.length === 0 && <p className="py-4 text-sm text-bambu-gray">{t('picker.none')}</p>}
            {shown.map((file) => (
              <button
                key={file.id}
                type="button"
                onClick={() => onLibraryFile(file)}
                className="w-full flex items-center gap-3 px-2 py-2 text-left hover:bg-bambu-dark-tertiary"
              >
                <Box className="w-4 h-4 shrink-0 text-bambu-gray" />
                <span className="flex-1 min-w-0 truncate text-sm text-white">{file.filename}</span>
                <span className="text-xs text-bambu-gray">{(file.file_size / 1024 ** 2).toFixed(1)} MB</span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </ScrollableModalOverlay>
  );
}
