# Google-built OpenTelemetry Collector with the workbench's pipeline config baked in.
FROM us-docker.pkg.dev/cloud-ops-agents-artifacts/google-cloud-opentelemetry-collector/otelcol-google:0.166.0
COPY otel/config.yaml /etc/otelcol-google/config.yaml
