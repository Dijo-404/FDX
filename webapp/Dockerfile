FROM node:22-alpine AS build
WORKDIR /app
COPY webapp/package*.json ./
RUN npm ci
COPY webapp/ ./
RUN npm run build

FROM nginx:1.30.4-alpine
COPY deploy/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY --chmod=755 deploy/nginx/10-fdx-proxy-trust.sh /docker-entrypoint.d/10-fdx-proxy-trust.sh
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
