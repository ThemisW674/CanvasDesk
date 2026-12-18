FROM python:3.12-slim
WORKDIR /app
ARG WITH_POSTGRES=0
RUN if [ "$WITH_POSTGRES" = 1 ]; then pip install --no-cache-dir 'psycopg[binary]>=3.2,<4'; fi \
 && mkdir -p /app/data && chown 10001:10001 /app/data
COPY . /app/
ENV PYTHONDONTWRITEBYTECODE=1 CANVASDESK_CONTAINER=1 CANVASDESK_DATA=/app/data
USER 10001:10001
VOLUME ["/app/data"]
EXPOSE 28610
CMD ["python", "-B", "-m", "server.runtime"]
