# TraceChain API

A supply chain traceability backend for smart electricity meters. Tracks individual meters from factory floor to field installation through a cryptographically secured chain of custody spanning meter boxes, containers, sealed shipments, trucks, and multi-checkpoint trips.

Built with **FastAPI** and **SQLAlchemy**, deployed on **Render** with **PostgreSQL**.

**Live API:** https://tracechain-api-dapc.onrender.com

---

## Table of Contents

- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Database Schema](#database-schema)
- [API Endpoints](#api-endpoints)
- [Authentication and Authorization](#authentication-and-authorization)
- [Core Modules](#core-modules)
- [Project Structure](#project-structure)
- [Setup and Installation](#setup-and-installation)
- [Environment Variables](#environment-variables)
- [Deployment](#deployment)
- [Test Credentials](#test-credentials)

---

## Architecture

```
                                    TraceChain System Architecture

    +------------------+       +------------------+       +---------------------------+
    |   Admin Panel    |       |   Mobile PWA     |       |   Dashboard Viewer        |
    |   (React SPA)    |       |   (React PWA)    |       |   (Static HTML/JS)        |
    |   Port 5173      |       |   Port 5175      |       |                           |
    +--------+---------+       +--------+---------+       +------------+--------------+
             |                          |                              |
             |        HTTPS / REST      |                              |
             +--------------------------+------------------------------+
                                        |
                              +---------v----------+
                              |                    |
                              |   FastAPI Server   |
                              |   (Uvicorn)        |
                              |   Port 8000        |
                              |                    |
                              +---------+----------+
                                        |
          +-----------------------------+-----------------------------+
          |                             |                             |
+---------v---------+    +--------------v-----------+    +------------v-----------+
|                   |    |                          |    |                        |
|  Auth Middleware   |    |  Route Handlers          |    |  Automation Engine     |
|  JWT + RBAC       |    |  13 Route Modules         |    |  Scan Processing       |
|  9 User Roles     |    |  90+ Endpoints            |    |  Checkpoint Matching   |
|                   |    |                          |    |  Alert Generation      |
+---------+---------+    +--------------+-----------+    +------------+-----------+
          |                             |                             |
          +-----------------------------+-----------------------------+
                                        |
                              +---------v----------+
                              |                    |
                              |   SQLAlchemy ORM   |
                              |   18 Models        |
                              |                    |
                              +---------+----------+
                                        |
                         +--------------+--------------+
                         |                             |
               +---------v---------+        +----------v----------+
               |   PostgreSQL      |        |   SQLite            |
               |   (Production)    |        |   (Development)     |
               +-------------------+        +---------------------+


                              Data Flow: Scan Operation

    +------------+     +-------------+     +--------------+     +---------------+
    |  Operator  | --> |  QR Scan    | --> |  Validate    | --> |  Find Active  |
    |  (Mobile)  |     |  Camera/    |     |  QR Format   |     |  Trip for     |
    |            |     |  Manual     |     |  + Type      |     |  Container    |
    +------------+     +-------------+     +--------------+     +-------+-------+
                                                                        |
    +------------+     +-------------+     +--------------+     +-------v-------+
    |  Dashboard | <-- |  Generate   | <-- |  Create Scan | <-- |  Match GPS to |
    |  Updated   |     |  Alerts if  |     |  Record +    |     |  Checkpoint   |
    |            |     |  Anomaly    |     |  Link Trip   |     |  (Haversine)  |
    +------------+     +-------------+     +--------------+     +---------------+


                              Entity Hierarchy

                            +-------------+
                            |   Meter     |
                            | (Individual |
                            |  unit)      |
                            +------+------+
                                   |
                            +------v------+
                            |  Meter Box  |
                            | (Packing    |
                            |  unit)      |
                            +------+------+
                                   |
                            +------v------+      +-----------------+
                            |  Container  |----->|  Container Seal |
                            | (Shipping   |      |  (Crypto hash)  |
                            |  unit)      |      +-----------------+
                            +------+------+
                                   |
                            +------v------+
                            |   Truck     |
                            | (Transport  |
                            |  unit)      |
                            +------+------+
                                   |
                            +------v------+
                            |   Trip      |----> Checkpoints
                            | (Journey)   |----> Container Scans
                            +-------------+----> Meter Verifications
```

---

## Tech Stack

| Layer              | Technology                          |
|--------------------|-------------------------------------|
| Framework          | FastAPI 0.100+                      |
| ASGI Server        | Uvicorn                             |
| ORM                | SQLAlchemy 2.0                      |
| Database           | PostgreSQL (production), SQLite (dev)|
| Authentication     | python-jose (JWT HS256)             |
| Password Hashing   | passlib + bcrypt                    |
| Validation         | Pydantic v2                         |
| QR Cryptography    | HMAC-based seal hashing             |
| Deployment         | Render                              |

---

## Database Schema

18 tables organized in a hierarchical supply chain model:

| Table                | Purpose                                                |
|----------------------|--------------------------------------------------------|
| `users`              | User accounts with role and permissions                |
| `user_location_map`  | Many-to-many: users assigned to locations              |
| `locations`          | Physical sites (factory, warehouse, checkpoint, store) |
| `meters`             | Individual smart meter units with serial and QR        |
| `meter_boxes`        | Packing units containing meters                        |
| `containers`         | Shipping containers holding meter boxes                |
| `container_meter_map`| Meters assigned to containers                          |
| `container_box_map`  | Meter boxes assigned to containers                     |
| `container_seals`    | Cryptographic tamper-evident seals on containers       |
| `trucks`             | Transport vehicles with driver info                    |
| `truck_container_map`| Containers loaded onto trucks                          |
| `trips`              | End-to-end journeys with status lifecycle              |
| `trip_container_map` | Containers assigned to trips                           |
| `trip_checkpoints`   | Ordered waypoints a trip must pass through             |
| `container_scans`    | QR scan records at checkpoints                         |
| `meter_verifications`| Individual meter presence confirmations                |
| `meter_events`       | Full lifecycle event log per meter                     |
| `alerts`             | Anomaly and tamper alerts                              |

---

## API Endpoints

13 route modules exposing 90+ endpoints:

### Auth (`/api/auth`)
| Method | Endpoint     | Description            |
|--------|-------------|------------------------|
| POST   | `/login`    | Authenticate, get JWT  |
| POST   | `/register` | Create new user        |

### Meters (`/api/meters`)
| Method | Endpoint          | Description                    |
|--------|-------------------|--------------------------------|
| GET    | `/`               | List all meters (filterable)   |
| GET    | `/{meter_id}`     | Meter detail with full history |
| POST   | `/`               | Create meter                   |
| PUT    | `/{meter_id}`     | Update meter                   |
| DELETE | `/{meter_id}`     | Delete meter                   |
| GET    | `/{meter_id}/qr`  | Generate QR code image         |
| POST   | `/bulk-import`    | CSV bulk import                |
| GET    | `/export/csv`     | Export all meters as CSV       |
| POST   | `/export-qrs`     | Batch QR code generation       |

### Meter Boxes (`/api/meter-boxes`)
| Method | Endpoint          | Description                    |
|--------|-------------------|--------------------------------|
| GET    | `/`               | List meter boxes               |
| GET    | `/{box_id}`       | Box detail with meters         |
| POST   | `/`               | Create meter box               |
| POST   | `/bulk-pack`      | Auto-pack meters into boxes    |
| PUT    | `/{box_id}`       | Update box                     |
| DELETE | `/{box_id}`       | Delete box                     |
| GET    | `/{box_id}/qr`    | QR code for box                |
| GET    | `/export/csv`     | Export boxes as CSV            |
| POST   | `/{box_id}/verify`| Verify box contents            |

### Containers (`/api/containers`)
| Method | Endpoint              | Description              |
|--------|-----------------------|--------------------------|
| GET    | `/`                   | List containers          |
| GET    | `/{container_id}`     | Container detail         |
| POST   | `/`                   | Create container         |
| PUT    | `/{container_id}`     | Update container         |
| DELETE | `/{container_id}`     | Delete container         |
| GET    | `/{container_id}/qr`  | QR code for container    |
| GET    | `/export/csv`         | Export as CSV            |

### Container Seals (`/api/container-seals`)
| Method | Endpoint    | Description                        |
|--------|------------|------------------------------------|
| GET    | `/`        | List all seals                     |
| POST   | `/`        | Create seal with crypto hash       |
| POST   | `/verify`  | Verify seal integrity              |
| POST   | `/break`   | Break seal (audit logged)          |
| GET    | `/{id}`    | Seal detail                        |

### Trucks (`/api/trucks`)
| Method | Endpoint            | Description              |
|--------|---------------------|--------------------------|
| GET    | `/`                 | List trucks              |
| GET    | `/{truck_id}`       | Truck detail             |
| POST   | `/`                 | Create truck             |
| PUT    | `/{truck_id}`       | Update truck             |
| DELETE | `/{truck_id}`       | Delete truck             |
| GET    | `/{truck_id}/qr`    | QR code for truck        |
| GET    | `/{id}/containers`  | Containers on truck      |
| GET    | `/export/csv`       | Export as CSV            |

### Assignments (`/api/assignments`)
| Method | Endpoint                        | Description                |
|--------|---------------------------------|----------------------------|
| POST   | `/meters-to-container`          | Assign meters to container |
| POST   | `/unassign-meters`              | Remove meter assignments   |
| POST   | `/containers-to-truck`          | Load containers on truck   |
| POST   | `/unassign-containers`          | Unload containers          |
| POST   | `/boxes-to-container`           | Assign boxes to container  |
| POST   | `/unassign-boxes`               | Remove box assignments     |
| GET    | `/meters-in-container/{id}`     | List meters in container   |
| GET    | `/containers-on-truck/{id}`     | List containers on truck   |
| GET    | `/boxes-in-container/{id}`      | List boxes in container    |

### Trips (`/api/trips`)
| Method | Endpoint                          | Description                    |
|--------|-----------------------------------|--------------------------------|
| GET    | `/`                               | List all trips (filterable)    |
| GET    | `/active/list`                    | Active trips with live data    |
| GET    | `/{trip_id}`                      | Trip detail                    |
| POST   | `/`                               | Create trip with checkpoints   |
| PUT    | `/{trip_id}`                      | Update trip                    |
| DELETE | `/{trip_id}`                      | Delete trip                    |
| POST   | `/{trip_id}/start`                | Start trip                     |
| POST   | `/{trip_id}/end`                  | Complete trip                  |
| POST   | `/{trip_id}/cancel`               | Cancel trip                    |
| GET    | `/{trip_id}/containers`           | Containers in trip             |
| POST   | `/{trip_id}/containers`           | Add containers to trip         |
| DELETE | `/{trip_id}/containers/{id}`      | Remove container from trip     |
| GET    | `/{trip_id}/live`                 | Live trip status               |
| GET    | `/{trip_id}/checkpoints`          | Checkpoint list                |
| POST   | `/{trip_id}/checkin/{cp_id}`      | Check in at checkpoint         |
| GET    | `/{trip_id}/verification`         | Verification summary           |

### Events (`/api/events`)
| Method | Endpoint                         | Description                    |
|--------|----------------------------------|--------------------------------|
| POST   | `/container-scan`                | Scan container QR at location  |
| POST   | `/meter-verify/{scan_id}`        | Verify meter in scanned container |
| GET    | `/container-scan/{scan_id}`      | Scan status with meter progress|
| POST   | `/`                              | Create manual event            |
| POST   | `/scan`                          | Legacy scan endpoint           |
| GET    | `/timeline/{meter_id}`           | Full meter lifecycle timeline  |
| GET    | `/`                              | List all events                |

### Dashboard (`/api/dashboard`)
| Method | Endpoint          | Description                    |
|--------|-------------------|--------------------------------|
| GET    | `/stats`          | Aggregated counts and metrics  |
| GET    | `/recent-events`  | Latest events across system    |
| GET    | `/recent-alerts`  | Latest alerts                  |
| GET    | `/active-trips`   | Active trips with progress     |

### Users (`/api/users`)
| Method | Endpoint              | Description                |
|--------|-----------------------|----------------------------|
| GET    | `/`                   | List all users             |
| GET    | `/me`                 | Current user profile       |
| GET    | `/{user_id}`          | User detail                |
| POST   | `/`                   | Create user                |
| PUT    | `/{user_id}`          | Update user                |
| DELETE | `/{user_id}`          | Delete user                |
| POST   | `/{user_id}/locations`| Assign locations to user   |
| GET    | `/{user_id}/locations`| User's assigned locations  |

### Locations (`/api/locations`)
| Method | Endpoint          | Description            |
|--------|-------------------|------------------------|
| GET    | `/`               | List locations         |
| GET    | `/{location_id}`  | Location detail        |
| POST   | `/`               | Create location        |
| PUT    | `/{location_id}`  | Update location        |
| DELETE | `/{location_id}`  | Delete location        |
| GET    | `/types/list`     | Available location types|

### Alerts (`/api/alerts`)
| Method | Endpoint            | Description            |
|--------|---------------------|------------------------|
| GET    | `/`                 | List all alerts        |
| GET    | `/open`             | Open/unresolved alerts |
| GET    | `/{alert_id}`       | Alert detail           |
| POST   | `/{alert_id}/resolve`| Resolve alert         |
| POST   | `/check`            | Trigger anomaly check  |
| DELETE | `/{alert_id}`       | Delete alert           |

---

## Authentication and Authorization

- **JWT Tokens** -- HS256-signed, issued on login, included as `Authorization: Bearer <token>` header
- **Password Storage** -- bcrypt hashing with automatic salt
- **9 Roles:**

| Role                  | Access Level                                    |
|-----------------------|-------------------------------------------------|
| `super_admin`         | Full system access                              |
| `factory_operator`    | Meter creation, packing, QR generation          |
| `warehouse_operator`  | Container loading, seal management              |
| `checkpoint_operator` | Container scanning, meter verification          |
| `field_store_manager` | Receiving and inventory at destination           |
| `field_technician`    | Meter installation and field events             |
| `auditor`             | Read-only access across all modules             |
| `logistics_manager`   | Trip creation, truck and route management       |
| `dispatch_coordinator`| Assignment operations                           |

- **Location-Scoped Access** -- Users can be assigned to specific locations, restricting their operational scope
- **Granular Permissions** -- JSON-based permission flags per user (can_pack, can_dispatch, can_scan, etc.)

---

## Core Modules

### Automation Engine (`automation.py`)
Processes container scans and drives the trip lifecycle:
- Matches scanned GPS coordinates to the nearest pending checkpoint using Haversine distance
- Automatically transitions trip status: PLANNED -> STARTED -> IN_TRANSIT -> COMPLETED
- Detects duplicate scans and returns existing records
- Generates alerts for off-route scans, skipped checkpoints, and timing anomalies

### Cryptographic QR (`crypto_qr.py`)
- Generates unique QR codes for meters, boxes, containers, and trucks
- Creates HMAC-based seal hashes for container seals
- Seal verification detects any tampering with container contents

### Alert System (`alerts.py`)
- Automated anomaly detection: seal breaches, route deviations, delayed checkpoints
- Manual alert creation and resolution workflow
- Severity levels and categorized alert types

---

## Project Structure

```
backend/
  main.py              -- Application entry point, middleware, route registration
  models.py            -- SQLAlchemy ORM models (18 tables)
  schemas.py           -- Pydantic request/response schemas
  db.py                -- Database engine and session configuration
  auth.py              -- JWT creation, verification, role-based dependencies
  automation.py        -- Scan processing, checkpoint matching, trip transitions
  crypto_qr.py         -- QR code generation, HMAC seal hashing
  alerts.py            -- Alert detection and management logic
  utils.py             -- Haversine distance, helper functions
  seed.py              -- Database seeder with realistic test data
  requirements.txt     -- Python dependencies
  Procfile             -- Render/Heroku process definition
  render.yaml          -- Render deployment configuration
  routes/
    auth_routes.py     -- Login, registration
    meters.py          -- Meter CRUD, QR, CSV import/export
    meter_boxes.py     -- Box CRUD, bulk-pack, QR verification
    containers.py      -- Container CRUD, QR
    container_seals.py -- Seal create, verify, break
    trucks.py          -- Truck CRUD, QR
    assignments.py     -- Entity assignment operations
    trips.py           -- Trip lifecycle, checkpoints, verification
    events.py          -- Container scan, meter verify, timeline
    dashboard.py       -- Aggregated stats, events, alerts, trips
    users.py           -- User CRUD, location assignments
    locations.py       -- Location CRUD
    alerts_routes.py   -- Alert CRUD, resolution
```

---

## Setup and Installation

### Prerequisites
- Python 3.10+
- PostgreSQL (production) or SQLite (development, auto-configured)

### Local Development

```bash
# Clone repository
git clone https://github.com/gitruntime/trace-chain-backend.git
cd trace-chain-backend

# Create virtual environment
python -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run development server (SQLite, no config needed)
uvicorn main:app --host 0.0.0.0 --port 8000 --reload

# Seed test data
python seed.py
```

The API will be available at `http://localhost:8000`. Interactive docs at `http://localhost:8000/docs`.

### Database

- **Development:** SQLite is used automatically when no `DATABASE_URL` is set. The database file `tracechain.db` is created in the project root.
- **Production:** Set `DATABASE_URL` to a PostgreSQL connection string. The application includes an auto-migration system that detects and adds missing columns on startup.

---

## Environment Variables

| Variable       | Required | Description                              | Default                    |
|----------------|----------|------------------------------------------|----------------------------|
| `DATABASE_URL` | No       | PostgreSQL connection string             | SQLite (local file)        |
| `SECRET_KEY`   | No       | JWT signing secret                       | Built-in dev key           |
| `CORS_ORIGINS` | No       | Comma-separated allowed origins          | localhost:5173,5174,5175   |
| `ENVIRONMENT`  | No       | `production` or `development`            | development                |
| `PORT`         | No       | Server port (set by Render automatically)| 8000                       |

---

## Deployment

### Render (Current Production)

The repository includes `render.yaml` for one-click deployment:

1. Connect GitHub repository to Render
2. Set Root Directory to the project root
3. Render reads `render.yaml` and provisions the web service
4. Set `DATABASE_URL` from Render PostgreSQL addon
5. The auto-migration system handles schema updates on each deploy

### Manual Deployment

```bash
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port $PORT
```

---

## Test Credentials

The seed script creates these accounts for testing:

| Username          | Password       | Role                  |
|-------------------|----------------|-----------------------|
| `admin`           | `admin123`     | super_admin           |
| `factory_user`    | `factory123`   | factory_operator      |
| `warehouse_user`  | `warehouse123` | warehouse_operator    |
| `checkpoint_user` | `checkpoint123`| checkpoint_operator   |
| `store_user`      | `store123`     | field_store_manager   |
| `technician`      | `tech123`      | field_technician      |
| `auditor`         | `audit123`     | auditor               |

Run `python seed.py` to populate test data, or call `POST /api/seed` on a running instance.

---

## License

This project was built for the Instinct Hackathon 2026.
