import i18n from '../../i18n';
import en from './en';
import es from './es';

/** The module's own i18n namespace, "business". It is kept out of upstream's
 *  locale files, which change on every release (see docs/fork.md). */
export const BUSINESS_NS = 'business';

i18n.addResourceBundle('en', BUSINESS_NS, en, true, true);
i18n.addResourceBundle('es', BUSINESS_NS, es, true, true);
