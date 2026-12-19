# InfraPulse demo gallery

Chromium recordings and screenshots use synthetic services and check history.
The GIFs show the browser interface. The WebP files provide static views for
closer inspection.

| Recording | What to look for |
| --- | --- |
| [Dashboard and sidebar](images/demo-dashboard-sidebar.gif) | Inventory, service status, navigation, and sidebar collapse |
| [Observed incidents and charts](images/demo-incidents-and-charts.gif) | Failure runs, recovery, and the on-demand Charts tab |
| [Automatic filters](images/demo-automatic-filters.gif) | Filter changes applied without submitting a form |
| [Portuguese calendar](images/demo-calendar-pt-br.gif) | Local date selection with pt-BR labels and a 24-hour clock |
| [Mobile navigation](images/demo-mobile-navigation.gif) | Responsive navigation and dashboard layout |

## Static evidence

| Area | Screenshots |
| --- | --- |
| Dashboard | [Desktop](images/dashboard-desktop.webp), [filtered dark theme](images/dashboard-filtered-dark.webp), [mobile](images/dashboard-mobile.webp), [stale snapshot](images/dashboard-stale.webp) |
| Service details | [History](images/history.webp), [charts](images/charts.webp), [synthetic UP](images/monitoring-up.webp), [synthetic DOWN](images/monitoring-down.webp) |
| Incidents | [Desktop](images/incidents-desktop.webp), [truncated start](images/incidents-truncated-dark.webp), [mobile](images/incidents-mobile.webp), [window limit](images/incidents-limit.webp) |
| Platform | [API contract](images/swagger.webp), [Grafana API dashboard](images/grafana.webp), [worker metrics](images/metrics.webp), [Tempo trace](images/traces.webp) |

The date recording demonstrates localization. The repeated-hour and skipped-hour
behaviors are covered by the [browser tests](../frontend/e2e/dashboard.spec.ts).
