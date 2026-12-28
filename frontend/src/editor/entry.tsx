import { Move3d } from 'lucide-react';
import type { NavigateFunction } from 'react-router-dom';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Button } from '../components/Button';
import type { ContextMenuItem } from '../components/ContextMenu';
import i18n from '../i18n';
import { EDITOR_NS } from './i18n/register';
import { isEditableFile } from './model/editable';

interface EditableFile {
  id: number;
  filename: string;
  file_type?: string | null;
}

/** "Edit in 3D" for a file's menu; nothing for files it cannot open. */
// eslint-disable-next-line react-refresh/only-export-components
export function editMenuItem(file: EditableFile, navigate: NavigateFunction, allowed: boolean): ContextMenuItem[] {
  if (!isEditableFile(file)) return [];
  return [
    {
      label: i18n.t('open', { ns: EDITOR_NS }),
      icon: <Move3d className="w-4 h-4" />,
      onClick: () => navigate(`/editor/${file.id}`),
      disabled: !allowed,
    },
  ];
}

/** The same, as a button for the 3D preview. */
export function EditButton({ file }: { file: EditableFile }) {
  const { t } = useTranslation(EDITOR_NS);
  const navigate = useNavigate();
  if (!isEditableFile(file)) return null;
  return (
    <Button variant="secondary" size="sm" onClick={() => navigate(`/editor/${file.id}`)}>
      <Move3d className="w-4 h-4" />
      {t('open')}
    </Button>
  );
}
