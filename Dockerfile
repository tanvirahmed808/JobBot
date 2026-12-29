# JobBot on a server: the site, and one Chrome window per running bot (shown inside the site on the "Browser" tab).
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends xvfb xauth fonts-liberation fonts-noto-core fonts-noto-cjk tini \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && python -m playwright install --with-deps chromium
COPY app.py ./
COPY bot ./bot
COPY templates ./templates
# everything that must survive a restart (accounts, each user's jobs, CVs and browser profile) lives in /app/data
VOLUME /app/data
# JOBBOT_REMOTE_VIEW: each bot's window is shown inside the site.  JOBBOT_MAX_BOTS: bots at the same time (about 1 GB each).
ENV JOBBOT_HOST=0.0.0.0 JOBBOT_PORT=5005 JOBBOT_PROXY=1 JOBBOT_HTTPS=1 JOBBOT_REMOTE_VIEW=1 JOBBOT_MAX_BOTS=3
EXPOSE 5005
ENTRYPOINT ["tini", "--"]
# the bots' windows need a screen: xvfb is one that exists in memory only
CMD ["xvfb-run", "-a", "-s", "-screen 0 1400x1000x24", "python", "app.py"]
