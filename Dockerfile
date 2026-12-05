FROM node:22.22.2-bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends python3 chromium fonts-liberation ca-certificates && rm -rf /var/lib/apt/lists/*

ENV CHROME_PATH=/usr/bin/chromium

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --omit=dev

COPY bench.py checker.mjs quality.mjs eslint.config.mjs tasks.py ./
COPY LICENSE ./
COPY web/index.html web/style.css web/app.js web/i18n.js web/favicon.svg web/favicon.ico ./web/

EXPOSE 8790

VOLUME /data

CMD ["sh", "-c", "mkdir -p /data/results /data/shots && rm -rf /app/web/shots && ln -sfn /data/shots /app/web/shots && exec python3 bench.py serve --host 0.0.0.0 --port 8790"]
