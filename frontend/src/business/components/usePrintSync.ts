import { useQuery, useQueryClient } from '@tanstack/react-query';
import { businessApi } from '../api';

/** Outside the ['business'] keys, which every change invalidates. */
export const PRINT_SYNC_KEY = ['business-print-sync'];

/** Copy new prints on opening the module and every minute while it is on
 *  screen. Tabs share one query. A failure is not shown: the Prints tab has a
 *  button that does the same and reports it. */
export function usePrintSync(enabled = true) {
  const queryClient = useQueryClient();
  return useQuery({
    queryKey: PRINT_SYNC_KEY,
    queryFn: async () => {
      const result = await businessApi.syncPrints();
      if (result.imported) void queryClient.invalidateQueries({ queryKey: ['business'] });
      return result;
    },
    enabled,
    refetchInterval: 60_000,
  });
}
