# Frontend Dashboard

React (Vite, TypeScript, Tailwind CSS, Material UI) single-page dashboard displaying daily revenue, order feeds, low-stock alerts, and webhook pipeline health.

## Structure

```text
frontend/
├── src/
│   ├── api/         # Telemetry API client
│   ├── components/  # Shared layout and dashboard widgets
│   ├── pages/       # Overview, Orders, and Low Stock pages
│   ├── theme/       # Material UI theme configuration
│   └── utils/       # Formatting helpers
└── test/
    └── integration/
```

See [Local Setup](../docs/local-setup.md#3-frontend-dashboard-frontend) for running and testing locally.
