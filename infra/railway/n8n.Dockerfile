# n8n for Railway. Build context is the repository root.
# Pinned to the same version as infra/compose.yml; bump both together.
FROM docker.n8n.io/n8nio/n8n:2.30.5

# Ship the reviewed workflow inside the image so it can be imported with
#   n8n import:workflow --input=/opt/giani/workflows/newsroom-research-digest.json
COPY infra/n8n/workflows /opt/giani/workflows
