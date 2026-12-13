import { ThemeProvider } from '@mui/material/styles';
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DashboardLayout } from '../components/DashboardLayout.tsx';
import { theme } from '../theme/theme.ts';
import { OrdersPage } from './OrdersPage.tsx';

function mockOrdersApi() {
  return vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
    const url = String(input);
    if (url.startsWith('/api/health')) {
      return Promise.resolve(
        new Response(JSON.stringify({ status: 'ok' }), { status: 200 }),
      );
    }
    if (url.startsWith('/api/telemetry/orders')) {
      const parsed = new URL(url, 'http://localhost');
      const limit = Number(parsed.searchParams.get('limit') ?? '20');
      const offset = Number(parsed.searchParams.get('offset') ?? '0');
      const financialStatus = parsed.searchParams.get('financialStatus');
      const includeTest = parsed.searchParams.get('includeTest') !== 'false';

      return Promise.resolve(
        new Response(
          JSON.stringify({
            limit,
            offset,
            financialStatus,
            includeTest,
            total: 45,
            items: [
              {
                shopifyOrderId: offset === 0 ? '1001' : '1021',
                orderName: offset === 0 ? '#1001' : '#1021',
                currency: 'USD',
                grossTotalAmount: '150.00',
                currentTotalAmount: '150.00',
                paidAmount: '150.00',
                refundedAmount: '0.00',
                netRevenueAmount: '150.00',
                financialStatus: financialStatus || 'PAID',
                fulfillmentStatus: 'FULFILLED',
                cancelledAt: null,
                isTest: false,
                shopifyCreatedAt: '2026-12-10T10:00:00.000Z',
                shopifyUpdatedAt: '2026-12-10T10:05:00.000Z',
              },
            ],
          }),
          { status: 200 },
        ),
      );
    }
    return Promise.resolve(new Response('{}', { status: 404 }));
  });
}

function renderOrdersRoute() {
  return render(
    <ThemeProvider theme={theme}>
      <MemoryRouter initialEntries={['/orders']}>
        <Routes>
          <Route element={<DashboardLayout />}>
            <Route path="orders" element={<OrdersPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

describe('OrdersPage', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('loads paginated orders and navigates pages', async () => {
    const fetchMock = mockOrdersApi();
    renderOrdersRoute();

    expect(await screen.findByText('#1001')).toBeInTheDocument();
    expect(screen.getByText('PAID')).toBeInTheDocument();
    expect(screen.getByText('FULFILLED')).toBeInTheDocument();
    expect(screen.getAllByText('$150.00').length).toBeGreaterThan(0);

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/telemetry/orders?limit=25&offset=0&includeTest=true',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(screen.getByLabelText('Rows per page:')).toHaveTextContent('25');

    fireEvent.click(screen.getByRole('button', { name: 'Go to next page' }));
    expect(await screen.findByText('#1021')).toBeInTheDocument();

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/telemetry/orders?limit=25&offset=25&includeTest=true',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it('filters by financial status and resets pagination to offset 0', async () => {
    const fetchMock = mockOrdersApi();
    renderOrdersRoute();

    expect(await screen.findByText('#1001')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Go to next page' }));
    expect(await screen.findByText('#1021')).toBeInTheDocument();

    const statusSelect = screen.getByRole('combobox', {
      name: 'Financial Status',
    });
    fireEvent.mouseDown(statusSelect);
    const listbox = await screen.findByRole('listbox');
    fireEvent.click(within(listbox).getByRole('option', { name: 'REFUNDED' }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/telemetry/orders?limit=25&offset=0&financialStatus=REFUNDED&includeTest=true',
        expect.objectContaining({ signal: expect.any(AbortSignal) }),
      );
    });

    fireEvent.mouseDown(
      screen.getByRole('combobox', { name: 'Financial Status' }),
    );
    const allListbox = await screen.findByRole('listbox');
    fireEvent.click(within(allListbox).getByRole('option', { name: 'All' }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenLastCalledWith(
        '/api/telemetry/orders?limit=25&offset=0&includeTest=true',
        expect.objectContaining({ signal: expect.any(AbortSignal) }),
      );
    });
  });

  it('updates limit and resets offset when changing rows per page', async () => {
    const fetchMock = mockOrdersApi();
    renderOrdersRoute();

    expect(await screen.findByText('#1001')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Go to next page' }));
    expect(await screen.findByText('#1021')).toBeInTheDocument();

    const rowsSelect = screen.getByLabelText('Rows per page:');
    fireEvent.mouseDown(rowsSelect);
    const listbox = await screen.findByRole('listbox');
    fireEvent.click(within(listbox).getByRole('option', { name: '50' }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/telemetry/orders?limit=50&offset=0&includeTest=true',
        expect.objectContaining({ signal: expect.any(AbortSignal) }),
      );
    });
  });

  it('reacts to Refresh button', async () => {
    const fetchMock = mockOrdersApi();
    renderOrdersRoute();

    expect(await screen.findByText('#1001')).toBeInTheDocument();

    const callCountBeforeRefresh = fetchMock.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: 'Refresh telemetry' }));

    await waitFor(() => {
      expect(fetchMock.mock.calls.length).toBeGreaterThan(
        callCountBeforeRefresh,
      );
    });
  });

  it('renders test/cancelled/unfulfilled indicators and empty state', async () => {
    let returnEmpty = false;
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.startsWith('/api/health')) {
        return Promise.resolve(
          new Response(JSON.stringify({ status: 'ok' }), { status: 200 }),
        );
      }
      if (returnEmpty) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              limit: 20,
              offset: 0,
              financialStatus: null,
              includeTest: true,
              total: 0,
              items: [],
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            limit: 20,
            offset: 0,
            financialStatus: null,
            includeTest: true,
            total: 1,
            items: [
              {
                shopifyOrderId: '2001',
                orderName: '#2001',
                currency: 'USD',
                grossTotalAmount: '80.00',
                currentTotalAmount: '0.00',
                paidAmount: '80.00',
                refundedAmount: '80.00',
                netRevenueAmount: '0.00',
                financialStatus: 'REFUNDED',
                fulfillmentStatus: null,
                cancelledAt: '2026-12-10T11:00:00.000Z',
                isTest: true,
                shopifyCreatedAt: '2026-12-10T10:00:00.000Z',
                shopifyUpdatedAt: '2026-12-10T11:00:00.000Z',
              },
            ],
          }),
          { status: 200 },
        ),
      );
    });

    renderOrdersRoute();

    expect(await screen.findByText('#2001')).toBeInTheDocument();
    expect(screen.getByText('Test')).toBeInTheDocument();
    expect(screen.getByText('Cancelled')).toBeInTheDocument();
    expect(screen.getByText('UNFULFILLED')).toBeInTheDocument();

    returnEmpty = true;
    fireEvent.click(screen.getByRole('button', { name: 'Refresh telemetry' }));
    expect(
      await screen.findByText('No orders match the current filters.'),
    ).toBeInTheDocument();
  });

  it('displays an error alert when the orders request fails', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.startsWith('/api/health')) {
        return Promise.resolve(
          new Response(JSON.stringify({ status: 'ok' }), { status: 200 }),
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({ message: 'Orders service unavailable' }),
          {
            status: 500,
          },
        ),
      );
    });

    renderOrdersRoute();

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Orders service unavailable',
      );
    });
  });

  it('omits empty Customer column and normalizes lowercase/partial status chips', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.startsWith('/api/health')) {
        return Promise.resolve(
          new Response(JSON.stringify({ status: 'ok' }), { status: 200 }),
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            limit: 25,
            offset: 0,
            financialStatus: null,
            includeTest: true,
            total: 2,
            items: [
              {
                shopifyOrderId: '3001',
                orderName: '#3001',
                currency: 'USD',
                grossTotalAmount: '50.00',
                currentTotalAmount: '50.00',
                paidAmount: '50.00',
                refundedAmount: '0.00',
                netRevenueAmount: '50.00',
                financialStatus: 'paid',
                fulfillmentStatus: 'fulfilled',
                cancelledAt: null,
                isTest: false,
                shopifyCreatedAt: '2026-12-10T10:00:00.000Z',
                shopifyUpdatedAt: '2026-12-10T10:05:00.000Z',
              },
              {
                shopifyOrderId: '3002',
                orderName: '#3002',
                currency: 'USD',
                grossTotalAmount: '75.00',
                currentTotalAmount: '75.00',
                paidAmount: '75.00',
                refundedAmount: '0.00',
                netRevenueAmount: '75.00',
                financialStatus: 'PAID',
                fulfillmentStatus: 'PARTIALLY_FULFILLED',
                cancelledAt: null,
                isTest: false,
                shopifyCreatedAt: '2026-12-10T11:00:00.000Z',
                shopifyUpdatedAt: '2026-12-10T11:05:00.000Z',
              },
            ],
          }),
          { status: 200 },
        ),
      );
    });

    renderOrdersRoute();

    expect(await screen.findByText('#3001')).toBeInTheDocument();
    expect(
      screen.queryByRole('columnheader', { name: 'Customer' }),
    ).not.toBeInTheDocument();

    const paidChips = screen.getAllByText('PAID');
    expect(paidChips).toHaveLength(2);
    expect(paidChips[0].closest('.MuiChip-root')).toHaveClass(
      'MuiChip-colorSuccess',
    );

    const fulfilledChip = screen
      .getByText('FULFILLED')
      .closest('.MuiChip-root');
    expect(fulfilledChip).toHaveClass('MuiChip-colorSuccess');

    const partialChip = screen
      .getByText('PARTIALLY_FULFILLED')
      .closest('.MuiChip-root');
    expect(partialChip).toHaveClass('MuiChip-colorWarning');
  });
});
