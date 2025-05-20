# Configure the .env file with the necessary values:

# ==============================
# Server Configuration
# ==============================
DOMAIN_URL=
PORT=
FRONTEND_URL=

# ==============================
# Freshdesk API configuration
# ==============================
FRESHDESK_DOMAIN=
API_KEY=

# ==============================
# PostgreSQL Configuration
# ==============================
POSTGRES_HOST=
POSTGRES_PORT=
POSTGRES_USERNAME=
POSTGRES_PASSWORD=
POSTGRES_DATABASE_NAME=
PG_CONN_STR=

# ==============================
# API Keys
# ==============================
OPENAI_API_KEY=

# ==============================
# Email Configuration
# ==============================
EMAIL_USERNAME=
EMAIL_PASSWORD=
EMAIL_FROM=
EMAIL_PORT=
EMAIL_HOST=
EMAIL_STARTTLS=
EMAIL_SSL_TLS=
USE_CREDENTIALS=
VALIDATE_CERTS=


# ==============================
# Verification-Token Configuration
# ==============================
SECRET_KEY=
ALGORITHM=
ACCESS_TOKEN_EXPIRE_MINUTES=


## Install Python Dependencies

### Ensure you have all required Python dependencies installed:

```
pip install -r requirements.txt
```

## Apply Database Migrations

### Before starting the server, apply database migrations:

```
alembic upgrade head
```
