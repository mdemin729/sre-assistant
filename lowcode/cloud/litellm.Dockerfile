# LiteLLM 1.113.4 with the gateway config baked in. Cloud Run cannot pull from
# docker.litellm.ai directly, so the image is rebuilt into Artifact Registry.
FROM docker.litellm.ai/berriai/litellm@sha256:81d3e9bd0f7f2009b8da0fcf2c047f8b83b1dabbd040e62db613cb43ea597bed
COPY litellm/config.yaml /app/config.yaml
CMD ["--config", "/app/config.yaml", "--port", "4000"]
