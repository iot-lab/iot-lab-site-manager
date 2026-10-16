# IoT-LAB Site Manager

FastAPI-based site manager for the FIT IoT-LAB testbed. This service runs on
each IoT-LAB site and manages experiment lifecycle, node control, and resource
tracking.

## Overview

The site manager exposes a REST API consumed by the IoT-LAB scheduler (OAR)
and front-end services. It handles:

- **Experiment start/stop**: configures firewall rules, uploads firmware,
  starts/stops gateway drivers in parallel.
- **Node commands**: start, stop, reset, debug, firmware flash (open nodes and
  control nodes).
- **Script management**: uploads and runs user experiment scripts on the
  frontend SSH host.
- **Driver registry**: discovers node drivers dynamically from the OAR resource
  API.

## Architecture

```
app/
├── core/
│   ├── config.py        # Settings (pydantic-settings, .env file)
│   └── deps.py          # FastAPI dependency factories (lru_cache singletons)
├── clients/
│   ├── rest_client.py   # httpx-based HTTP client for gateway REST APIs
│   └── ssh_client.py    # paramiko-based SSH/SFTP client
├── drivers/
│   ├── base.py          # ResourceDriver / WsnDriver ABCs
│   ├── m3.py            # M3 ARM node driver
│   ├── a8.py            # A8 Linux node driver
│   └── custom.py        # Custom/unknown hardware driver
├── managers/
│   ├── experiment_manager.py         # Parallel start/stop via ThreadPoolExecutor
│   ├── nodes_manager.py              # Parallel node command dispatch
│   ├── firewall_manager.py           # iptables rule generation and SSH apply
│   ├── script_run_manager.py         # User script upload and lifecycle
│   └── linux_distribution_manager.py # A8 Linux image distribution
├── services/
│   ├── driver_registry.py   # OAR API-based driver discovery
│   ├── experiment_dao.py     # Filesystem persistence for experiment state
│   ├── experiment_service.py # High-level experiment orchestration
│   └── nodes_service.py      # High-level node command orchestration
├── routers/
│   ├── experiments.py   # /experiments endpoints
│   └── nodes.py         # /nodes endpoints
└── main.py
```

## API Endpoints

### Experiments

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/experiments/{exp_id}` | Start experiment (multipart: JSON + firmware) |
| `DELETE` | `/experiments/{exp_id}` | Stop experiment |
| `POST` | `/experiments/{exp_id}/script` | Run user script |
| `PUT` | `/experiments/{exp_id}` | Kill user script |
| `GET` | `/experiments/{exp_id}` | Get script status |

### Nodes

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/nodes?cmd=<cmd>` | Send command (start/stop/reset/debug-start/debug-stop/update-idle/cn-reset/profile-reset) |
| `POST` | `/nodes/update` | Flash firmware on open nodes |
| `POST` | `/nodes/cn-update` | Flash firmware on control nodes |
| `POST` | `/nodes/profile` | Update monitoring profile |
| `PUT` | `/nodes` | Reload node properties from OAR |

### Health

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | Health check |

## Configuration

Settings are loaded from environment variables or a `.env` file. Required
variables:

| Variable | Description |
|----------|-------------|
| `SITE` | Site name (e.g. `grenoble`) |
| `DNS_DOMAIN` | DNS domain (e.g. `iot-lab.info`) |
| `OAR_API_URL` | OAR API base URL |
| `HOST_SSH` | SSH host for firewall/script management |
| `USER_SSH` | SSH username |
| `HOST_NFS` | NFS host for A8 Linux image distribution |
| `HOST_POWER` | Site host of the power command of the open Linux nodes without gateway, OAR `gw_type` `none` (`cycle <node>`, forced command of the key), empty: none |
| `POWER_SSH_USER`, `POWER_SSH_PORT` | Account and ssh port of the power command (`root`, `2222`) |
| `POWER_BOOT_TIMEOUT` | Seconds to wait for a node without gateway to answer after its power cycle, at the start and at the stop (`240`) |
| `POWER_BOOT_DELAY` | Seconds without any packet to a node without gateway after its power cycle, before waiting for it (`150`): packets received while U-Boot hands over to Linux may hang the Jetson boot |
| `POWER_BOOT_TIMEOUTS`, `POWER_BOOT_DELAYS` | Per archi values of the two above, `<archi>:<seconds>,...` (e.g. `jetson-nano:150,rpi4:10`), the others get the defaults |
| `EXPERIMENTS_HOME_PATH` | Path for experiment state files |
| `USERS_HOME_PATH` | Path for user home directories |
| `FIRMWARES_PATH` | Path for firmware storage |

Optional variables with defaults:

| Variable | Default | Description |
|----------|---------|-------------|
| `SSH_PORT` | `2222` | SSH port |
| `API_PORT` | `8080` | Listening port |
| `LOG_LEVEL` | `INFO` | Level of the application loggers |
| `USERS_GID` | `2000` | Numeric gid of the users group (senslab) set on the experiment directories created in the users' homes; numeric so that the container needs no LDAP NSS |
| `NETWORK_INTERFACE` | `eth0` | Network interface for iptables |
| `API_PREFIX` | `/eh` | URL prefix the API is served under, like the Java version (the testbed manager must use it in `SITEMANAGER_URLS`) |
| `SCRIPT_TOOLS_PATH` | `/opt/script_tools/` | Path to script tools |
| `SCRIPT_RUN_PATH` | `/var/lib/script_tools/` | Base path for run_script |

## Deployment

### Docker

The image is published as `fitiotlab/iot-lab-site-manager`. Build and push it
from a checkout:

```sh
docker build -t fitiotlab/iot-lab-site-manager:latest .
docker push fitiotlab/iot-lab-site-manager:latest
```

Run it with the settings in `.env` (see `.env.example`):

```sh
cp .env.example .env && $EDITOR .env
docker compose up -d
```

The container runs as uid 1000 (`senslabeh` on the sites) with the users group
(`USERS_GID`) as supplementary group: the gateways write the experiment files
over NFS squashed to uid 1000, so the experiment directories created by the
site manager must belong to that uid, and they are given to the users group.
The ssh key directory and the experiments data directory must therefore be
owned by uid 1000. The bind mounts of `docker-compose.yml` must match the
paths in `.env`:

| Mount | Setting |
|---|---|
| `/var/lib/iotlab` | `EXPERIMENTS_HOME_PATH=/var/lib/iotlab/experiments` |
| `/senslab/users` (users' homes, NFS export of the site) | `USERS_HOME_PATH=/senslab/users/` |
| `/home/<USER_SSH>/.ssh` (ssh key, read-only) | key path derived from `USER_SSH` |

The API is served under `API_PREFIX` (`/eh`), the prefix the testbed manager
uses in `SITEMANAGER_URLS` (`<site>:http://<host>:8080/eh/`).

On the IoT-LAB infrastructure the service is deployed by the
`site/host/configure_site_manager` and `site/host/configure_docker` roles of
the `iot-lab-install` repository, which render the env file and the compose
service from the site inventory.

### systemd (bare metal / VM)

`iot-lab-site-manager.service` runs the same command from a virtualenv in
`/opt/iot-lab-site-manager` with `/etc/iotlab/site-manager.env`.

## Development

Install [Hatch](https://hatch.pypa.io/):

```bash
pip install hatch
```

Run tests with coverage:

```bash
hatch run pytest tests/
```

Lint and format:

```bash
hatch fmt
```

Run the server locally (requires a valid `.env`):

```bash
hatch run uvicorn app.main:app --reload
```

## Dependencies

- **FastAPI** — web framework
- **uvicorn** — ASGI server
- **pydantic / pydantic-settings** — settings and schema validation
- **httpx** — sync HTTP client for gateway REST APIs
- **paramiko** — SSH/SFTP client
- **python-multipart** — multipart file upload support
