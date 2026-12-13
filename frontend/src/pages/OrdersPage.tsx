import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Chip from '@mui/material/Chip';
import FormControl from '@mui/material/FormControl';
import InputLabel from '@mui/material/InputLabel';
import MenuItem from '@mui/material/MenuItem';
import Select from '@mui/material/Select';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useEffect, useState } from 'react';
import {
  fetchTelemetryOrders,
  type TelemetryOrderItemDto,
} from '../api/telemetry.ts';
import { type AppColumn, AppTable } from '../components/AppTable.tsx';
import { useDashboardFilters } from '../components/dashboardFilters.ts';
import { formatCurrency, formatDateTime } from '../utils/format.ts';

const FINANCIAL_STATUS_OPTIONS = [
  'PAID',
  'PARTIALLY_PAID',
  'PENDING',
  'REFUNDED',
  'PARTIALLY_REFUNDED',
  'VOIDED',
] as const;

function normalizeStatus(status: string): string {
  return status.trim().toUpperCase();
}

function getFinancialStatusColor(
  status: string,
): 'success' | 'warning' | 'error' | 'default' {
  switch (normalizeStatus(status)) {
    case 'PAID':
      return 'success';
    case 'PARTIALLY_PAID':
    case 'PENDING':
      return 'warning';
    case 'REFUNDED':
    case 'PARTIALLY_REFUNDED':
    case 'VOIDED':
      return 'error';
    default:
      return 'default';
  }
}

function getFulfillmentStatusColor(
  status: string | null,
): 'success' | 'warning' | 'default' {
  switch (status ? normalizeStatus(status) : null) {
    case 'FULFILLED':
      return 'success';
    case 'PARTIALLY_FULFILLED':
      return 'warning';
    default:
      return 'default';
  }
}

const ORDER_COLUMNS: AppColumn<TelemetryOrderItemDto>[] = [
  {
    id: 'orderName',
    label: 'Order',
    width: '18%',
    render: (row) => (
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
        <Typography variant="body2" sx={{ fontWeight: 600 }}>
          {row.orderName}
        </Typography>
        {row.isTest && <Chip label="Test" size="small" variant="outlined" />}
        {row.cancelledAt && (
          <Chip
            label="Cancelled"
            size="small"
            color="error"
            variant="outlined"
          />
        )}
      </Stack>
    ),
  },
  {
    id: 'financialStatus',
    label: 'Financial Status',
    width: '20%',
    render: (row) => (
      <Chip
        label={normalizeStatus(row.financialStatus)}
        size="small"
        color={getFinancialStatusColor(row.financialStatus)}
      />
    ),
  },
  {
    id: 'fulfillmentStatus',
    label: 'Fulfillment Status',
    width: '28%',
    render: (row) => {
      const label = row.fulfillmentStatus
        ? normalizeStatus(row.fulfillmentStatus)
        : 'UNFULFILLED';
      return (
        <Chip
          label={label}
          size="small"
          color={getFulfillmentStatusColor(row.fulfillmentStatus)}
        />
      );
    },
  },
  {
    id: 'totalAmount',
    label: 'Total',
    align: 'right',
    width: '14%',
    render: (row) => formatCurrency(row.grossTotalAmount, row.currency),
  },
  {
    id: 'createdAt',
    label: 'Created',
    width: '20%',
    render: (row) => formatDateTime(row.shopifyCreatedAt),
  },
];

/** Paginated orders telemetry page with financial status filtering. */
export function OrdersPage() {
  const { refreshTick } = useDashboardFilters();
  const [financialStatus, setFinancialStatus] = useState<string>('');
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(25);
  const [rows, setRows] = useState<TelemetryOrderItemDto[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);

    fetchTelemetryOrders(
      {
        limit: rowsPerPage,
        offset: page * rowsPerPage,
        financialStatus: financialStatus || null,
        includeTest: true,
      },
      controller.signal,
    )
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        setRows(res.items);
        setTotalCount(res.total);
        setError(null);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        const message =
          err instanceof Error ? err.message : 'Failed to load orders';
        setError(message);
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [financialStatus, page, refreshTick, rowsPerPage]);

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      <Box
        sx={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 2,
        }}
      >
        <Typography variant="h5" component="h1">
          Orders
        </Typography>
        <FormControl size="small" sx={{ minWidth: 200 }}>
          <InputLabel id="financial-status-label">Financial Status</InputLabel>
          <Select
            labelId="financial-status-label"
            label="Financial Status"
            MenuProps={{ transitionDuration: 0 }}
            value={financialStatus}
            onChange={(e) => {
              setFinancialStatus(e.target.value);
              setPage(0);
            }}
          >
            <MenuItem value="">All</MenuItem>
            {FINANCIAL_STATUS_OPTIONS.map((status) => (
              <MenuItem key={status} value={status}>
                {status}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
      </Box>

      {error && <Alert severity="error">{error}</Alert>}

      <AppTable
        columns={ORDER_COLUMNS}
        rows={rows}
        getRowId={(row) => row.shopifyOrderId}
        loading={loading}
        emptyMessage="No orders match the current filters."
        minWidth={900}
        totalCount={totalCount}
        page={page}
        rowsPerPage={rowsPerPage}
        onPageChange={(nextPage) => setPage(nextPage)}
        onRowsPerPageChange={(nextRowsPerPage) => {
          setRowsPerPage(nextRowsPerPage);
          setPage(0);
        }}
      />
    </Box>
  );
}
