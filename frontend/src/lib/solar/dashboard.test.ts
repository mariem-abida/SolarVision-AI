import { afterEach, describe, expect, it, vi } from "vitest";
import {
  dashboardSchema,
  monitoringMlSchema,
  monitoringSchema,
  percentage,
  readDashboard,
} from "./dashboard";
const emptyDashboard = {
  generated_at: "2026-11-14T12:00:00+00:00",
  evaluations: [],
  datasets: [],
  mlops: {
    dvc: {
      status: "not_configured",
      tracked_datasets: 0,
      remote_configured: false,
      explanation: "Not configured",
    },
    mlflow: {
      status: "not_configured",
      source: "mlflow.db",
      experiments: [],
      runs: [],
      registry: [],
      explanation: "Not configured",
    },
    checkpoints: [],
    training_runs: [],
    ci: { configured: false, source: ".github/workflows/ci.yml", explanation: "Not configured" },
  },
};
afterEach(() => vi.unstubAllGlobals());
describe("Read-only dashboard API", () => {
  it("uses the saved API base and accepts explicit unavailable metadata", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValue(new Response(JSON.stringify(emptyDashboard), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    const result = await readDashboard("http://localhost:8000///", "/dashboard", dashboardSchema);
    expect(fetch).toHaveBeenCalledWith(
      "http://localhost:8000/dashboard",
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(result.mlops.mlflow.status).toBe("not_configured");
    expect(result.evaluations).toEqual([]);
  });
  it("keeps the Prefect section optional and explicit when the orchestrator is unavailable", () => {
    expect(dashboardSchema.parse(emptyDashboard).mlops.prefect).toBeUndefined();
    const withPrefect = dashboardSchema.parse({
      ...emptyDashboard,
      mlops: {
        ...emptyDashboard.mlops,
        prefect: {
          status: "unavailable",
          api_url: "http://127.0.0.1:4200/api",
          ui_url: "http://127.0.0.1:4200",
          explanation: "Prefect server unreachable",
          runs: [],
        },
      },
    });
    expect(withPrefect.mlops.prefect?.status).toBe("unavailable");
    const available = dashboardSchema.parse({
      ...emptyDashboard,
      mlops: {
        ...emptyDashboard.mlops,
        prefect: {
          status: "available",
          api_url: "http://127.0.0.1:4200/api",
          ui_url: "http://127.0.0.1:4200",
          explanation: "ok",
          runs: [
            {
              id: "r1",
              name: "run-1",
              flow: "solarvision-ml-pipeline",
              state: "Completed",
              state_type: "COMPLETED",
              start_time: null,
              duration_seconds: 12.5,
              url: "http://127.0.0.1:4200/runs/r1",
            },
          ],
        },
      },
    });
    expect(available.mlops.prefect?.runs[0]?.state).toBe("Completed");
  });
  it("accepts explicit CI/CD and continuous-training records and their unavailable form", () => {
    const parsed = dashboardSchema.parse({
      ...emptyDashboard,
      mlops: {
        ...emptyDashboard.mlops,
        delivery: {
          status: "available",
          explanation: "Local records",
          ci: {
            status: "passed",
            version: "abc-wip1",
            finished: "2026-12-13T12:00:00",
            stages: [{ name: "backend", ok: true, seconds: 3 }],
          },
          image: { version: "abc-wip1", pushed: false, built_at: null, ids: { api: "sha256:1" } },
          deployments: [
            {
              env: "staging",
              namespace: "solarvision-staging",
              version: "abc-wip1",
              status: "deployed",
              at: null,
            },
          ],
        },
        continuous_training: {
          status: "available",
          explanation: "ledger",
          events: [
            {
              event_id: "e1",
              received_at: 1,
              trigger: "drift_signal",
              model: "resnet18",
              profile: "smoke",
              source: "phase8-test-signal",
              synthetic: 1,
              reason: "test",
              status: "completed",
              outcome: "candidate_rejected_by_policy",
              run_id: null,
            },
          ],
          registry: [
            {
              model: "m",
              champion: 1,
              versions: [
                { version: 1, status: "READY", eligible: null, run_kind: null, champion: true },
              ],
            },
          ],
        },
      },
    });
    expect(parsed.mlops.delivery?.deployments?.[0]?.status).toBe("deployed");
    expect(parsed.mlops.continuous_training?.events?.[0]?.synthetic).toBe(1);
    const unavailable = dashboardSchema.parse({
      ...emptyDashboard,
      mlops: {
        ...emptyDashboard.mlops,
        delivery: { status: "unavailable", explanation: "none" },
        continuous_training: { status: "unavailable", explanation: "none" },
      },
    });
    expect(unavailable.mlops.delivery?.status).toBe("unavailable");
  });
  it("rejects a malformed response instead of displaying made-up fallback values", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response(JSON.stringify({ generated_at: "today" }), { status: 200 }),
        ),
    );
    await expect(
      readDashboard("http://localhost:8000", "/dashboard", dashboardSchema),
    ).rejects.toThrow("does not match");
  });
  it("reports HTTP errors from an API without dashboard endpoints", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 404 })));
    await expect(
      readDashboard("http://localhost:8000", "/dashboard", dashboardSchema),
    ).rejects.toThrow("HTTP 404");
  });
  it("reports network failures without using cached demo metadata", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(
      readDashboard("http://localhost:8000", "/dashboard", dashboardSchema),
    ).rejects.toThrow("Cannot reach");
  });
  it("accepts unavailable hardware and distinguishes request success from external uptime", () => {
    const parsed = monitoringSchema.parse({
      generated_at: "2026-11-14T12:00:00+00:00",
      uptime_seconds: 1,
      requests: {
        total: 0,
        errors: 0,
        server_errors: 0,
        inference_requests: 0,
        inference_errors: 0,
        average_latency_ms: null,
        uptime_availability_percent: null,
        requests_per_minute: 0,
        endpoints: [],
        recent: [],
      },
      hardware: { cpu_percent: null, ram: null, gpus: [], explanation: "Collector unavailable" },
    });
    expect(parsed.requests.uptime_availability_percent).toBeNull();
    expect(parsed.hardware.gpus).toEqual([]);
  });
  it("keeps absent evaluation scores unavailable and displays ratio metrics as percentages", () => {
    expect(percentage(undefined)).toBe("Unavailable");
    expect(percentage(0)).toBe("0.00%");
    expect(percentage(0.9)).toBe("90.00%");
  });
  it("shows stopped monitoring services, absent ground truth and test-scope alerts explicitly", () => {
    const parsed = monitoringMlSchema.parse({
      generated_at: "2026-12-13T12:00:00+00:00",
      origin: "production",
      services: {
        prometheus: { status: "unavailable", url: "http://127.0.0.1:9090" },
        grafana: { status: "available", url: "http://127.0.0.1:3000" },
      },
      alerts: {
        status: "available",
        active: [
          {
            name: "SolarVisionApiDown",
            severity: "critical",
            scope: "test",
            since: null,
            summary: "SolarVision API is unreachable",
          },
        ],
      },
      inference: { status: "available", since: "API process start", models: {} },
      predictions_logged: {},
      drift: {
        classify: {
          reference_version: "4460637c96c3",
          data: { state: "insufficient_data", pending: 3 },
          prediction: { state: "insufficient_data", pending: 3 },
        },
      },
      quality: {
        resnet18: {
          state: "unavailable_no_ground_truth",
          n_labeled: 0,
          metrics: null,
        },
      },
      dashboards: [{ title: "Model Monitoring", url: "http://127.0.0.1:3000/d/sv-model" }],
      continuous_training: {
        real_events: [],
        counts: { real: 0, test: 5 },
        explanation: "Real events only",
      },
    });
    expect(parsed.services["prometheus"]?.status).toBe("unavailable");
    expect(parsed.alerts.active[0]?.scope).toBe("test");
    expect(parsed.quality["resnet18"]?.metrics).toBeNull();
    expect(parsed.drift["classify"]?.data.state).toBe("insufficient_data");
  });
});
