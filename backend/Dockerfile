# Build from the repository root: docker build -f backend/Dockerfile -t lms .
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend /app/backend
# The BKT model is shared with the Dash screens.
COPY sandbox/dashboard/bkt/__init__.py sandbox/dashboard/bkt/model.py sandbox/dashboard/bkt/bkt_parameters.json /app/sandbox/dashboard/bkt/
COPY prototype/language/JLPT_N2/conf_JLPT_N2_LK.json /app/prototype/language/JLPT_N2/
COPY prototype/language/JLPT_N2/data/JLPT_N2_LK_*.json /app/prototype/language/JLPT_N2/data/
# The importer reuses the authoring validator, its schemas and the question banks.
COPY scripts/validate-it-bank.py /app/scripts/
COPY prototype/it/GenAI_Passport /app/prototype/it/GenAI_Passport
# The base image ships no bytecode for the standard library, and the container's disk may be
# read-only, so without this every start compiles it again.
RUN python -m compileall -q -x "site-packages|/test/" /usr/local/lib/python3.13 /app
RUN DJANGO_SECRET_KEY=build python manage.py collectstatic --noinput
RUN useradd --system lms
USER lms
EXPOSE 8000
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "--access-logfile", "-", "--worker-tmp-dir", "/dev/shm", "--no-control-socket", "--preload"]
