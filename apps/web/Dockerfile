FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
COPY apps/web/package.json apps/web/package.json
RUN npm ci

# Local development only (docker-compose.override.yml): the sources are mounted
# over /app and `next dev` reloads on every save. Production never builds this stage.
FROM deps AS dev
WORKDIR /app/apps/web
ENV NEXT_TELEMETRY_DISABLED=1
EXPOSE 3000
CMD ["npx", "next", "dev", "--hostname", "0.0.0.0", "--port", "3000"]

FROM deps AS build
COPY . .
WORKDIR /app/apps/web
# Next.js inlines NEXT_PUBLIC_* into the browser bundle at build time, so it must
# be a --build-arg; a runtime environment variable has no effect on it.
ARG NEXT_PUBLIC_API_URL
# Browser tracing (src/lib/telemetry/browser.ts). Off unless the build turns it on.
ARG NEXT_PUBLIC_OTEL_ENABLED=false
ARG NEXT_PUBLIC_OTEL_TRACES_URL=
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL} \
    NEXT_PUBLIC_OTEL_ENABLED=${NEXT_PUBLIC_OTEL_ENABLED} \
    NEXT_PUBLIC_OTEL_TRACES_URL=${NEXT_PUBLIC_OTEL_TRACES_URL} \
    NEXT_TELEMETRY_DISABLED=1
RUN npm run build && cp -r .next/static .next/standalone/apps/web/.next/static

# Only the standalone server: no sources, no dev dependencies, not root.
FROM node:22-alpine
WORKDIR /app
# HOSTNAME: Docker sets it to the container id, and Next.js would bind only to that.
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build --chown=node:node /app/apps/web/.next/standalone ./
USER node
EXPOSE 3000
CMD ["node", "apps/web/server.js"]
