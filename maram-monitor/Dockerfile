FROM python:3.12-slim
WORKDIR /app
RUN install -d -m 700 -o 10001 -g 10001 /data
COPY server.py auth.py dashboard.py subscribers.py legacy.css legacy-shell.html /app/
USER 10001:10001
EXPOSE 8080
ENV PYTHONUNBUFFERED=1
HEALTHCHECK --interval=30s --timeout=4s CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz',timeout=2).close()"]
CMD ["python", "/app/server.py"]
