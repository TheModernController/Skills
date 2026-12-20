# Hermes Agent v0.23.5, pinned by digest. Provenance checked 2026-11-28: the image's
# /opt/hermes/install-stamp.json and /etc/hermes/image-provenance.json name commit
# a428f5344f777ccafe389c79d5b09384abef1437, the commit of the official v0.23.5 release tag
# (github.com/NousResearch/hermes-agent). The image is published by that repository's
# .github/workflows/docker.yml.
FROM nousresearch/hermes-agent@sha256:bc79a80fc9cb97521f4380c5d5b2ad88e2469e50fc1d5027339bbb42cc206854

USER root
COPY requirements-bot.txt /opt/fas/requirements-bot.txt
# A separate virtual environment for the workflow scripts, so Hermes's own environment is unchanged.
RUN /opt/hermes/.venv/bin/python -m venv /opt/fas-venv \
 && /opt/fas-venv/bin/python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r /opt/fas/requirements-bot.txt \
 && printf '#!/bin/sh\nexec /opt/fas-venv/bin/python "$@"\n' > /usr/local/bin/fas-python \
 && chmod 755 /usr/local/bin/fas-python \
 && fas-python -c "import openpyxl, matplotlib; print('fas-venv ok', openpyxl.__version__, matplotlib.__version__)"

LABEL org.opencontainers.image.title="hermes-finance-team bot" \
      org.opencontainers.image.description="Hermes Agent v0.23.5 plus pinned openpyxl and matplotlib for the finance-team starter kit" \
      org.opencontainers.image.base.name="docker.io/nousresearch/hermes-agent@sha256:bc79a80fc9cb97521f4380c5d5b2ad88e2469e50fc1d5027339bbb42cc206854"
