# Langflow with the workbench's own nodes baked in (locally they are a bind mount).
FROM langflowai/langflow:1.14.0
COPY components /app/custom_components
ENV LANGFLOW_COMPONENTS_PATH=/app/custom_components
