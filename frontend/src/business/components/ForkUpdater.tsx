import { useState, type ReactNode } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { RefreshCw } from 'lucide-react';
import { Button } from '../../components/Button';
import { ConfirmModal } from '../../components/ConfirmModal';
import { useToast } from '../../contexts/ToastContext';
import { businessApi } from '../api';
import { formatDateTime } from '../format';
import { BUSINESS_NS } from '../i18n/register';

/** Stands where Settings shows upstream's updater, passed as children and never
 *  rendered: upstream's versions would replace the fork. */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export function UpdaterSlot(_props: { children: ReactNode }) {
  return <ForkUpdater />;
}

/** Updates the server to the fork's latest version, with the last update's state. */
export function ForkUpdater() {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const [confirming, setConfirming] = useState(false);
  const status = useQuery({
    queryKey: ['business', 'deploy'],
    queryFn: businessApi.getDeployStatus,
    refetchInterval: (q) => (q.state.data?.pending || q.state.data?.status?.state === 'running' ? 5000 : false),
    retry: false,
  });
  const deploy = useMutation({
    mutationFn: () => businessApi.requestDeploy('main'),
    onSuccess: () => {
      setConfirming(false);
      showToast(t('deploy.pending'), 'success');
      void status.refetch();
    },
    onError: (e: Error) => {
      setConfirming(false);
      showToast(t('common.error', { message: e.message }), 'error');
    },
  });

  const data = status.data;
  const last = data?.status;
  const busy = !!data?.pending || last?.state === 'running';
  const log = Array.isArray(data?.log_tail) ? data.log_tail.join('\n') : (data?.log_tail ?? '');

  return (
    <div className="space-y-3">
      <p className="text-white">{t('deploy.title')}</p>
      <p className="text-sm text-bambu-gray">{t(data?.platform === 'windows' ? 'deploy.helpWindows' : 'deploy.help')}</p>
      {data?.installed?.tag && (
        <p className="text-xs text-bambu-gray-light">{t('deploy.installed', { tag: data.installed.tag })}</p>
      )}
      {data && !data.configured ? (
        <p className="text-sm text-yellow-400">{t('deploy.notConfigured')}</p>
      ) : (
        <Button onClick={() => setConfirming(true)} disabled={busy || deploy.isPending || !data}>
          <RefreshCw className={`w-4 h-4 ${busy ? 'animate-spin' : ''}`} />
          {t('deploy.button')}
        </Button>
      )}
      {data?.pending && <p className="text-sm text-bambu-gray-light">{t('deploy.pending')}</p>}
      {last && (
        <div className="text-sm text-bambu-gray-light">
          <div>
            {t(`deploy.state.${last.state}`)} · {formatDateTime(last.finished_at ?? last.started_at)}
          </div>
          <div className="text-xs text-bambu-gray">{t('deploy.last', { message: last.message })}</div>
        </div>
      )}
      {log && (
        <details className="text-xs">
          <summary className="cursor-pointer text-bambu-gray">{t('deploy.log')}</summary>
          <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap text-bambu-gray-light">{log}</pre>
        </details>
      )}
      {confirming && (
        <ConfirmModal
          title={t('deploy.title')}
          message={t('deploy.confirm')}
          confirmText={t('deploy.button')}
          cancelText={t('common.cancel')}
          isLoading={deploy.isPending}
          onConfirm={() => deploy.mutate()}
          onCancel={() => setConfirming(false)}
        />
      )}
    </div>
  );
}
