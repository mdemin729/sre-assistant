"""Traces of a flow, sent to Google Cloud (Cloud Trace).

    export_traces_to_cloud("slack-bot")      # once, before the first question

ADK records a span for every step of an agent by itself: the invocation, each call of
the model, each tool call, each agent called as a tool. It does that through
OpenTelemetry, the vendor-neutral tracing API, and by default nobody listens. This
function attaches Google's exporter, so the spans go to the project's Telemetry API
and show up in Trace Explorer as one tree per question:

    invocation -> invoke_agent slack_assistant -> call_llm
                                               -> execute_tool data_analyst -> invoke_agent data_analyst -> ...

Agents deployed to Agent Runtime get the same from the flag `--otel_to_cloud`; this is
for a process of our own, such as the Slack bot in Cloud Run.

What is NOT in the spans: the text of questions and answers (ADK leaves it out unless
OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT is set). The session id is, as
`gen_ai.conversation.id`, which is how a trace is matched to a dialogue.

The identity needs `roles/telemetry.tracesWriter` in the project.
"""

import logging
import os

log = logging.getLogger("adk_components.telemetry")


def export_traces_to_cloud(service_name: str) -> bool:
    """Sends ADK's spans to Cloud Trace. Returns False (and logs why) if it cannot;
    the flow then runs untraced rather than not at all.

    Args:
        service_name: the name the traces are listed under ("OpenTelemetry service").
    """
    # Imported here: the exporter packages are only needed by a flow that calls this.
    from google.adk.telemetry.google_cloud import get_gcp_exporters, get_gcp_resource
    from google.adk.telemetry.setup import maybe_set_otel_providers

    # The standard OpenTelemetry variable; an explicit setting of it wins.
    os.environ.setdefault("OTEL_SERVICE_NAME", service_name)
    try:
        exporters = get_gcp_exporters(enable_cloud_tracing=True)
        if not exporters.span_processors:
            log.warning("traces are not exported: no exporter (is opentelemetry-exporter-otlp-proto-http installed?)")
            return False
        maybe_set_otel_providers([exporters], otel_resource=get_gcp_resource(os.environ.get("GOOGLE_CLOUD_PROJECT")))
    except Exception as exc:  # noqa: BLE001 - tracing must never stop the flow
        log.warning("traces are not exported: %s", exc)
        return False
    log.info("traces are exported to Cloud Trace as service '%s'", os.environ["OTEL_SERVICE_NAME"])
    return True
