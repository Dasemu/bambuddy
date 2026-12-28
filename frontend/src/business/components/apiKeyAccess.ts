import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useAuth } from '../../contexts/AuthContext';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type ApiKeyAccess } from '../api';
import { BUSINESS_NS } from '../i18n/register';

export const NO_ACCESS: ApiKeyAccess = { can_read: false, can_manage: false };
export const API_KEY_ACCESS_QUERY = ['business', 'api-key-access'];

/** Every key's access to the module. Only administrators can see or change it. */
export function useApiKeyAccess() {
  const { isAdmin } = useAuth();
  return useQuery({ queryKey: API_KEY_ACCESS_QUERY, queryFn: businessApi.getApiKeyAccess, enabled: isAdmin });
}

/** Give a key that was just created the access ticked in the create form. */
export function useGrantBusinessAccess() {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  return (keyId: number, access: ApiKeyAccess) => {
    if (!access.can_read) return;
    businessApi
      .setApiKeyAccess(keyId, access)
      .catch((error: Error) => showToast(t('apiKeys.accessFailed', { message: error.message }), 'error'))
      .finally(() => queryClient.invalidateQueries({ queryKey: API_KEY_ACCESS_QUERY }));
  };
}
