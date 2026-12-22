import { useEffect, useState } from 'react';
import { getAuthToken } from '../../api/client';
import { businessApi } from '../api';

/** Product photos sit behind admin auth, so an <img src> cannot fetch them
 *  directly: fetch with the token and show an object URL. */
export function usePhoto(productId: number, hasPhoto: boolean, version: string | number = ''): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!hasPhoto) {
      setUrl(null);
      return;
    }
    let objectUrl: string | null = null;
    let cancelled = false;
    const token = getAuthToken();
    fetch(businessApi.photoUrl(productId, version), {
      credentials: 'include',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((r) => (r.ok ? r.blob() : null))
      .then((blob) => {
        if (cancelled || !blob) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => setUrl(null));
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [productId, hasPhoto, version]);
  return url;
}
