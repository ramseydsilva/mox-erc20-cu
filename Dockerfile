# ai-wallet — the x402 Agent Payments Console.
#
# The container bundles everything the demo needs: the Python app, its
# dependencies, the compiled SNEK token artifact, and the `anvil` binary
# (unused in the default offline mode — kept for MODE=chain, which settles
# for real on a throwaway local chain; see docs/dev-chains.md). State is
# ephemeral and resets on every restart — fine for a demo.
FROM python:3.12-slim

# System deps + Foundry (anvil). foundryup fetches the glibc binary matching
# this Debian base, avoiding the musl mismatch of the alpine foundry image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
# Download the installer to a file with -fsSL (so a failed/error download fails
# the build instead of being silently masked by a pipe to bash), then run it
# explicitly. foundryup installs the latest stable release by default.
RUN curl -fsSL https://foundry.paradigm.xyz -o /tmp/foundryup-install.sh \
    && bash /tmp/foundryup-install.sh \
    && rm /tmp/foundryup-install.sh
ENV PATH="/root/.foundry/bin:${PATH}"
RUN foundryup

# uv for dependency install.
RUN pip install --no-cache-dir uv

WORKDIR /app
COPY . /app

# Install deps into /app/.venv and compile the SNEK token artifact.
RUN uv sync --frozen
RUN uv run mox compile

ENV PATH="/app/.venv/bin:${PATH}" \
    AIWALLET_HOST=0.0.0.0 \
    AIWALLET_PORT=8000

EXPOSE 8000
# Starts anvil, deploys SNEK, runs the seller in-process, serves the console.
CMD ["python", "-m", "web.app"]
