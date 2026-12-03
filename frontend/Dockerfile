# Compila el frontend con Node y lo sirve como ficheros estáticos con nginx.
FROM node:24-alpine AS compilacion
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# La URL de la API queda fijada al compilar (Vite sustituye import.meta.env).
# Es la que usa el navegador del usuario, no el contenedor: por eso localhost.
ARG VITE_API_URL=http://localhost:8000
ENV VITE_API_URL=$VITE_API_URL
RUN npm run build

FROM nginx:1.29-alpine
COPY --from=compilacion /app/dist /usr/share/nginx/html
EXPOSE 80
