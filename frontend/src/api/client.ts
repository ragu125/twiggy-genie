import type {
  Cart,
  ConversationDetail,
  ConversationSummary,
  DietType,
  MenuResponse,
  OrderDetail,
  OrderListResponse,
  PreviewOrder,
  Profile,
  RestaurantListResponse,
  SSEEvent,
  TokenResponse,
  User,
} from '../types/api';

const API_BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || '').replace(/\/+$/, '');

export class ApiError extends Error {
  code: string;
  status: number;
  details: Record<string, unknown>;

  constructor(code: string, message: string, status: number, details: Record<string, unknown> = {}) {
    super(message);
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

export interface TokenStorage {
  getAccess(): string | null;
  getRefresh(): string | null;
  setTokens(access: string, refresh: string | null): void;
  clear(): void;
}

const ACCESS_KEY = 'tg_access_token';
const REFRESH_KEY = 'tg_refresh_token';

export const tokenStorage: TokenStorage = {
  getAccess: () => localStorage.getItem(ACCESS_KEY),
  getRefresh: () => localStorage.getItem(REFRESH_KEY),
  setTokens: (access, refresh) => {
    localStorage.setItem(ACCESS_KEY, access);
    if (refresh) localStorage.setItem(REFRESH_KEY, refresh);
    else localStorage.removeItem(REFRESH_KEY);
  },
  clear: () => {
    localStorage.removeItem(ACCESS_KEY);
    localStorage.removeItem(REFRESH_KEY);
  },
};

export function parseSSEBuffer(chunk: string): { events: SSEEvent[]; remainder: string } {
  const normalized = chunk.replace(/\r\n/g, '\n');
  const blocks = normalized.split('\n\n');
  const remainder = blocks.pop() ?? '';
  const events: SSEEvent[] = [];

  for (const block of blocks) {
    if (!block.trim()) continue;
    let eventName = 'message';
    let dataLine = '';
    let eventId: string | undefined;
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLine += line.slice(5).trim();
      } else if (line.startsWith('id:')) {
        eventId = line.slice(3).trim();
      }
    }
    if (dataLine) {
      try {
        events.push({
          event: eventName,
          data: JSON.parse(dataLine) as Record<string, unknown>,
          ...(eventId ? { id: eventId } : {}),
        });
      } catch {
        events.push({
          event: eventName,
          data: { raw: dataLine },
          ...(eventId ? { id: eventId } : {}),
        });
      }
    }
  }
  return { events, remainder };
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  retryOn401 = true,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json');
  }
  const token = tokenStorage.getAccess();
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const resp = await fetch(`${API_BASE}${path}`, { ...options, headers });

  if (resp.status === 401 && retryOn401 && tokenStorage.getRefresh()) {
    const refreshed = await tryRefreshToken();
    if (refreshed) {
      return request<T>(path, options, false);
    }
  }

  if (!resp.ok) {
    let code = 'HTTP_ERROR';
    let message = `Request failed (${resp.status})`;
    let details: Record<string, unknown> = {};
    try {
      const body = (await resp.json()) as {
        error?: { code?: string; message?: string; details?: Record<string, unknown> };
      };
      if (body?.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
        details = body.error.details ?? {};
      }
    } catch {
      // keep default error info
    }
    throw new ApiError(code, message, resp.status, details);
  }

  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

async function tryRefreshToken(): Promise<boolean> {
  const rt = tokenStorage.getRefresh();
  if (!rt) return false;
  try {
    const resp = await fetch(`${API_BASE}/api/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: rt }),
    });
    if (!resp.ok) {
      tokenStorage.clear();
      return false;
    }
    const data = (await resp.json()) as TokenResponse;
    tokenStorage.setTokens(data.access_token, data.refresh_token);
    return true;
  } catch {
    return false;
  }
}

export const api = {
  // Auth & Profile
  signup: (body: {
    email: string;
    password: string;
    full_name: string;
    city: string;
    diet: DietType;
    allergens: string[];
    budget?: number;
  }) => request<TokenResponse>('/api/auth/signup', { method: 'POST', body: JSON.stringify(body) }, false),

  login: (email: string, password: string) =>
    request<TokenResponse>(
      '/api/auth/login',
      { method: 'POST', body: JSON.stringify({ email, password }) },
      false,
    ),

  logout: (refresh_token?: string | null) =>
    request<void>(
      '/api/auth/logout',
      {
        method: 'POST',
        body: refresh_token ? JSON.stringify({ refresh_token }) : undefined,
      },
      false,
    ),

  evalToken: (body: { diet: DietType; allergens: string[]; city: string; budget?: number }) =>
    request<{ token: string }>(
      '/api/eval/token',
      { method: 'POST', body: JSON.stringify(body) },
      false,
    ),

  getMe: () => request<User>('/api/auth/me'),

  getProfile: () => request<Profile>('/api/profile'),

  updateProfile: (body: Partial<{
    diet: DietType;
    allergens: string[];
    city: string;
    budget: number | null;
    default_address: string | null;
  }>) => request<Profile>('/api/profile', { method: 'PATCH', body: JSON.stringify(body) }),

  // Catalog
  listRestaurants: (params: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== '' && v !== null) qs.set(k, String(v));
    });
    return request<RestaurantListResponse>(`/api/restaurants?${qs.toString()}`);
  },

  getMenu: (restaurantId: string, params: Record<string, string | number | boolean | undefined> = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== '' && v !== null) qs.set(k, String(v));
    });
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<MenuResponse>(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu${suffix}`);
  },

  // Cart
  getCart: () => request<Cart>('/api/cart'),

  addCartItem: (dish_id: string, quantity = 1, replace_dish_id?: string) =>
    request<Cart>('/api/cart/items', {
      method: 'POST',
      body: JSON.stringify({ dish_id, quantity, replace_dish_id }),
    }),

  updateCartItem: (dish_id: string, quantity: number) =>
    request<Cart>(`/api/cart/items/${encodeURIComponent(dish_id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ quantity }),
    }),

  removeCartItem: (dish_id: string) =>
    request<Cart>(`/api/cart/items/${encodeURIComponent(dish_id)}`, { method: 'DELETE' }),

  clearCart: () => request<Cart>('/api/cart', { method: 'DELETE' }),

  // Orders
  previewOrder: (body: { delivery_address?: string; max_budget?: number }) =>
    request<PreviewOrder>('/api/orders/preview', { method: 'POST', body: JSON.stringify(body) }),

  confirmHighValue: (confirmation_id: string, high_value_challenge: string) =>
    request<{ confirmation_id: string; high_value_confirmed: boolean }>('/api/orders/confirm-high-value', {
      method: 'POST',
      body: JSON.stringify({ confirmation_id, high_value_challenge }),
    }),

  placeOrder: (confirmation_id: string) =>
    request<OrderDetail>('/api/orders/place', {
      method: 'POST',
      body: JSON.stringify({ confirmation_id }),
    }),

  listOrders: () => request<OrderListResponse>('/api/orders?limit=50'),

  getOrder: (orderId: string) => request<OrderDetail>(`/api/orders/${encodeURIComponent(orderId)}`),

  cancelOrder: (orderId: string, reason?: string) =>
    request<OrderDetail>(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),

  // Chat / Genie
  createConversation: (title?: string) =>
    request<ConversationDetail>('/api/chat/conversations', {
      method: 'POST',
      body: JSON.stringify({ title }),
    }),

  listConversations: () => request<ConversationSummary[]>('/api/chat/conversations'),

  getConversation: (conversationId: string) =>
    request<ConversationDetail>(`/api/chat/conversations/${encodeURIComponent(conversationId)}`),

  deleteConversation: (conversationId: string) =>
    request<void>(`/api/chat/conversations/${encodeURIComponent(conversationId)}`, {
      method: 'DELETE',
    }),

  confirmChatOrder: (body: {
    conversation_id: string;
    confirmation_id: string;
    stage: 'normal' | 'high_value';
    decision: 'approve' | 'decline';
    idempotency_key?: string;
  }) =>
    request<{ status: string; conversation_status: string; order?: OrderDetail; total_paise?: number }>(
      '/api/chat/confirm',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  async streamChat(
    body: {
      conversation_id: string;
      message: string;
      idempotency_key?: string;
      preferred_language?: 'auto' | 'en' | 'ta' | 'tanglish' | 'hi' | 'hinglish';
    },
    onEvent: (event: SSEEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const token = tokenStorage.getAccess();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (token) headers.Authorization = `Bearer ${token}`;

    let resp = await fetch(`${API_BASE}/api/chat/stream`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
      signal,
    });

    if (resp.status === 401 && tokenStorage.getRefresh()) {
      const refreshed = await tryRefreshToken();
      if (refreshed) {
        const nextToken = tokenStorage.getAccess();
        if (nextToken) headers.Authorization = `Bearer ${nextToken}`;
        resp = await fetch(`${API_BASE}/api/chat/stream`, {
          method: 'POST',
          headers,
          body: JSON.stringify(body),
          signal,
        });
      }
    }

    if (!resp.ok || !resp.body) {
      throw new ApiError('STREAM_ERROR', `Chat stream failed (${resp.status})`, resp.status);
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const { events, remainder } = parseSSEBuffer(buffer);
      buffer = remainder;
      for (const ev of events) {
        onEvent(ev);
      }
    }
    if (buffer.trim()) {
      const { events } = parseSSEBuffer(buffer + '\n\n');
      for (const ev of events) {
        onEvent(ev);
      }
    }
  },

  async streamOrderEvents(
    orderId: string,
    options: {
      lastEventId?: string | null;
      onEvent: (event: SSEEvent) => void;
      onOpen?: () => void;
      signal?: AbortSignal;
    },
  ): Promise<void> {
    const token = tokenStorage.getAccess();
    const headers: Record<string, string> = { Accept: 'text/event-stream' };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (options.lastEventId) headers['Last-Event-ID'] = options.lastEventId;

    const url = `${API_BASE}/api/orders/${encodeURIComponent(orderId)}/events`;
    let resp = await fetch(url, { method: 'GET', headers, signal: options.signal });

    if (resp.status === 401 && tokenStorage.getRefresh()) {
      const refreshed = await tryRefreshToken();
      if (refreshed) {
        const nextToken = tokenStorage.getAccess();
        if (nextToken) headers.Authorization = `Bearer ${nextToken}`;
        resp = await fetch(url, { method: 'GET', headers, signal: options.signal });
      }
    }

    if (!resp.ok || !resp.body) {
      throw new ApiError('ORDER_STREAM_ERROR', `Tracking stream failed (${resp.status})`, resp.status);
    }

    options.onOpen?.();

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const { events, remainder } = parseSSEBuffer(buffer);
      buffer = remainder;
      for (const ev of events) {
        options.onEvent(ev);
      }
    }
    if (buffer.trim()) {
      const { events } = parseSSEBuffer(buffer + '\n\n');
      for (const ev of events) {
        options.onEvent(ev);
      }
    }
  },

  // Context (Time of day IST + optional city weather)
  getContextRecommendations: (city?: string) => {
    const qs = city ? `?city=${encodeURIComponent(city)}` : '';
    return request<{
      city: string;
      timezone: string;
      current_time_ist: string;
      meal: { period: string; label: string; suggested_cuisines: string[]; prompt_hint: string };
      weather: {
        available: boolean;
        source: string;
        temperature_c?: number | null;
        condition?: string;
        cached?: boolean;
        freshness_note?: string;
        reason?: string;
      };
      chips: { id: string; label: string; prompt: string; source: string }[];
      safe_restaurant_count: number;
    }>(`/api/context/recommendations${qs}`);
  },

  // Collaborative Group Ordering (REST-only; preserves mandatory 8-tool MCP contract)
  createGroup: (body: { title: string; city?: string; shared_budget_inr?: number }) =>
    request<Record<string, unknown>>('/api/groups', { method: 'POST', body: JSON.stringify(body) }),
  listGroups: () => request<Record<string, unknown>[]>('/api/groups'),
  getGroup: (groupId: string) =>
    request<Record<string, unknown>>(`/api/groups/${encodeURIComponent(groupId)}`),
  joinGroup: (invite_code: string) =>
    request<Record<string, unknown>>('/api/groups/join', {
      method: 'POST',
      body: JSON.stringify({ invite_code }),
    }),
  leaveGroup: (groupId: string) =>
    request<Record<string, unknown>>(`/api/groups/${encodeURIComponent(groupId)}/leave`, {
      method: 'POST',
    }),
  rotateGroupInvite: (groupId: string) =>
    request<{ group_id: string; invite_code: string; invite_expires_at: string }>(
      `/api/groups/${encodeURIComponent(groupId)}/invite`,
      { method: 'POST' },
    ),
  addGroupItem: (groupId: string, body: { dish_id: string; quantity?: number; is_shared?: boolean }) =>
    request<Record<string, unknown>>(`/api/groups/${encodeURIComponent(groupId)}/items`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  removeGroupItem: (groupId: string, itemId: string) =>
    request<Record<string, unknown>>(
      `/api/groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(itemId)}`,
      { method: 'DELETE' },
    ),
  updateGroupBudget: (groupId: string, shared_budget_inr: number | null) =>
    request<Record<string, unknown>>(`/api/groups/${encodeURIComponent(groupId)}/budget`, {
      method: 'PATCH',
      body: JSON.stringify({ shared_budget_inr }),
    }),
  previewGroupCheckout: (groupId: string, delivery_address: string) =>
    request<{
      group_id: string;
      confirmation_id: string;
      high_value_challenge: string | null;
      requires_high_value_confirm: boolean;
      cart_version: number;
      expires_at: string;
      delivery_address: string;
      total_paise: number;
      total_rupees: string;
    }>(`/api/groups/${encodeURIComponent(groupId)}/preview`, {
      method: 'POST',
      body: JSON.stringify({ delivery_address }),
    }),
  confirmGroupHighValue: (groupId: string, confirmation_id: string, high_value_challenge: string) =>
    request<{ group_id: string; high_value_confirmed: boolean }>(
      `/api/groups/${encodeURIComponent(groupId)}/confirm-high-value`,
      {
        method: 'POST',
        body: JSON.stringify({ confirmation_id, high_value_challenge }),
      },
    ),
  placeGroupCheckout: (groupId: string, confirmation_id: string) =>
    request<{
      group_id: string;
      order_id: string;
      order_number: string;
      status: string;
      total_paise: number;
      eta_minutes: number;
    }>(`/api/groups/${encodeURIComponent(groupId)}/place`, {
      method: 'POST',
      body: JSON.stringify({ confirmation_id }),
    }),
};
