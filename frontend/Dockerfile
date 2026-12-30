# Harry's Mini Drive - Frontend Container (Nginx)
# Build context: ./frontend
FROM nginx:alpine

# Replace the default site config with our reverse-proxy config
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy static UI files
COPY index.html styles.css app.js /usr/share/nginx/html/

EXPOSE 80
