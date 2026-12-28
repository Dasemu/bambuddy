import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Loader2, Pencil } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api, type APIKey, type APIKeyPermissions } from '../../api/client';
import { Button } from '../../components/Button';
import { useAuth } from '../../contexts/AuthContext';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type ApiKeyAccess } from '../api';
import { BUSINESS_NS } from '../i18n/register';
import { ApiKeyAccessFields, PermissionCheckbox } from './ApiKeyAccessFields';
import { API_KEY_ACCESS_QUERY, NO_ACCESS, useApiKeyAccess } from './apiKeyAccess';
import { Dialog } from './Dialog';

/** Upstream's permissions in the order of its create form, with its own texts. */
const PERMISSIONS: [keyof APIKeyPermissions, string][] = [
  ['can_read_status', 'readStatus'],
  ['can_queue', 'manageQueue'],
  ['can_control_printer', 'controlPrinter'],
  ['can_manage_library', 'manageLibrary'],
  ['can_manage_inventory', 'manageInventory'],
  ['can_manage_maintenance', 'manageMaintenance'],
  ['can_manage_archives', 'manageArchives'],
  ['can_manage_projects', 'manageProjects'],
  ['can_access_cloud', 'cloudAccess'],
  ['can_update_energy_cost', 'updateEnergyCost'],
  ['can_send_notifications', 'sendNotifications'],
];

/** Pencil in the list of API keys that opens the key's permissions. */
export function EditApiKeyButton({ apiKey }: { apiKey: APIKey }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { hasPermission, isAdmin } = useAuth();
  const { data: access } = useApiKeyAccess();
  const [open, setOpen] = useState(false);
  if (!hasPermission('api_keys:update')) return null;
  return (
    <>
      <Button
        variant="secondary"
        size="sm"
        onClick={() => setOpen(true)}
        disabled={isAdmin && !access}
        title={t('apiKeys.edit')}
        aria-label={t('apiKeys.edit')}
      >
        <Pencil className="w-4 h-4" />
      </Button>
      {open && (
        <EditApiKeyDialog
          apiKey={apiKey}
          access={access?.find((a) => a.api_key_id === apiKey.id) ?? NO_ACCESS}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}

function EditApiKeyDialog({ apiKey, access, onClose }: { apiKey: APIKey; access: ApiKeyAccess; onClose: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { t: upstream } = useTranslation();
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  // Only what was touched is sent, so nothing else is overwritten.
  const [changes, setChanges] = useState<Partial<APIKeyPermissions>>({});
  const [business, setBusiness] = useState<ApiKeyAccess>({ can_read: access.can_read, can_manage: access.can_manage });

  const save = useMutation({
    mutationFn: async () => {
      if (Object.keys(changes).length > 0) await api.updateAPIKey(apiKey.id, changes);
      if (business.can_read !== access.can_read || business.can_manage !== access.can_manage) {
        await businessApi.setApiKeyAccess(apiKey.id, business);
      }
    },
    onSuccess: () => {
      showToast(t('apiKeys.saved'));
      onClose();
    },
    onError: (error: Error) => showToast(t('common.error', { message: error.message }), 'error'),
    // Also after an error: the first of the two calls may have been saved.
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['api-keys'] });
      queryClient.invalidateQueries({ queryKey: API_KEY_ACCESS_QUERY });
    },
  });

  return (
    <Dialog
      title={t('apiKeys.editTitle', { name: apiKey.name, interpolation: { escapeValue: false } })}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button onClick={() => save.mutate()} disabled={save.isPending}>
            {save.isPending && <Loader2 className="w-4 h-4 animate-spin" />}
            {t('common.save')}
          </Button>
        </>
      }
    >
      <p className="text-sm text-bambu-gray">{t('apiKeys.editHelp')}</p>
      <div className="space-y-2">
        {PERMISSIONS.map(([flag, text]) => {
          const noOwner = flag === 'can_access_cloud' && apiKey.user_id === null;
          return (
            <PermissionCheckbox
              key={flag}
              label={upstream(`settings.${text}`)}
              help={noOwner ? t('apiKeys.legacyCloud') : upstream(`settings.${text}Description`)}
              checked={changes[flag] ?? apiKey[flag]}
              disabled={noOwner && !apiKey[flag]}
              onChange={(on) => setChanges((prev) => ({ ...prev, [flag]: on }))}
            />
          );
        })}
        <ApiKeyAccessFields value={business} onChange={setBusiness} />
      </div>
    </Dialog>
  );
}
