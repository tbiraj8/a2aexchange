FROM node:22-alpine AS build
WORKDIR /ui
COPY package*.json .
RUN npm ci
COPY . .
ARG MODE=production
RUN npm run build -- --mode "$MODE"
FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /ui/dist /usr/share/nginx/html
