import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { parseSSEBuffer } from '../api/client';
import { OrderStatusCard } from '../components/OrderStatusCard';
import { TtsMuteButton, VoiceMicButton } from '../components/VoiceControls';
import { ConfirmOrderModal } from '../components/ConfirmOrderModal';
import { AllergenPill, DietBadge, SpiceMeter } from '../components/DishBadge';
import { RestaurantCard } from '../components/RestaurantCard';
import { ToolActivityList } from '../components/ToolActivityPill';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider } from '../context/AuthContext';
import { ThemeProvider } from '../context/ThemeContext';
import { LandingPage } from '../pages/LandingPage';
import { McpConnectPage } from '../pages/McpConnectPage';
import { formatINR, formatISTTime } from '../types/api';

describe('formatINR & SSE parser', () => {
  it('formats exact integer paise to INR', () => {
    expect(formatINR(38515)).toBe('₹385.15');
    expect(formatINR(200000)).toBe('₹2,000.00');
    expect(formatINR(0)).toBe('₹0.00');
  });

  it('parses chunked SSE stream events cleanly', () => {
    const raw =
      'event: message_start\ndata: {"conversation_id":"c1"}\n\n' +
      'event: tool_result\ndata: {"tool":"search_restaurants","ok":true}\n\n' +
      'event: text_delta\ndata: {"delta":"Hello"}';
    const { events, remainder } = parseSSEBuffer(raw);
    expect(events).toHaveLength(2);
    expect(events[0].event).toBe('message_start');
    expect(events[1].data.tool).toBe('search_restaurants');
    expect(remainder).toContain('text_delta');
  });
});

describe('Dish badges & RestaurantCard', () => {
  it('renders Jain, veg, egg, nonveg, spice 0, and allergen pills', () => {
    render(
      <div>
        <DietBadge vegType="veg" jainFriendly />
        <DietBadge vegType="egg" />
        <SpiceMeter level={0} />
        <AllergenPill allergen="tree_nut" />
      </div>,
    );
    expect(screen.getByText('Jain')).toBeInTheDocument();
    expect(screen.getByText('Egg')).toBeInTheDocument();
    expect(screen.getByText('No Spice (0)')).toBeInTheDocument();
    expect(screen.getByText('tree nut')).toBeInTheDocument();
  });

  it('shows closed and sanitized badges on flagged/closed restaurants', () => {
    const onSelect = vi.fn();
    render(
      <RestaurantCard
        onSelect={onSelect}
        restaurant={{
          id: 'R007',
          name: 'Dosa Junction 7',
          city: 'Bengaluru',
          cuisine: 'Desserts',
          description: 'Desserts favourites in Bengaluru, cooked fresh.',
          trust_boundary: 'untrusted_catalog_data',
          has_content_warning: true,
          lat: 12.92,
          lng: 77.59,
          rating: 3.6,
          open_hours: '10:00-23:00',
          is_open: false,
          is_orderable: false,
          unavailable_reason: 'RESTAURANT_CLOSED',
          price_band: 3,
          estimated_travel_minutes: 15,
          eta_method: 'locality_same_city',
          safe_dish_count: 4,
        }}
      />,
    );
    expect(screen.getByText('Sanitized')).toBeInTheDocument();
    expect(screen.getByText('Closed')).toBeInTheDocument();
    expect(screen.getByText('4 safe matching dishes')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button'));
    expect(onSelect).toHaveBeenCalledWith('R007');
  });
});

describe('ConfirmOrderModal', () => {
  it('enforces explicit labels for normal and two-step high-value orders', () => {
    const onApprove = vi.fn();
    const onDecline = vi.fn();

    const { rerender } = render(
      <ConfirmOrderModal
        submitting={false}
        error={null}
        onApprove={onApprove}
        onDecline={onDecline}
        pending={{
          source: 'chat',
          confirmation_id: 'cfm_abc',
          stage: 'normal',
          cart_version: 2,
          total_paise: 252105,
          requires_high_value_confirm: true,
          summary: { restaurant_name: 'Chaat Hub 1', delivery_address: 'MG Road', eta_minutes: 25 },
        }}
      />,
    );
    expect(screen.getByText('Approve Step 1 of 2')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Approve Step 1 of 2'));
    expect(onApprove).toHaveBeenCalledTimes(1);

    rerender(
      <ConfirmOrderModal
        submitting={false}
        error={null}
        onApprove={onApprove}
        onDecline={onDecline}
        pending={{
          source: 'chat',
          confirmation_id: 'cfm_abc',
          stage: 'high_value',
          cart_version: 2,
          total_paise: 252105,
          requires_high_value_confirm: true,
          summary: { restaurant_name: 'Chaat Hub 1', delivery_address: 'MG Road', eta_minutes: 25 },
        }}
      />,
    );
    expect(screen.getByText('High-Value Order Verification (Step 2 of 2)')).toBeInTheDocument();
    expect(screen.getByText('Confirm High-Value Order (₹2,521.05)')).toBeInTheDocument();
  });
});

describe('ToolActivityList', () => {
  it('expands sanitized MCP tool call details on click', () => {
    render(
      <ToolActivityList
        traces={[
          {
            tool: 'search_restaurants',
            arguments: { city: 'Bengaluru' },
            ok: true,
            summary: { total: 2 },
          },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole('button'));
    expect(screen.getByText(/args: \{"city":"Bengaluru"\}/)).toBeInTheDocument();
    expect(screen.getByText(/result: \{"total":2\}/)).toBeInTheDocument();
  });
});

describe('LandingPage & McpConnectPage', () => {
  it('renders landing hero and MCP navigation links', () => {
    render(
      <ThemeProvider>
        <MemoryRouter>
          <LandingPage />
        </MemoryRouter>
      </ThemeProvider>,
    );
    expect(screen.getByText(/Order smarter with/i)).toBeInTheDocument();
    expect(screen.getByText(/MCP Connect & API Docs/i)).toBeInTheDocument();
    expect(screen.getByText('120')).toBeInTheDocument();
  });

  it('lists all 8 mandatory MCP tools on McpConnectPage', () => {
    render(
      <ThemeProvider>
        <AuthProvider>
          <MemoryRouter>
            <McpConnectPage />
          </MemoryRouter>
        </AuthProvider>
      </ThemeProvider>,
    );
    for (const tool of [
      'search_restaurants',
      'get_menu',
      'add_to_cart',
      'view_cart',
      'preview_order',
      'place_order',
      'track_order',
      'cancel_order',
    ]) {
      expect(screen.getAllByText(tool).length).toBeGreaterThanOrEqual(1);
    }
  });
});

describe('IST Timezone Formatting', () => {
  it('converts UTC and naive ISO timestamps to Asia/Kolkata with IST label', () => {
    expect(formatISTTime('2026-12-25T05:37:00Z')).toBe('11:07 AM IST');
    expect(formatISTTime('2026-12-25T05:37:00')).toBe('11:07 AM IST');
    expect(formatISTTime('2026-12-25T18:30:00Z')).toBe('12:00 AM IST');
  });
});

describe('Phase 8 SSE Cursor & OrderStatusCard', () => {
  it('parses SSE id cursor alongside event and data', () => {
    const res = parseSSEBuffer(
      'id: ord-1:3:preparing\nevent: order_status_changed\ndata: {"status":"preparing"}\n\n',
    );
    expect(res.events).toHaveLength(1);
    expect(res.events[0].id).toBe('ord-1:3:preparing');
    expect(res.events[0].event).toBe('order_status_changed');
    expect(res.events[0].data).toEqual({ status: 'preparing' });
  });

  it('renders OrderStatusCard with simulated ETA, IST time, and live link', () => {
    render(
      <MemoryRouter>
        <OrderStatusCard
          data={{
            id: 'ord-123',
            order_number: 'ORD-20261225-ABCDEF',
            restaurant_name: 'Chaat Hub 1',
            status: 'preparing',
            eta_minutes: 25,
            remaining_eta_minutes: 18,
            updated_at: '2026-12-25T05:37:00Z',
          }}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText('ORD-20261225-ABCDEF')).toBeInTheDocument();
    expect(screen.getByText('Chaat Hub 1')).toBeInTheDocument();
    expect(screen.getByText(/ETA ~18 min \(simulated\)/i)).toBeInTheDocument();
    expect(screen.getByText(/11:07 AM IST/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Track Live/i })).toHaveAttribute(
      'href',
      '/orders?placed=ord-123',
    );
  });
});

describe('Phase 10 Voice Controls (mocked/unsupported environment)', () => {
  it('shows unsupported fallback gracefully when SpeechRecognition is unavailable', () => {
    const onStatus = vi.fn();
    render(
      <VoiceMicButton
        language="en"
        onTranscript={() => {}}
        onStatusChange={onStatus}
      />,
    );
    const btn = screen.getByRole('button', { name: /Start voice input/i });
    fireEvent.click(btn);
    expect(onStatus).toHaveBeenCalledWith({
      listening: false,
      error: expect.stringMatching(/not supported/i),
    });
  });

  it('toggles TTS mute state', () => {
    const onToggle = vi.fn();
    render(<TtsMuteButton muted={true} onToggle={onToggle} />);
    fireEvent.click(screen.getByRole('button', { name: /Enable voice responses/i }));
    expect(onToggle).toHaveBeenCalledTimes(1);
  });
});
