import { useTranslation } from 'react-i18next';
import { useAuth } from '../../contexts/AuthContext';
import type { ApiKeyAccess } from '../api';
import { BUSINESS_NS } from '../i18n/register';
import { useApiKeyAccess } from './apiKeyAccess';

interface PermissionCheckboxProps {
  label: string;
  help: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}

/** One permission of a key, looking like those of upstream's create form. */
export function PermissionCheckbox({ label, help, checked, disabled, onChange }: PermissionCheckboxProps) {
  return (
    <label className={`flex items-center gap-3 ${disabled ? 'opacity-60' : 'cursor-pointer'}`}>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="w-4 h-4 text-bambu-green rounded border-bambu-dark-tertiary bg-bambu-dark focus:ring-bambu-green"
      />
      <div>
        <span className="text-white">{label}</span>
        <p className="text-xs text-bambu-gray">{help}</p>
      </div>
    </label>
  );
}

interface AccessFieldsProps {
  value: ApiKeyAccess;
  onChange: (value: ApiKeyAccess) => void;
}

/** The two business permissions of a key. Managing includes viewing. */
export function ApiKeyAccessFields({ value, onChange }: AccessFieldsProps) {
  const { t } = useTranslation(BUSINESS_NS);
  const { isAdmin } = useAuth();
  if (!isAdmin) return null;
  return (
    <>
      <PermissionCheckbox
        label={t('apiKeys.read')}
        help={t('apiKeys.readHelp')}
        checked={value.can_read}
        onChange={(on) => onChange({ can_read: on, can_manage: on && value.can_manage })}
      />
      <PermissionCheckbox
        label={t('apiKeys.manage')}
        help={t('apiKeys.manageHelp')}
        checked={value.can_manage}
        onChange={(on) => onChange({ can_read: on || value.can_read, can_manage: on })}
      />
    </>
  );
}

/** Badge in the list of keys, for a key with access to the module. */
export function ApiKeyAccessBadge({ keyId }: { keyId: number }) {
  const { t } = useTranslation(BUSINESS_NS);
  const access = useApiKeyAccess().data?.find((a) => a.api_key_id === keyId);
  if (!access?.can_read) return null;
  return (
    <span className="px-1.5 py-0.5 bg-rose-100 dark:bg-rose-500/20 text-rose-700 dark:text-rose-400 rounded">
      {access.can_manage ? t('apiKeys.badge') : t('apiKeys.badgeRead')}
    </span>
  );
}
