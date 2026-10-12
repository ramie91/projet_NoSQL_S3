FROM python:3.13-slim
WORKDIR /app
RUN useradd --create-home garage
COPY --chown=garage:garage public/ ./public/
USER garage
EXPOSE 8000
CMD ["python", "-m", "http.server", "8000", "--directory", "/app/public"]
