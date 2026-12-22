FROM python:3.12-alpine
WORKDIR /app
COPY server.py crawler.py catalog.json library.json ./
ENV PORT=8080
EXPOSE 8080
CMD ["python3", "server.py"]
