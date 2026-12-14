import {
  FlaskConical,
  GitBranch,
  Boxes,
  Workflow,
  FileBox,
  Rocket,
  CircleDot,
  Info,
} from "lucide-react";
import { bytes, statusLabel, useDashboard } from "@/lib/solar/dashboard";
import { useWorkspace } from "./workspace";
import { Badge, EmptyState, PageIntro, SectionHeading } from "./common";
import { MetadataProvenance } from "./metadata-provenance";
function metricSummary(metrics: Record<string, number>) {
  return (
    Object.entries(metrics)
      .slice(0, 8)
      .map(([key, value]) => `${key}: ${Number(value.toPrecision(5))}`)
      .join(" · ") || "No recorded metrics"
  );
}
export function MlopsPage() {
  const { healthState } = useWorkspace();
  const { data, error, isPending } = useDashboard();
  const mlops = data?.mlops;
  const integrations = [
    {
      title: "MLflow",
      category: "Recorded experiments",
      icon: FlaskConical,
      status: mlops ? statusLabel(mlops.mlflow.status) : "Unavailable",
      text:
        mlops?.mlflow.explanation ||
        (mlops
          ? `${mlops.mlflow.experiments.length} experiments · ${mlops.mlflow.runs.length} recorded runs from ${mlops.mlflow.source}. Tracking server availability is not inferred from this database.`
          : "Connect to the API to inspect recorded experiments."),
    },
    {
      title: "DVC",
      category: "Dataset versioning",
      icon: GitBranch,
      status: mlops ? statusLabel(mlops.dvc.status) : "Unavailable",
      text: mlops
        ? `${mlops.dvc.tracked_datasets} tracked datasets. Remote ${mlops.dvc.remote_configured ? `configured (${(mlops.dvc.remote_names || []).join(", ") || "recorded configuration"})` : "not configured"}. Remote access: not checked. Artifact synchronization: not checked. ${mlops.dvc.configuration_source === "snapshot" ? "Configuration recorded in the snapshot. " : ""}${mlops.dvc.explanation || ""}`
        : "DVC metadata has not been retrieved.",
    },
    {
      title: "Model registry",
      category: "Registered versions",
      icon: Boxes,
      status:
        !mlops || mlops.mlflow.status === "unavailable"
          ? "Unavailable"
          : mlops.mlflow.registry.length
            ? "Available"
            : "Not configured",
      text: mlops?.mlflow.registry.length
        ? `${mlops.mlflow.registry.length} recorded model versions. Registry stages do not establish deployment status.`
        : "No registered model versions are available from the configured metadata sources.",
    },
    {
      title: "Training runs",
      category: "Saved training outputs",
      icon: CircleDot,
      status: mlops?.training_runs.length ? "Available" : "Unavailable",
      text: mlops?.training_runs.length
        ? `${mlops.training_runs.length} training CSV summaries. These files do not indicate that training is currently running.`
        : "No readable training result CSVs were returned.",
    },
    {
      title: "Model artifacts",
      category: "Checkpoints",
      icon: FileBox,
      status: mlops?.checkpoints.some((c) => c.available) ? "Available" : "Unavailable",
      text: "Known project checkpoint paths and file metadata are listed below. No artifact is modified or downloaded by this page.",
    },
    {
      title: "CI/CD configuration",
      category: "Continuous validation",
      icon: Workflow,
      status: !mlops ? "Unavailable" : mlops.ci.configured ? "Configured" : "Not configured",
      text:
        mlops?.ci.explanation ||
        "GitHub Actions configuration is unavailable. Live workflow execution status is not connected.",
    },
    {
      title: "FastAPI deployment",
      category: "Inference service",
      icon: Rocket,
      status:
        healthState.state === "online"
          ? "Available"
          : healthState.state === "checking"
            ? "Checking"
            : healthState.reachable
              ? "Available"
              : "Unavailable",
      text: `Current API connection is checked independently. ${healthState.reachable && !healthState.models ? "The API is reachable; inference models are unavailable. " : ""}Checkpoint presence and MLflow registry stages do not confirm that a model is loaded.`,
    },
  ];
  return (
    <>
      <PageIntro
        eyebrow="REPRODUCIBILITY & OPERATIONS"
        title="MLOps Center"
        description="Read-only access to project experiments, dataset versions, training outputs, and model artifacts."
      />
      <div className="notice mb-6">
        <Info size={16} />
        <span>
          Recorded training data, model artifacts, registry versions, and the running inference
          service are shown separately. This page does not launch training, change registry stages,
          or synchronize DVC storage.
        </span>
      </div>
      <MetadataProvenance metadata={data?.metadata} />
      {error && (
        <div className="error-banner" role="alert">
          {error.message}
          {data && " Last retrieved records remain visible."}
        </div>
      )}
      {isPending && (
        <p role="status" className="text-note">
          Reading project MLOps metadata…
        </p>
      )}
      <SectionHeading
        title="Integrations & lifecycle"
        subtitle="Local records and independently verified service health"
      />
      <div className="integration-grid">
        {integrations.map((integration) => (
          <article className="metadata-card" key={integration.title}>
            <div className="integration-head">
              <integration.icon size={24} />
              <Badge
                tone={
                  integration.status === "Available"
                    ? "green"
                    : integration.status === "Configured"
                      ? "cyan"
                      : "muted"
                }
              >
                {integration.status}
              </Badge>
            </div>
            <h3>{integration.title}</h3>
            <span className="text-note">{integration.category}</span>
            <p>{integration.text}</p>
          </article>
        ))}
      </div>
      {mlops && (
        <>
          <section className="content-section">
            <SectionHeading
              title="MLflow experiments & runs"
              subtitle={`Source: ${mlops.mlflow.source} · ${mlops.mlflow.experiments.map((e) => `${e.name} (${e.id})`).join(", ") || "No experiments available"}`}
            />
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>RUN / EXPERIMENT</th>
                    <th>STATUS</th>
                    <th>STARTED</th>
                    <th>RECORDED METRICS</th>
                  </tr>
                </thead>
                <tbody>
                  {mlops.mlflow.runs.map((run) => (
                    <tr key={run.id}>
                      <td title={run.id}>
                        {run.name || run.id}
                        <br />
                        <span className="text-note">
                          {mlops.mlflow.experiments.find((e) => e.id === run.experiment_id)?.name ||
                            run.experiment_id}
                        </span>
                      </td>
                      <td>
                        <Badge>{run.status}</Badge>
                      </td>
                      <td>
                        {run.start_time === null
                          ? "Unavailable"
                          : new Date(run.start_time).toLocaleString()}
                      </td>
                      <td style={{ whiteSpace: "normal", minWidth: 250 }}>
                        {metricSummary(run.metrics)}
                      </td>
                    </tr>
                  ))}
                  {!mlops.mlflow.runs.length && (
                    <tr>
                      <td colSpan={4}>
                        Unavailable ·{" "}
                        {mlops.mlflow.explanation || "No recorded runs were returned."}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
          <section className="content-section">
            <SectionHeading
              title="Model checkpoints"
              subtitle="Known project artifacts · File presence does not establish registry membership"
            />
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>MODEL / PATH</th>
                    <th>ARTIFACT</th>
                    <th>ROLE</th>
                    <th>SIZE</th>
                    <th>MODIFIED</th>
                  </tr>
                </thead>
                <tbody>
                  {mlops.checkpoints.map((checkpoint) => (
                    <tr key={checkpoint.id}>
                      <td>
                        {checkpoint.name}
                        <br />
                        <span className="text-note">{checkpoint.path}</span>
                      </td>
                      <td>
                        <Badge tone={checkpoint.available ? "green" : "muted"}>
                          {checkpoint.available ? "Present" : "Unavailable"}
                        </Badge>
                      </td>
                      <td>
                        {checkpoint.deployed ? "Inference configuration" : "Research / comparison"}
                      </td>
                      <td>{bytes(checkpoint.size_bytes)}</td>
                      <td>
                        {checkpoint.modified_at
                          ? new Date(checkpoint.modified_at).toLocaleString()
                          : "Unavailable"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section className="content-section">
            <SectionHeading
              title="Saved training summaries"
              subtitle="Last recorded CSV row; not a live training status"
            />
            <div className="integration-grid">
              {mlops.training_runs.map((run) => (
                <article className="metadata-card" key={run.id}>
                  <CircleDot size={22} />
                  <h3>{run.name}</h3>
                  <p>{run.source}</p>
                  <dl>
                    <dt>Recorded epochs</dt>
                    <dd>{run.epochs}</dd>
                    <dt>File modified</dt>
                    <dd>{new Date(run.recorded_at).toLocaleString()}</dd>
                  </dl>
                  <p>{metricSummary(run.last_metrics)}</p>
                </article>
              ))}
            </div>
            {!mlops.training_runs.length && (
              <EmptyState
                icon={CircleDot}
                title="Training summaries unavailable"
                description="No saved training CSV summary is accessible."
              />
            )}
          </section>
          {mlops.mlflow.registry.length > 0 && (
            <section className="content-section">
              <SectionHeading
                title="Registered model versions"
                subtitle="Recorded MLflow registry state; independent from deployment"
              />
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>MODEL</th>
                      <th>VERSION</th>
                      <th>STAGE</th>
                      <th>STATUS</th>
                      <th>RUN</th>
                    </tr>
                  </thead>
                  <tbody>
                    {mlops.mlflow.registry.map((version) => (
                      <tr key={`${version.name}-${version.version}`}>
                        <td>{version.name}</td>
                        <td>{version.version}</td>
                        <td>{version.stage}</td>
                        <td>{version.status}</td>
                        <td>{version.run_id || "Unavailable"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
          {mlops.prefect && (
            <section className="content-section" aria-label="Prefect orchestration">
              <SectionHeading
                title="Prefect orchestration"
                subtitle={`Live API · ${mlops.prefect.api_url}`}
              />
              <p className="text-note">
                <Badge tone={mlops.prefect.status === "available" ? "green" : "muted"}>
                  {mlops.prefect.status === "available" ? "Available" : "Unavailable"}
                </Badge>{" "}
                {mlops.prefect.explanation}{" "}
                {mlops.prefect.status === "available" && (
                  <a href={mlops.prefect.ui_url} target="_blank" rel="noreferrer">
                    Open Prefect UI
                  </a>
                )}
              </p>
              {mlops.prefect.status === "available" &&
                (mlops.prefect.runs.length > 0 ? (
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>FLOW</th>
                          <th>RUN</th>
                          <th>STATE</th>
                          <th>STARTED</th>
                          <th>DURATION</th>
                        </tr>
                      </thead>
                      <tbody>
                        {mlops.prefect.runs.map((run) => (
                          <tr key={run.id}>
                            <td>{run.flow}</td>
                            <td>
                              <a href={run.url} target="_blank" rel="noreferrer">
                                {run.name}
                              </a>
                            </td>
                            <td>{run.state ?? "Unknown"}</td>
                            <td>
                              {run.start_time ? new Date(run.start_time).toLocaleString() : "—"}
                            </td>
                            <td>
                              {run.duration_seconds == null
                                ? "—"
                                : `${run.duration_seconds.toFixed(1)} s`}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="text-note">No workflow has been executed yet.</p>
                ))}
            </section>
          )}
          {mlops.delivery && (
            <section className="content-section" aria-label="CI/CD delivery">
              <SectionHeading title="CI/CD delivery" subtitle="Local release records" />
              <p className="text-note">
                <Badge tone={mlops.delivery.status === "available" ? "green" : "muted"}>
                  {mlops.delivery.status === "available" ? "Available" : "Unavailable"}
                </Badge>{" "}
                {mlops.delivery.explanation}
              </p>
              {mlops.delivery.ci && (
                <p className="text-note">
                  Last local CI: {mlops.delivery.ci.status ?? "unknown"} for{" "}
                  {mlops.delivery.ci.version ?? "unknown version"} (
                  {mlops.delivery.ci.stages
                    .map((stage) => `${stage.name}:${stage.ok ? "ok" : "FAIL"}`)
                    .join(", ")}
                  )
                </p>
              )}
              {mlops.delivery.image && (
                <p className="text-note">
                  Built images: {mlops.delivery.image.version ?? "unknown"} · published to a
                  registry: {mlops.delivery.image.pushed ? "yes" : "no"}
                </p>
              )}
              {mlops.delivery.deployments && mlops.delivery.deployments.length > 0 && (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>ENVIRONMENT</th>
                        <th>NAMESPACE</th>
                        <th>VERSION</th>
                        <th>STATUS</th>
                        <th>AT</th>
                      </tr>
                    </thead>
                    <tbody>
                      {mlops.delivery.deployments.map((item) => (
                        <tr key={item.env}>
                          <td>{item.env}</td>
                          <td>{item.namespace ?? "Unavailable"}</td>
                          <td>{item.version ?? "Unavailable"}</td>
                          <td>{item.status ?? "Unavailable"}</td>
                          <td>{item.at ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
          {mlops.continuous_training && (
            <section className="content-section" aria-label="Continuous training">
              <SectionHeading
                title="Continuous training"
                subtitle="Triggers, champion and candidates"
              />
              <p className="text-note">
                <Badge tone={mlops.continuous_training.status === "available" ? "green" : "muted"}>
                  {mlops.continuous_training.status === "available" ? "Available" : "Unavailable"}
                </Badge>{" "}
                {mlops.continuous_training.explanation}
                {mlops.continuous_training.counts
                  ? ` Events: ${mlops.continuous_training.counts.real} real, ${mlops.continuous_training.counts.test} validation (test) — kept as execution proof, never mixed with real activity.`
                  : ""}
                {mlops.continuous_training.duplicates_ignored
                  ? ` Duplicate deliveries ignored: ${mlops.continuous_training.duplicates_ignored}.`
                  : ""}
              </p>
              {mlops.continuous_training.registry &&
                mlops.continuous_training.registry.length > 0 && (
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>MODEL</th>
                          <th>CHAMPION</th>
                          <th>CANDIDATE VERSIONS (ELIGIBLE)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {mlops.continuous_training.registry.map((row) => (
                          <tr key={row.model}>
                            <td>{row.model}</td>
                            <td>{row.champion == null ? "None" : `v${row.champion}`}</td>
                            <td>
                              {row.versions.filter((v) => !v.champion).length === 0
                                ? "None"
                                : row.versions
                                    .filter((v) => !v.champion)
                                    .map((v) => `v${v.version} (${v.eligible ?? "undecided"})`)
                                    .join(", ")}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              {mlops.continuous_training.events && mlops.continuous_training.events.length > 0 ? (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>SCOPE</th>
                        <th>TRIGGER</th>
                        <th>MODEL</th>
                        <th>REASON</th>
                        <th>STATUS</th>
                        <th>OUTCOME</th>
                      </tr>
                    </thead>
                    <tbody>
                      {mlops.continuous_training.events.map((event) => (
                        <tr key={event.event_id}>
                          <td>
                            {event.scope === "test" ? "test (validation)" : (event.scope ?? "real")}
                          </td>
                          <td>
                            {event.trigger}
                            {event.synthetic ? " (test signal)" : ""}
                          </td>
                          <td>
                            {event.model} · {event.profile}
                          </td>
                          <td>{event.reason || "—"}</td>
                          <td>{event.status}</td>
                          <td>{event.outcome ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-note">No continuous-training trigger has been recorded yet.</p>
              )}
            </section>
          )}
          <p className="text-note">Retrieved: {new Date(data.generated_at).toLocaleString()}</p>
        </>
      )}
    </>
  );
}
