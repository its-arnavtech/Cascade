# Self-contained -- build with THIS directory as context:
#   docker build -t cascade-sentinel-command-center-ui:phase2-slice4 command_center_ui/
FROM node:20-slim AS builder
WORKDIR /app
COPY package.json ./
RUN npm install
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
