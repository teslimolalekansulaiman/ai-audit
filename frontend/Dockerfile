# --- build ----------------------------------------------------------------
FROM node:22-alpine AS build

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

# --- serve ----------------------------------------------------------------
FROM nginx:1.27-alpine

COPY --from=build /app/dist /usr/share/nginx/html

# The nginx image renders /etc/nginx/templates/*.template into conf.d at start,
# substituting only variables that are actually set. nginx's own $uri and
# $remote_addr use the bare form and are left alone.
COPY templates /etc/nginx/templates

# Overridden by the platform where it injects one; a default keeps `docker run`
# working and keeps the template from rendering an empty listen directive.
ENV PORT=8080 \
    API_UPSTREAM=http://backend:8000

EXPOSE 8080
