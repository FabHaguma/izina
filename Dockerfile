FROM node:22-alpine AS backend
RUN apk add --no-cache python3 && ln -s /usr/bin/python3 /usr/local/bin/python
WORKDIR /app
COPY package.json dictionary.js ./
COPY backend/ ./backend/
COPY tools/ ./tools/
COPY frontend/ ./frontend/
RUN mkdir data && chown node:node data
COPY --chown=node:node data/names.csv data/source.sha256 ./data/
USER node
ENV IZINA_BIND=0.0.0.0 PORT=3049 PYTHONDONTWRITEBYTECODE=1
EXPOSE 3049
CMD ["sh", "-c", "python tools/dictionary.py && exec node backend/server.js"]

FROM nginx:alpine AS frontend
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY frontend/ /usr/share/nginx/html/
COPY dictionary.js /usr/share/nginx/html/
