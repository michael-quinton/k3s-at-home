# The box the agent runs in. Only this folder is sent to Docker when building,
# so scripts/ (which holds the failure answers) can't end up in the image.
FROM python:3.13-slim-bookworm
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore -r requirements.txt
COPY agent.py .
# Not root. run_agent.py replaces this with your own user ID.
USER 10001
