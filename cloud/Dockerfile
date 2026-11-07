# Stock Factory cloud worker.
# Build from the Stock_Factory repo root:
#   docker build -f cloud/Dockerfile -t stock-factory-cloud .
# (docker-compose.yml and cloud/modal_app.py both do this for you.)

FROM node:20-bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
# Includes the Chrome headless-shell libraries Remotion needs for the
# `remotion compositions` gate (same list as modal_render.py's remotion image).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       python3 python3-pip python3-venv ffmpeg ca-certificates curl unzip \
       fonts-liberation fonts-noto-core fonts-noto-color-emoji \
       libasound2 libatk-bridge2.0-0 libatk1.0-0 libcairo2 libcups2 libdbus-1-3 \
       libdrm2 libgbm1 libglib2.0-0 libgtk-3-0 libnspr4 libnss3 libpango-1.0-0 \
       libx11-6 libx11-xcb1 libxcb1 libxcomposite1 libxdamage1 libxext6 \
       libxfixes3 libxkbcommon0 libxrandr2 libxshmfence1 \
    && rm -rf /var/lib/apt/lists/*

# Python environment (venv first on PATH so `python` resolves to it).
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY cloud/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

WORKDIR /opt/stock_factory

# Remotion dependencies (cached layer: only package*.json invalidates it).
# `remotion browser ensure` downloads from remotion.media; when that CDN is
# unreachable, fall back to the identical Chrome for Testing build on Google's
# CDN. CHROME_HEADLESS_VERSION matches the remotion 4.0.490 pin; bump it when
# upgrading Remotion (the primary `browser ensure` path handles new versions).
ARG CHROME_HEADLESS_VERSION=149.0.7790.0
COPY remotion-video-creation/package.json remotion-video-creation/package-lock.json remotion-video-creation/
RUN cd remotion-video-creation && npm ci --no-audit --no-fund \
    && (npx remotion browser ensure \
        || (echo "remotion.media unreachable; using Chrome for Testing fallback" \
            && mkdir -p node_modules/.remotion/chrome-headless-shell/linux64 \
            && curl -fL --retry 5 --retry-all-errors -o /tmp/chs.zip \
               "https://storage.googleapis.com/chrome-for-testing-public/${CHROME_HEADLESS_VERSION}/linux64/chrome-headless-shell-linux64.zip" \
            && unzip -q /tmp/chs.zip -d node_modules/.remotion/chrome-headless-shell/linux64 \
            && rm /tmp/chs.zip \
            && chmod +x node_modules/.remotion/chrome-headless-shell/linux64/chrome-headless-shell-linux64/chrome-headless-shell \
            && printf '%s' "${CHROME_HEADLESS_VERSION}" \
               > node_modules/.remotion/chrome-headless-shell/VERSION \
            && npx remotion browser ensure))

# Remotion project sources (tsc/eslint/compositions gates run against these;
# the cloud worker writes generated TSX into src/cloud/videos/ at runtime).
COPY remotion-video-creation/src remotion-video-creation/src
COPY remotion-video-creation/tsconfig.json \
     remotion-video-creation/eslint.config.mjs \
     remotion-video-creation/remotion.config.ts \
     remotion-video-creation/

# The proven render path, reused verbatim. modal_render.py also declares the
# HyperFrames image, so its Dockerfile and an (empty) project dir must exist.
COPY render_contract.py modal_render.py ./
COPY render/Dockerfile.hyperframes render/Dockerfile.hyperframes
RUN mkdir -p hyperframes-video-creation

# The cloud worker itself.
COPY cloud/worker cloud/worker
COPY cloud/prompts cloud/prompts

ENV STOCK_FACTORY_ROOT=/opt/stock_factory \
    PYTHONPATH=/opt/stock_factory/cloud \
    PYTHONUNBUFFERED=1

CMD ["python", "-m", "worker", "--loop"]
