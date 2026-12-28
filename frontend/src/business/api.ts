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
  price_multiplier: Dec;
  rounding_rule: RoundingRule;
  cost_window: number;
  note: string | null;
}
/** The filament and electricity prices are Bambuddy settings, not edited here. */
export type RatesUpdate = Partial<Omit<Rates, 'id' | 'created_at' | 'filament_eur_per_kg' | 'energy_eur_per_kwh'>>;

export interface Spool {
  spool_id: number;
  material: string | null;
  color_name: string | null;
  brand: string | null;
  eur_per_kg: Dec;
  is_default_price: boolean;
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
  /** Not assigned to a product: their own use, out of the business figures. */
  unallocated: boolean;
  /** Everything when unassigned; else the part left as personal use. */
  personal_grams: Dec;
  personal_cost: Dec;
}

/** A print that just ended. It is copied, with its cost, at `ready_at`. */
export interface SettlingPrint {
  print_log_entry_id: number;
  name: string;
  status: PrintStatus;
  started_at: string;
  duration_seconds: number;
  total_grams: Dec;
  ready_at: string;
}

export interface FilamentIn {
  grams: Dec;
  material?: string | null;
  color?: string | null;
  spool_id?: number | null;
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
  multiplier: Dec | null;
  rounding_rule: RoundingRule | null;
  manual_price: Dec | null;
  active: boolean;
  extras: Extra[];
  cost: ProductCost;
  stock: number;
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

export interface Channel {
  id: number;
  name: string;
  fee_pct: Dec;
  fee_fixed: Dec;
  active: boolean;
}
export type ChannelIn = Omit<Channel, 'id'>;

export interface Sale {
  id: number;
  product_id: number;
  product_name: string;
  channel_id: number;
  channel_name: string;
  sold_at: string;
  quantity: number;
  unit_price: Dec;
  unit_cost: Dec | null;
  revenue: Dec;
  cost: Dec | null;
  fee: Dec;
  profit: Dec | null;
  margin_pct: Dec | null;
  rate_set_id: number;
  notes: string | null;
}

export interface SaleIn {
  product_id: number;
  quantity: number;
  sold_at: string;
  channel_id?: number | null;
  unit_price?: Dec | null;
  notes?: string | null;
}

/** 'spool' is not entered by hand: priced spools of the inventory appear by themselves. */
export const EXPENSE_CATEGORIES = ['part', 'tool', 'supplies', 'other'] as const;
export type ExpenseCategory = (typeof EXPENSE_CATEGORIES)[number];

/** Money the business paid. Counts in the month's balance, not in a piece's cost. */
export interface Expense {
  id: number;
  name: string;
  amount: Dec;
  /** YYYY-MM-DD */
  spent_on: string;
  category: ExpenseCategory | 'spool';
  shop: string | null;
  /** Set: its price, name and shop are changed in the inventory. */
  spool_ref: number | null;
  notes: string | null;
}
export type ExpenseIn = Omit<Expense, 'id' | 'spool_ref' | 'category'> & { category: ExpenseCategory };

export interface StockLine {
  product_id: number;
  product_name: string;
  sku: string | null;
  active: boolean;
  produced: number;
  sold: number;
  adjusted: number;
  on_hand: number;
  unit_cost: Dec | null;
  value: Dec | null;
}

export type MovementKind = 'production' | 'sale' | 'adjustment';

export interface Movement {
  id: number;
  product_id: number;
  kind: MovementKind;
  quantity: number;
  occurred_at: string;
  print_id: number | null;
  sale_id: number | null;
  notes: string | null;
}

export interface SavedQuote {
  id: number;
  name: string;
  created_at: string | null;
  input: QuoteIn;
  result: QuoteOut;
  notes: string | null;
}

export interface MonthFigures {
  month: string;
  prints: number;
  failed_prints: number;
  failure_rate: Dec | null;
  filament_grams: Dec;
  failed_grams: Dec;
  /** Not in `filament_grams`. */
  personal_grams: Dec;
  personal_cost: Dec;
  production_cost: Dec;
  failure_expense: Dec;
  purchases: Dec;
  pieces_good: number;
  pieces_rejected: number;
  units_sold: number;
  revenue: Dec;
  fees: Dec;
  cost_of_sales: Dec;
  gross_profit: Dec;
  net_profit: Dec;
}

export interface TopProduct {
  product_id: number;
  name: string;
  units_sold: number;
  revenue: Dec;
  profit: Dec;
  pieces_good: number;
}

export interface Dashboard {
  first: string;
  last: string;
  timezone: string;
  months: MonthFigures[];
  totals: MonthFigures;
  top_products: TopProduct[];
}

export type ExportDataset = 'monthly' | 'prints' | 'sales' | 'expenses' | 'products' | 'stock';
export const EXPORT_DATASETS: ExportDataset[] = ['monthly', 'prints', 'sales', 'expenses', 'products', 'stock'];

/** What an API key may do in the module, over REST and MCP. */
export interface ApiKeyAccess {
  can_read: boolean;
  /** Includes can_read. */
  can_manage: boolean;
}

export interface DeployStatus {
  configured: boolean;
  /** Where the server runs: Linux (systemd units) or the fork's Windows installer. */
  platform?: 'linux' | 'windows';
  /** Release stamped into a Windows installer build. */
  installed?: { tag: string; commit?: string; built_at?: string } | null;
  pending: { ref: string; requested_by?: string; requested_at?: string } | null;
  status: {
    state: 'running' | 'success' | 'failed';
    message: string;
    ref: string;
    started_at: string;
    finished_at: string | null;
    commit: string;
  } | null;
  log_tail: string[] | string | null;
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

  getSpools: () => call<Spool[]>('/spools'),

  getPrints: (filter: PrintFilter = {}) => {
    const params = new URLSearchParams();
    if (filter.status) params.set('status', filter.status);
    if (filter.unallocated) params.set('unallocated', 'true');
    if (filter.expense) params.set('expense', 'true');
    const qs = params.toString();
    return call<Print[]>(`/prints${qs ? `?${qs}` : ''}`);
  },
  importPrints: () => call<{ imported: number; prints: Print[] }>('/prints/import', { method: 'POST' }),
  /** Copy new prints without being asked: leaves out the ones deleted here. */
  syncPrints: () => call<{ imported: number; settling: SettlingPrint[] }>('/prints/sync', { method: 'POST' }),
  createPrint: (data: ManualPrintIn) => call<Print>('/prints', json('POST', data)),
  deletePrint: (id: number) => call<void>(`/prints/${id}`, { method: 'DELETE' }),
  setAllocations: (id: number, allocations: AllocationIn[], personalGrams: string) =>
    call<Print>(`/prints/${id}/allocations?personal_grams=${encodeURIComponent(personalGrams)}`, json('PUT', allocations)),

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
  getQuotes: () => call<SavedQuote[]>('/quotes'),
  saveQuote: (name: string, input: QuoteIn) => call<SavedQuote>('/quotes', json('POST', { name, input })),
  deleteQuote: (id: number) => call<void>(`/quotes/${id}`, { method: 'DELETE' }),

  getChannels: () => call<Channel[]>('/channels'),
  createChannel: (data: ChannelIn) => call<Channel>('/channels', json('POST', data)),
  updateChannel: (id: number, data: Partial<ChannelIn>) => call<Channel>(`/channels/${id}`, json('PATCH', data)),

  getSales: () => call<Sale[]>('/sales'),
  createSale: (data: SaleIn) => call<Sale>('/sales', json('POST', data)),
  deleteSale: (id: number) => call<void>(`/sales/${id}`, { method: 'DELETE' }),

  getExpenses: () => call<Expense[]>('/expenses'),
  createExpense: (data: ExpenseIn) => call<Expense>('/expenses', json('POST', data)),
  getExcludedSpools: () => call<Expense[]>('/expenses?excluded=true'),
  restoreExpense: (id: number) => call<void>(`/expenses/${id}/restore`, { method: 'POST' }),
  updateExpense: (id: number, data: Partial<ExpenseIn>) => call<Expense>(`/expenses/${id}`, json('PATCH', data)),
  deleteExpense: (id: number) => call<void>(`/expenses/${id}`, { method: 'DELETE' }),

  getDashboard: (first: string, last: string) => call<Dashboard>(`/dashboard?first=${first}&last=${last}`),
  /** Download a CSV through the authenticated client and save it. */
  downloadCsv: async (dataset: ExportDataset, first: string, last: string, style: 'excel' | 'standard') => {
    const token = getAuthToken();
    const response = await fetch(`${BASE}/export/${dataset}.csv?first=${first}&last=${last}&style=${style}`, {
      credentials: 'include',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!response.ok) throw new ApiError(`HTTP ${response.status}`, response.status);
    const disposition = response.headers.get('content-disposition') ?? '';
    const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `bambuddy-${dataset}.csv`;
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement('a');
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
  getApiKeyAccess: () => call<(ApiKeyAccess & { api_key_id: number })[]>('/api-keys/access'),
  setApiKeyAccess: (keyId: number, access: ApiKeyAccess) =>
    call<void>(`/api-keys/${keyId}/access`, json('PUT', access)),
  getDeployStatus: () => call<DeployStatus>('/system/deploy'),
  requestDeploy: (ref: string) => call<{ accepted: boolean }>('/system/deploy', json('POST', { ref })),
  getStock: () => call<StockLine[]>('/stock'),
  getMovements: (productId: number) => call<Movement[]>(`/stock/movements?product_id=${productId}`),
  addAdjustment: (productId: number, quantity: number, notes: string | null) =>
    call<Movement>('/stock/adjustments', json('POST', { product_id: productId, quantity, notes })),
  deleteAdjustment: (id: number) => call<void>(`/stock/adjustments/${id}`, { method: 'DELETE' }),
};
