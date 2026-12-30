# Harry's Mini Drive - Frontend Container (Nginx)
# Build context: ./frontend
FROM nginx:alpine

# Default upstream targets the "backend" service (root docker-compose.yml).
# Override BACKEND_HOST and BACKEND_PORT via frontend/.env when running on a separate EC2.
ENV BACKEND_HOST=backend \
    BACKEND_PORT=3000 \
    NGINX_ENVSUBST_FILTER=^BACKEND_

# nginx:alpine runs envsubst on /etc/nginx/templates/*.template -> /etc/nginx/conf.d/*.conf
COPY nginx.conf.template /etc/nginx/templates/default.conf.template

# Copy static UI files
COPY index.html styles.css app.js /usr/share/nginx/html/

EXPOSE 80
