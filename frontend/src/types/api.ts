export type DietType = 'veg' | 'jain' | 'eggetarian' | 'nonveg';

export interface Profile {
  id: string;
  user_id: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget_paise: number | null;
  budget_rupees: number | null;
  default_address: string | null;
  default_lat: number | null;
  default_lng: number | null;
  created_at: string;
  updated_at: string;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
  profile: Profile | null;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  trust_boundary: string;
  has_content_warning: boolean;
  lat: number;
  lng: number;
  rating: string | number;
  open_hours: string;
  is_open: boolean;
  is_orderable: boolean;
  unavailable_reason: string | null;
  price_band: number;
  estimated_travel_minutes: number | null;
  eta_method: string | null;
  safe_dish_count: number | null;
}

export interface RestaurantListResponse {
  items: RestaurantSummary[];
  total: number;
  limit: number;
  offset: number;
  message: string | null;
}

export interface Dish {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: 'veg' | 'egg' | 'nonveg';
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price_paise: number;
  price_rupees: string | number;
  prep_minutes: number;
  rating: string | number;
  eta_minutes: number | null;
  eta_method: string | null;
  is_safe_for_user: boolean | null;
  safety_issues: string[];
}

export interface MenuResponse {
  restaurant: RestaurantSummary;
  items: Dish[];
  total: number;
  filtered_out_count: number;
  limit: number;
  offset: number;
  message: string | null;
}

export interface PriceBreakdown {
  subtotal_paise: number;
  tax_paise: number;
  delivery_fee_paise: number;
  total_paise: number;
  subtotal_rupees: string | number;
  tax_rupees: string | number;
  delivery_fee_rupees: string | number;
  total_rupees: string | number;
  budget_paise: number | null;
  remaining_budget_paise: number | null;
  requires_high_value_confirm: boolean;
}

export interface CartItem {
  dish_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  unit_price_paise: number;
  unit_price_rupees: string | number;
  quantity: number;
  line_total_paise: number;
  line_total_rupees: string | number;
  prep_minutes: number;
}

export interface Cart {
  cart_id: string;
  cart_version: number;
  restaurant_id: string | null;
  restaurant_name: string | null;
  restaurant_city: string | null;
  restaurant_is_open: boolean | null;
  items: CartItem[];
  pricing: PriceBreakdown;
  prep_minutes: number | null;
  travel_minutes: number | null;
  eta_minutes: number | null;
  eta_method: string | null;
  delivery_address: string | null;
  active_confirmation_valid: boolean;
  updated_at: string;
}

export interface PreviewOrder {
  confirmation_id: string;
  expires_at: string;
  cart_version: number;
  restaurant_id: string;
  restaurant_name: string;
  restaurant_city: string;
  items: CartItem[];
  pricing: PriceBreakdown;
  delivery_address: string;
  prep_minutes: number;
  travel_minutes: number;
  eta_minutes: number;
  eta_method: string;
  requires_high_value_confirm: boolean;
  high_value_challenge: string | null;
  consent_notice: string;
}

export interface OrderItem {
  dish_id: string;
  dish_name_snapshot: string;
  unit_price_paise: number;
  unit_price_rupees: string | number;
  quantity: number;
  line_total_paise: number;
  line_total_rupees: string | number;
}

export interface OrderStatusEvent {
  from_status: string | null;
  to_status: string;
  note: string | null;
  created_at: string;
  event_id?: string;
}

export interface OrderSummary {
  id: string;
  order_number: string;
  restaurant_id: string;
  restaurant_name: string | null;
  status: string;
  total_paise: number;
  total_rupees: string | number;
  eta_minutes: number;
  remaining_eta_minutes?: number | null;
  tracking_mode?: string;
  item_count: number;
  created_at: string;
  updated_at: string;
}

export interface OrderDetail {
  id: string;
  order_number: string;
  user_id: string;
  restaurant_id: string;
  restaurant_name: string | null;
  status: string;
  cancellable: boolean;
  pricing: PriceBreakdown;
  prep_minutes: number;
  travel_minutes: number;
  eta_minutes: number;
  remaining_eta_minutes?: number | null;
  tracking_mode?: string;
  delivery_address: string;
  cancel_reason: string | null;
  cancelled_at: string | null;
  items: OrderItem[];
  status_history: OrderStatusEvent[];
  created_at: string;
  updated_at: string;
}

export interface OrderListResponse {
  items: OrderSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface ToolTraceEntry {
  tool: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  summary?: Record<string, unknown>;
  error?: { code: string; message: string };
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'tool';
  content: string;
  tool_name?: string | null;
  tool_trace?: ToolTraceEntry[] | null;
  correlation_id?: string | null;
  metrics?: Record<string, unknown> | null;
  created_at: string;
}

export interface ConversationSummary {
  id: string;
  title: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail {
  id: string;
  title: string | null;
  status: string;
  state: Record<string, unknown>;
  messages: ChatMessage[];
  created_at: string;
  updated_at: string;
}

export interface PendingConfirmation {
  source: 'cart' | 'chat';
  conversation_id?: string;
  confirmation_id: string;
  high_value_challenge?: string | null;
  stage: 'normal' | 'high_value';
  cart_version: number;
  total_paise: number;
  requires_high_value_confirm: boolean;
  expires_at?: string;
  summary?: {
    restaurant_name?: string;
    items?: CartItem[];
    pricing?: PriceBreakdown;
    delivery_address?: string;
    eta_minutes?: number;
  };
}

export type SSEEvent = {
  event: string;
  data: Record<string, unknown>;
  id?: string;
};

export interface OrderStatusCardData {
  id: string;
  order_number?: string;
  restaurant_name?: string | null;
  status: string;
  eta_minutes?: number;
  remaining_eta_minutes?: number | null;
  tracking_mode?: string;
  updated_at?: string;
}

export function formatINR(paise: number): string {
  const rupees = paise / 100;
  return `₹${rupees.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function parseUtcIso(iso: string): Date {
  const trimmed = iso.trim();
  const hasZone = /([zZ]|[+-]\d{2}:\d{2})$/.test(trimmed);
  return new Date(hasZone ? trimmed : `${trimmed}Z`);
}

export function formatISTTime(iso: string): string {
  const dt = parseUtcIso(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const formatted = new Intl.DateTimeFormat('en-IN', {
    timeZone: 'Asia/Kolkata',
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
  })
    .format(dt)
    .toUpperCase();
  return `${formatted} IST`;
}

export function formatISTDateTime(iso: string): string {
  const dt = parseUtcIso(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const formatted = new Intl.DateTimeFormat('en-IN', {
    timeZone: 'Asia/Kolkata',
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
  })
    .format(dt)
    .toUpperCase();
  return `${formatted} IST`;
}
