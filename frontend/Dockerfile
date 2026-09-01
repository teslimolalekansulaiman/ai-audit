# --- build ----------------------------------------------------------------
FROM node:22-alpine AS build

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

# --- serve ----------------------------------------------------------------
# nginx's own unprivileged image rather than the stock one made non-root by
# hand: it already owns the cache, pid and conf.d paths as uid 101 and renders
# the templates as that user. Chowning those paths in the stock image is the
# same result reached less reliably.
FROM nginxinc/nginx-unprivileged:1.27-alpine

COPY --from=build /app/dist /usr/share/nginx/html

# The nginx image renders /etc/nginx/templates/*.template into conf.d at start,
# substituting only variables that are actually set. nginx's own $uri and
# $remote_addr use the bare form and are left alone.
COPY templates /etc/nginx/templates

# Overridden by the platform where it injects one; a default keeps `docker run`
# working and keeps the template from rendering an empty listen directive.
# 8080 because an unprivileged process cannot bind 80, and Cloud Run injects its
# own value over this in any case.
ENV PORT=8080 \
    API_UPSTREAM=http://backend:8000

EXPOSE 8080
