FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm install --no-audit --no-fund
COPY . .
ARG BACKEND_INTERNAL_URL=http://api:8000
ENV BACKEND_INTERNAL_URL=$BACKEND_INTERNAL_URL
RUN npm run build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
# PWA service worker, offline page and icon files must exist at runtime.
COPY --from=build /app/public ./public
ENV PORT=3000 HOSTNAME=0.0.0.0 BACKEND_INTERNAL_URL=http://api:8000
EXPOSE 3000
CMD ["node", "server.js"]
