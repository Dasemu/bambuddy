import { useEffect, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { ScrollableModalOverlay } from '../../components/ScrollableModalOverlay';
import { BUSINESS_NS } from '../i18n/register';

interface DialogProps {
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
}

/** A dialog panel over upstream's scrollable backdrop: full width on a phone. */
export function Dialog({ title, onClose, children, footer }: DialogProps) {
  const { t } = useTranslation(BUSINESS_NS);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <ScrollableModalOverlay className="bg-black/60" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-2xl bg-bambu-dark-secondary rounded-xl border border-bambu-dark-tertiary">
        <div className="flex items-center justify-between px-4 py-3 border-b border-bambu-dark-tertiary">
          <h2 className="text-lg font-semibold text-white">{title}</h2>
          <button type="button" onClick={onClose} className="p-2 text-bambu-gray hover:text-white" aria-label={t('common.close')}>
            <X className="w-5 h-5" />
          </button>
        </div>
        <div className="p-4 space-y-4">{children}</div>
        {footer && <div className="flex justify-end gap-2 px-4 py-3 border-t border-bambu-dark-tertiary">{footer}</div>}
      </div>
    </ScrollableModalOverlay>
  );
}
