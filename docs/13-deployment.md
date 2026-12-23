# 13. Deployment

Previous: [Testing](12-testing.md) | [Documentation home](README.md) | Next: [Troubleshooting](14-troubleshooting.md)

> The project contains **no deployment files**: no Dockerfile, service definition or proxy configuration. How it is hosted today is not recorded in the code and **needs confirmation**. The steps and examples below follow from how the application works. Adapt and test them for your server.

## Recommended setup

```mermaid
flowchart LR
    B["Browser"] -->|HTTPS| P["Reverse proxy<br/>HTTPS and login"] -->|"HTTP, same machine"| U["Uvicorn<br/>API and web pages"]
    U --> D[("PostgreSQL")]
    U -.-> R[("Redis<br/>if several workers")]
    U -->|HTTPS| A["AI provider"]
```

## Prerequisites

- A server with Python 3.12 or newer (tested with 3.14)
- PostgreSQL
- Outgoing HTTPS access to your AI provider
- A reverse proxy, such as nginx, for HTTPS and login
- Redis, if you run more than one worker process

## Build

There is nothing to build. The frontend is served as it is.

`requirements.txt` has no version numbers, so an installation months later may get different versions. Save the versions you tested, and install those on the server:

```bash
pip freeze > requirements.lock.txt      # on the tested machine
pip install -r requirements.lock.txt    # on the server
```

Create the file on the same operating system as the server, because some packages differ.

## Environment configuration

Set the variables from [Configuration](09-configuration.md), as environment variables or in `.env`. For production:

- Use a database user made for this application, not `postgres`.
- Create a new `ENCRYPTION_KEY` and store a copy in a safe place, apart from the database backup.
- Make `.env` readable only for the user that runs the server.
- Set `REDIS_URL` if you use several workers.
- Set the [price of each model](10-user-guide.md#ai-providers) to see costs.

## Database

Create an empty database and a user that owns it. Tables are created at the first start.

Back up before every upgrade, and regularly:

```bash
pg_dump -U YOUR_USER -Fc -f ai_support.dump ai_support
```

To restore into an existing database, replacing its tables:

```bash
pg_restore -U YOUR_USER -d ai_support --clean --if-exists ai_support.dump
```

A backup contains customer data, and API keys in encrypted form.

## Backend

Start the server from the project folder, without `--reload`:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

With several workers:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 4
```

Before the first start, and after each upgrade, start **one** process first and let it finish. Tables are created and upgraded at startup, and several processes should not do that at the same moment.

Example of a systemd service on Linux (not part of the project):

```ini
[Unit]
Description=AI support copilot
After=network.target postgresql.service

[Service]
User=ai-support
WorkingDirectory=/opt/ai-support
ExecStart=/opt/ai-support/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

## Frontend

The backend serves the pages at `/`. They call the API at the same address, so host both together. The application must be at the root of its address, not under a path such as `/support`, because the pages use API addresses that start with `/api`.

## Protect access

The application has no login. **Do not open it to the internet without one.** This nginx example (not part of the project) adds HTTPS and a password:

```nginx
server {
    listen 443 ssl;
    server_name support.example.com;
    ssl_certificate     /etc/ssl/support.crt;
    ssl_certificate_key /etc/ssl/support.key;

    auth_basic           "Support team";
    auth_basic_user_file /etc/nginx/support.htpasswd;

    client_max_body_size 6m;      # uploads can be 5 MB

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;  # AI answers can be slow
    }
}
```

- The rate limit counts by client address. Uvicorn accepts `X-Forwarded-For` only from the same machine by default. If the proxy is on another machine, start Uvicorn with `--forwarded-allow-ips` and the proxy's address. Otherwise all users share one limit.
- An evaluation can take longer than the timeout above. Start it with the [command](12-testing.md#evaluating-answer-quality) instead.

## Production considerations

| Topic | Note |
|---|---|
| Health check | There is no health endpoint. `GET /api/llm/prompts` checks the server only. `GET /api/knowledge/documents` also uses the database |
| Logs | Written to the console. Collect them with your service manager |
| Growth | Traces, drafts and evaluation runs are never removed automatically |
| Large lists | `GET /api/tickets` returns every ticket, and usage metrics read every trace. Both slow down as data grows |
| Knowledge base size | Each uncached search reads every matching passage. Meant for up to a few thousand; not load-tested |
| AI cost | Set a spending limit in your AI provider account |

## Upgrade

1. Back up the database.
2. Stop the server.
3. Get the new code and install the packages.
4. Start one process and check that it runs.
5. Open **AI providers** and press **Test**.

There is no automatic way back. To return to an older version, restore the backup.
