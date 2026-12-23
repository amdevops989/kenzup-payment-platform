# syntax=docker/dockerfile:1.7
FROM nginx:1.27-alpine

RUN rm -rf /etc/nginx/conf.d/default.conf \
    && mkdir -p /var/cache/nginx /var/run /tmp/nginx \
    && chown -R nginx:nginx /var/cache/nginx /var/run /tmp/nginx /usr/share/nginx/html

COPY --chown=nginx:nginx nginx.conf /etc/nginx/conf.d/default.conf
COPY --chown=nginx:nginx index.html /usr/share/nginx/html/index.html

USER nginx
EXPOSE 8080

CMD ["nginx", "-g", "daemon off;"]