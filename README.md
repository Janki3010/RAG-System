### Copy the example environment file to create your own `.env` file:

```
cp .env.example .env
```

### Configure the .env file with the necessary values


### Ensure you have all required Python dependencies installed:

```
pip install -r requirements.txt
```


## Apply Database Migrations

### Before starting the server, apply database migrations:

```
alembic upgrade head
```

### API Server

```bash
python3 -m uvicorn main:app --reload
```

## Celery Workers

```bash
chmod +x scripts/start_celery_worker.sh
scripts/start_celery_worker.sh

```

### Flush All Data

```bash
redis-cli
FLUSHALL
```

---