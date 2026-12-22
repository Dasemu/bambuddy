/**
 * Client for the business module's routes (/api/v1/business/...).
 *
 * Money and quantities travel as decimal strings ("12.3400"), never as JS
 * numbers, so that nothing is rounded in the browser. The backend does every
 * calculation; this client only sends what was typed and shows what it gets.
 */
import { ApiError, getAuthToken } from '../api/client';

const BASE = '/api/v1/business';

/** A decimal sent or received as a string, e.g. "12.5000". */
export type Dec = string;

export type RoundingRule = 'none' | 'up_0_50' | 'up_1' | 'end_90' | 'end_95';
export const ROUNDING_RULES: RoundingRule[] = ['none', 'up_0_50', 'up_1', 'end_90', 'end_95'];

export type PrintStatus = 'completed' | 'failed' | 'cancelled';
export const PRINT_STATUSES: PrintStatus[] = ['completed', 'failed', 'cancelled'];

export interface Rates {
  id: number;
  created_at: string | null;
  filament_eur_per_kg: Dec;
  energy_eur_per_kwh: Dec;
  printer_power_kw: Dec;
  machine_eur_per_hour: Dec;
  labour_eur_per_hour: Dec;
  price_multiplier: Dec;
  rounding_rule: RoundingRule;
  cost_window: number;
  note: string | null;
}
export type RatesUpdate = Partial<Omit<Rates, 'id' | 'created_at'>>;

export interface SpoolPrice {
  spool_id: number;
  material: string | null;
  color_name: string | null;
  brand: string | null;
  label_weight: number;
  archived: boolean;
  roll_price: Dec | null;
  roll_grams: number | null;
  eur_per_kg: Dec | null;
  source: 'roll_price' | 'upstream' | 'default';
}

export interface FilamentLine {
  material: string | null;
  color: string | null;
  spool_ref: number | null;
  grams: Dec;
  eur_per_kg: Dec;
  cost: Dec;
}

export interface Allocation {
  product_id: number;
  product_name: string;
  good: number;
  rejected: number;
  grams_override: Dec | null;
  grams: Dec;
  cost_share: Dec;
  unit_cost: Dec | null;
}

export interface Print {
  id: number;
  source: string;
  print_log_entry_id: number | null;
  name: string;
  status: PrintStatus;
  is_expense: boolean;
  started_at: string;
  duration_seconds: number;
  total_grams: Dec;
  energy_kwh: Dec;
  energy_measured: boolean;
  filament_cost: Dec;
  energy_cost: Dec;
  machine_cost: Dec;
  total_cost: Dec;
  rate_set_id: number;
  has_thumbnail: boolean;
  notes: string | null;
  filaments: FilamentLine[];
  allocations: Allocation[];
  unallocated: boolean;
}

export interface FilamentIn {
  grams: Dec;
  material?: string | null;
  eur_per_kg?: Dec | null;
}

export interface ManualPrintIn {
  name: string;
  status: PrintStatus;
  started_at: string;
  duration_minutes: number;
  filaments: FilamentIn[];
  energy_kwh?: Dec | null;
  notes?: string | null;
}

export interface AllocationIn {
  product_id: number;
  good: number;
  rejected: number;
  grams_override?: Dec | null;
}

export interface Price {
  suggested: Dec;
  price: Dec;
  margin: Dec;
  margin_pct: Dec | null;
  is_override: boolean;
}

export interface ProductCost {
  batches: number;
  good_pieces: number;
  rejected_pieces: number;
  production_per_piece: Dec | null;
  labour_per_piece: Dec;
  extras_per_piece: Dec;
  cost_per_piece: Dec | null;
  multiplier: Dec;
  rounding_rule: RoundingRule;
  price: Price | null;
}

export interface Extra {
  name: string;
  unit_cost: Dec;
}

export interface Product {
  id: number;
  name: string;
  sku: string | null;
  description: string | null;
  has_photo: boolean;
  reference_grams: Dec | null;
  labour_minutes: Dec;
  multiplier: Dec | null;
  rounding_rule: RoundingRule | null;
  manual_price: Dec | null;
  active: boolean;
  extras: Extra[];
  cost: ProductCost;
}

export interface ProductHistoryItem {
  print_id: number;
  print_name: string;
  started_at: string;
  good: number;
  rejected: number;
  cost_share: Dec;
  unit_cost: Dec | null;
}

export interface ProductDetail extends Product {
  history: ProductHistoryItem[];
}

export interface ProductIn {
  name: string;
  sku: string | null;
  description: string | null;
  reference_grams: Dec | null;
  labour_minutes: Dec;
  multiplier: Dec | null;
  rounding_rule: RoundingRule | null;
  manual_price: Dec | null;
  active: boolean;
  extras: Extra[];
}

export interface QuoteIn {
  grams_per_plate: Dec;
  eur_per_kg?: Dec | null;
  print_minutes_per_plate: Dec;
  pieces_per_plate: number;
  quantity: number;
  labour_minutes_per_piece: Dec;
  extras_per_piece: Dec;
  multiplier?: Dec | null;
  rounding_rule?: RoundingRule | null;
}

export interface QuoteOut {
  rate_set_id: number;
  plates: number;
  plate_filament: Dec;
  plate_energy: Dec;
  plate_machine: Dec;
  plate_total: Dec;
  unit_cost: Dec;
  unit_price: Price;
  total_cost: Dec;
  total_price: Dec;
}

export interface PrintFilter {
  status?: PrintStatus;
  unallocated?: boolean;
  expense?: boolean;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) };
  if (init.body && !(init.body instanceof FormData)) headers['Content-Type'] = 'application/json';
  const token = getAuthToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`${BASE}${path}`, { ...init, headers, cache: 'no-store', credentials: 'include' });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = body?.detail;
    let message = `HTTP ${response.status}`;
    if (typeof detail === 'string') message = detail;
    else if (Array.isArray(detail)) {
      const joined = detail
        .map((e: { msg?: string }) => (e.msg ?? '').replace(/^Value error,\s*/i, ''))
        .filter(Boolean)
        .join('; ');
      if (joined) message = joined;
    }
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const businessApi = {
  getRates: () => call<Rates>('/rates'),
  getRatesHistory: () => call<Rates[]>('/rates/history'),
  updateRates: (data: RatesUpdate) => call<Rates>('/rates', json('PUT', data)),

  getSpoolPrices: (includeArchived: boolean) =>
    call<SpoolPrice[]>(`/spool-prices${includeArchived ? '?include_archived=true' : ''}`),
  setSpoolPrice: (spoolId: number, rollPrice: Dec, rollGrams: number | null) =>
    call<SpoolPrice>(`/spool-prices/${spoolId}`, json('PUT', { roll_price: rollPrice, roll_grams: rollGrams })),
  deleteSpoolPrice: (spoolId: number) => call<void>(`/spool-prices/${spoolId}`, { method: 'DELETE' }),

  getPrints: (filter: PrintFilter = {}) => {
    const params = new URLSearchParams();
    if (filter.status) params.set('status', filter.status);
    if (filter.unallocated) params.set('unallocated', 'true');
    if (filter.expense) params.set('expense', 'true');
    const qs = params.toString();
    return call<Print[]>(`/prints${qs ? `?${qs}` : ''}`);
  },
  importPrints: () => call<{ imported: number; prints: Print[] }>('/prints/import', { method: 'POST' }),
  createPrint: (data: ManualPrintIn) => call<Print>('/prints', json('POST', data)),
  deletePrint: (id: number) => call<void>(`/prints/${id}`, { method: 'DELETE' }),
  setAllocations: (id: number, allocations: AllocationIn[]) =>
    call<Print>(`/prints/${id}/allocations`, json('PUT', allocations)),

  getProducts: (includeInactive: boolean) =>
    call<Product[]>(`/products${includeInactive ? '?include_inactive=true' : ''}`),
  getProduct: (id: number) => call<ProductDetail>(`/products/${id}`),
  createProduct: (data: ProductIn) => call<Product>('/products', json('POST', data)),
  updateProduct: (id: number, data: Partial<ProductIn>) => call<Product>(`/products/${id}`, json('PATCH', data)),
  deleteProduct: (id: number) => call<void>(`/products/${id}`, { method: 'DELETE' }),
  uploadPhoto: (id: number, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return call<Product>(`/products/${id}/photo`, { method: 'POST', body: form });
  },
  deletePhoto: (id: number) => call<void>(`/products/${id}/photo`, { method: 'DELETE' }),
  photoUrl: (id: number, bust: string | number = '') => `${BASE}/products/${id}/photo${bust ? `?v=${bust}` : ''}`,

  quote: (data: QuoteIn) => call<QuoteOut>('/quote', json('POST', data)),
};
