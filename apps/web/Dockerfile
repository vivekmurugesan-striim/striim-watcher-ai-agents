FROM node:22-alpine AS build
WORKDIR /srv
COPY package.json package-lock.json* ./
RUN npm install
COPY . .
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /srv/dist /srv
COPY Caddyfile /etc/caddy/Caddyfile
EXPOSE 80
