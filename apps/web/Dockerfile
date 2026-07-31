FROM node:20-alpine AS base
WORKDIR /app
COPY package*.json ./
COPY apps/web/package.json apps/web/package.json
RUN npm install
COPY . .
WORKDIR /app/apps/web
# Next.js inlines NEXT_PUBLIC_* into the browser bundle at build time, not at
# container start — a docker-compose `environment:` entry has no effect on
# it. Must be passed as --build-arg at `docker build` time instead (see
# .github/workflows/deploy.yml).
ARG NEXT_PUBLIC_API_URL
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL}
RUN npm run build
RUN cp -r .next/static .next/standalone/apps/web/.next/static
EXPOSE 3000
CMD ["node", ".next/standalone/apps/web/server.js"]
