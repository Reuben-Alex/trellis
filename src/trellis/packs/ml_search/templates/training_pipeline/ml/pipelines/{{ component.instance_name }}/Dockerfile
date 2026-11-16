# Trainer image: every pipeline step runs `python -m trainer.task <step>` in it.
FROM python:3.12-slim

WORKDIR /app
COPY trainer/requirements.txt trainer/requirements.txt
RUN pip install --no-cache-dir -r trainer/requirements.txt
COPY trainer/ trainer/

ENTRYPOINT ["python", "-m", "trainer.task"]
