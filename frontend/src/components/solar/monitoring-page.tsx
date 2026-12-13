import {
  RefreshCw,
  Activity,
  Cpu,
  Timer,
  TriangleAlert,
  Gauge,
  MemoryStick,
  Server,
} from "lucide-react";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from "recharts";
import { Button } from "@/components/ui/button";
import { bytes, useMonitoring, useMonitoringMl } from "@/lib/solar/dashboard";
import { useWorkspace } from "./workspace";
import { Badge, EmptyState, MetricCard, PageIntro, SectionHeading } from "./common";
export function MonitoringPage() {
  const { healthState: health, checkHealth, preferences } = useWorkspace();
  const { data, error, isPending, isFetching, refetch } = useMonitoring();
  const ml = useMonitoringMl();
  const requests = data?.requests;
  const hardware = data?.hardware;
  const recent =
    requests?.recent.map((request, index) => ({
      ...request,
      index,
      time: new Date(request.at).toLocaleTimeString(),
    })) || [];
  return (
    <>
      <PageIntro
        eyebrow="HEALTH & OBSERVABILITY"
        title="System Monitoring"
        description="API health, measured request traffic, and available hardware telemetry."
        action={
          <Button
            variant="outline"
            disabled={isFetching || health.state === "checking"}
            onClick={() => {
              void checkHealth();
              void refetch();
            }}
          >
            <RefreshCw className={isFetching || health.state === "checking" ? "spinner" : ""} />
            Refresh monitoring
          </Button>
        }
      />
      <div className="notice">
        <Server size={16} />
        <span>
          FastAPI endpoint: <strong>{preferences.apiUrl}/health</strong>
          <br />
          Last successful health check:{" "}
          {health.lastSuccess
            ? new Date(health.lastSuccess).toLocaleString()
            : "No successful check yet"}
          <br />
          Telemetry refreshes every 15 seconds. Counters cover this API process since startup and
          include health and dashboard requests.
        </span>
      </div>
      <div className="monitoring-stats">
        <MetricCard
          title="API Status"
          value={
            health.state === "online"
              ? "Online"
              : health.state === "checking"
                ? "Checking"
                : health.reachable
                  ? "Reachable"
                  : "Offline"
          }
          detail="GET /health"
          icon={Activity}
          tone={health.state === "online" ? "green" : "amber"}
        />
        <MetricCard
          title="Model Loading"
          value={
            health.state === "online" || health.reachable
              ? health.models
                ? "Loaded"
                : "Unavailable"
              : "Not verified"
          }
          detail="Reported by the inference service"
          icon={Cpu}
        />
        <MetricCard
          title="Health Latency"
          value={health.latency === null ? "Unavailable" : `${health.latency} ms`}
          detail="Browser round trip for the latest health check"
          icon={Timer}
        />
        <MetricCard
          title="API Request Errors"
          value={requests?.errors ?? "Unavailable"}
          detail="HTTP errors since API process startup"
          icon={TriangleAlert}
          tone="amber"
        />
      </div>
      {health.error && (
        <div role="alert" className="error-banner">
          {health.error}
        </div>
      )}
      {error && (
        <div role="alert" className="error-banner">
          {error.message}
          {data && " Last retrieved telemetry remains visible; it may be stale."}
        </div>
      )}
      {isPending && (
        <p role="status" className="text-note">
          Loading API telemetry…
        </p>
      )}
      {data && (
        <>
          <SectionHeading
            title="Request telemetry"
            subtitle={`API process uptime: ${(data.uptime_seconds / 60).toFixed(1)} minutes · Collected: ${new Date(data.generated_at).toLocaleString()}`}
          />
          <div className="monitoring-stats">
            <MetricCard
              title="Total Requests"
              value={requests?.total ?? 0}
              detail="Completed requests in this process"
              icon={Activity}
            />
            <MetricCard
              title="Mean API Latency"
              value={
                requests?.average_latency_ms == null
                  ? "Unavailable"
                  : `${requests.average_latency_ms.toFixed(1)} ms`
              }
              detail="Server processing time for completed requests"
              icon={Timer}
            />
            <MetricCard
              title="Request Success Rate"
              value={
                requests?.uptime_availability_percent == null
                  ? "Unavailable"
                  : `${requests.uptime_availability_percent.toFixed(2)}%`
              }
              detail="HTTP success rate; external uptime is not measured"
              icon={Gauge}
            />
            <MetricCard
              title="Requests / Minute"
              value={requests?.requests_per_minute.toFixed(1) ?? "Unavailable"}
              detail="Measured by the API request collector"
              icon={Activity}
            />
          </div>
          <div className="chart-frame mb-6">
            {recent.length ? (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={recent} margin={{ top: 20, right: 20, bottom: 0, left: 5 }}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="time" tickLine={false} axisLine={false} />
                  <YAxis unit=" ms" tickLine={false} axisLine={false} />
                  <Tooltip formatter={(value) => `${Number(value).toFixed(1)} ms`} />
                  <Line
                    name="Server processing time"
                    dataKey="duration_ms"
                    stroke="var(--primary)"
                    dot={false}
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            ) : (
              <EmptyState
                icon={Activity}
                title="No completed requests recorded"
                description="Request latency appears as the API receives traffic."
              />
            )}
          </div>
          <div className="table-wrap mb-6">
            <table className="data-table">
              <thead>
                <tr>
                  <th>ENDPOINT</th>
                  <th>REQUESTS</th>
                  <th>ERRORS</th>
                  <th>MEAN SERVER LATENCY</th>
                </tr>
              </thead>
              <tbody>
                {requests?.endpoints.map((endpoint) => (
                  <tr key={`${endpoint.method}-${endpoint.path}`}>
                    <td>
                      {endpoint.method} {endpoint.path}
                    </td>
                    <td>{endpoint.total}</td>
                    <td>{endpoint.errors}</td>
                    <td>{endpoint.average_latency_ms.toFixed(1)} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-note mb-6">
            Inference requests: {requests?.inference_requests} · Inference errors:{" "}
            {requests?.inference_errors} · Server errors (5xx): {requests?.server_errors}. Failed
            browser connections cannot be counted by the server.
          </p>
        </>
      )}
      <SectionHeading
        title="Infrastructure telemetry"
        subtitle="Read from the backend host when reliable collectors are available"
      />
      <div className="integration-grid">
        <article className="metadata-card">
          <div className="integration-head">
            <Cpu size={22} />
            <Badge tone={hardware?.cpu_percent == null ? "muted" : "green"}>
              {hardware?.cpu_percent == null ? "Unavailable" : "Available"}
            </Badge>
          </div>
          <h3>CPU usage</h3>
          <p>
            {hardware?.cpu_percent == null
              ? "CPU usage is not available."
              : `${hardware.cpu_percent.toFixed(1)}% host CPU usage`}
          </p>
        </article>
        <article className="metadata-card">
          <div className="integration-head">
            <MemoryStick size={22} />
            <Badge tone={hardware?.ram ? "green" : "muted"}>
              {hardware?.ram ? "Available" : "Unavailable"}
            </Badge>
          </div>
          <h3>Memory usage</h3>
          <p>
            {hardware?.ram
              ? `${bytes(hardware.ram.used_bytes)} / ${bytes(hardware.ram.total_bytes)} · ${hardware.ram.percent.toFixed(1)}%`
              : "Host memory usage is not available."}
          </p>
        </article>
        {hardware?.gpus.length ? (
          hardware.gpus.map((gpu, index) => (
            <article className="metadata-card" key={`${gpu.name}-${index}`}>
              <div className="integration-head">
                <Gauge size={22} />
                <Badge tone="green">Available</Badge>
              </div>
              <h3>{gpu.name}</h3>
              <p>
                Memory: {bytes(gpu.memory_used_bytes)} / {bytes(gpu.memory_total_bytes)}
                <br />
                GPU utilization:{" "}
                {gpu.utilization_percent === null
                  ? "Unavailable"
                  : `${gpu.utilization_percent.toFixed(1)}%`}
              </p>
            </article>
          ))
        ) : (
          <article className="metadata-card">
            <div className="integration-head">
              <Gauge size={22} />
              <Badge>Unavailable</Badge>
            </div>
            <h3>GPU telemetry</h3>
            <p>No readable GPU collector was returned by the API.</p>
          </article>
        )}
      </div>
      {hardware?.explanation && (
        <div className="notice mt-6">
          <Server size={16} />
          <span>{hardware.explanation}</span>
        </div>
      )}
      <MlMonitoring ml={ml.data} error={ml.error} />
    </>
  );
}
function MlMonitoring({
  ml,
  error,
}: {
  ml: ReturnType<typeof useMonitoringMl>["data"];
  error: Error | null;
}) {
  return (
    <section aria-label="Model monitoring stack">
      <SectionHeading
        title="Monitoring stack and model monitoring"
        subtitle="Prometheus, Alertmanager and Grafana status, drift, supervised quality and active alerts"
      />
      {error && (
        <div role="alert" className="error-banner">
          {error.message}
        </div>
      )}
      {ml && (
        <>
          <div className="integration-grid">
            {Object.entries(ml.services).map(([name, service]) => (
              <article className="metadata-card" key={name}>
                <div className="integration-head">
                  <Server size={22} />
                  <Badge tone={service.status === "available" ? "green" : "amber"}>
                    {service.status === "available" ? "Available" : "Stopped / unreachable"}
                  </Badge>
                </div>
                <h3>{name}</h3>
                <p>{service.url}</p>
              </article>
            ))}
          </div>
          <p className="text-note">
            Dashboards:{" "}
            {ml.dashboards.map((dashboard, index) => (
              <span key={dashboard.url}>
                {index > 0 && " · "}
                <a href={dashboard.url} target="_blank" rel="noreferrer">
                  {dashboard.title}
                </a>
              </span>
            ))}
            . Data origin of this view: {ml.origin}.
          </p>
          <h3>Active alerts</h3>
          {ml.alerts.status !== "available" ? (
            <p className="text-note">{ml.alerts.explanation}</p>
          ) : ml.alerts.active.length === 0 ? (
            <p className="text-note">No active alert.</p>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>ALERT</th>
                    <th>SEVERITY</th>
                    <th>SCOPE</th>
                    <th>SINCE</th>
                    <th>SUMMARY</th>
                  </tr>
                </thead>
                <tbody>
                  {ml.alerts.active.map((alert) => (
                    <tr key={`${alert.name}-${alert.scope}-${alert.since}`}>
                      <td>{alert.name}</td>
                      <td>{alert.severity ?? "—"}</td>
                      <td>{alert.scope === "test" ? "test (validation)" : alert.scope}</td>
                      <td>{alert.since ? new Date(alert.since).toLocaleString() : "—"}</td>
                      <td>{alert.summary ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <h3>Inference counters</h3>
          <p className="text-note">
            {Object.keys(ml.inference.models).length === 0
              ? "No prediction handled since the API process started."
              : Object.entries(ml.inference.models)
                  .map(([model, count]) => `${model}: ${count.ok} ok, ${count.error} failed`)
                  .join(" · ")}{" "}
            (since {ml.inference.since}). Predictions in the persistent log:{" "}
            {Object.entries(ml.predictions_logged)
              .map(([task, count]) => `${task} ${count}`)
              .join(", ") || "none"}
            .
          </p>
          <h3>Drift (data = inputs, prediction = outputs)</h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>DOMAIN</th>
                  <th>REFERENCE</th>
                  <th>DATA DRIFT</th>
                  <th>PREDICTION DRIFT</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(ml.drift).map(([domain, row]) => (
                  <tr key={domain}>
                    <td>{domain}</td>
                    <td>{row.reference_version ?? "missing"}</td>
                    <td>
                      {row.data.state}
                      {row.data.pending !== undefined && ` (${row.data.pending} pending)`}
                    </td>
                    <td>
                      {row.prediction.state}
                      {row.prediction.pending !== undefined &&
                        ` (${row.prediction.pending} pending)`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h3>Supervised model quality</h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>MODEL</th>
                  <th>STATE</th>
                  <th>LABELLED SAMPLES</th>
                  <th>METRICS</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(ml.quality).map(([model, row]) => (
                  <tr key={model}>
                    <td>{model}</td>
                    <td>{row.state}</td>
                    <td>{row.n_labeled}</td>
                    <td>
                      {row.metrics
                        ? Object.entries(row.metrics)
                            .filter(([, value]) => typeof value === "number")
                            .map(([name, value]) => `${name} ${Number(value).toFixed(3)}`)
                            .join(" · ")
                        : "Unavailable (no real ground truth)"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-note">
            Quality is computed only from real ground-truth labels; the mean confidence of
            predictions is never shown as accuracy. Drift is not proof of concept drift.
          </p>
        </>
      )}
    </section>
  );
}
