import i18n from '../../i18n';
import en from './en';
import es from './es';

/** The editor's own i18n namespace, kept out of upstream's locale files (see
 *  docs/fork.md). */
export const EDITOR_NS = 'editor';

i18n.addResourceBundle('en', EDITOR_NS, en, true, true);
i18n.addResourceBundle('es', EDITOR_NS, es, true, true);
