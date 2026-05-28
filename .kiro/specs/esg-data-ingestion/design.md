# ESG Data Ingestion — Design Document

## Overview

This document describes the technical design for the ESG Data Ingestion and Analyst Review system. The system ingests CSV exports from three corporate data sources (SAP fuel, utility electricity, corporate travel), normalises the data, flags quality issues, and routes records through an analyst approval workflow with a full, immutable audit trail.

The stack is intentionally simple and synchronous:

- **Backend**: Django 4.x + Django REST Framework + PostgreSQL
- **Frontend**: React + Vite + Tailwind CSS
- **No** Celery, Redis, Kafka, or microservices — ingestion runs in-process on the HTTP request thread

Key design priorities, in order:

1. **Auditability** — every state change is logged immutably
2. **Tenant isolation** — all data is scoped to a tenant at the queryset layer
3. **Traceability** — every NormalizedRecord links back to its RawRecord and original CSV row
4. **Simplicity** — synchronous pipeline, single Django app, no external queues

---

## Architecture

### High-Level Component Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                        Browser (React + Vite)                   │
│  ┌──────────────┐  ┌──────────────────┐  ┌───────────────────┐  │
│  │  UploadPage  │  │  RecordsTable    │  │ RecordDetailPanel │  │
│  └──────┬───────┘  └────────┬─────────┘  └────────┬──────────┘  │
│         │                   │                      │             │
└─────────┼───────────────────┼──────────────────────┼─────────────┘
          │  HTTP/JSON        │                      │
          ▼                   ▼                      ▼
┌─────────────────────────────────────────────────────────────────┐
│                  Django REST Framework (API Layer)               │
│  ┌────────────────┐  ┌──────────────────┐  ┌─────────────────┐  │
│  │ UploadViewSet  │  │ RecordViewSet    │  │  IssueViewSet   │  │
│  └───────┬────────┘  └────────┬─────────┘  └────────┬────────┘  │
│          │                    │                      │           │
│          ▼                    ▼                      ▼           │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │                   Service / Pipeline Layer                │   │
│  │  IngestionPipeline  │  NormalizerFactory  │  AuditService │   │
│  └──────────────────────────────────────────────────────────┘   │
│          │                                                        │
│          ▼                                                        │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │                    Django ORM + Models                    │   │
│  │  TenantScopedManager enforced on every queryset           │   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
          │
          ▼
┌─────────────────────┐
│     PostgreSQL       │
│  (single database)   │
└─────────────────────┘
```

### CSV Upload Request Flow

```
Client                  API Layer              Pipeline Layer           Database
  │                        │                        │                      │
  │  POST /api/upload/sap  │                        │                      │
  │  (multipart/form-data) │                        │                      │
  │───────────────────────>│                        │                      │
  │                        │ validate encoding,     │                      │
  │                        │ size, row count        │                      │
  │                        │ create Upload(pending) │                      │
  │                        │───────────────────────────────────────────>  │
  │                        │ set status=processing  │                      │
  │                        │───────────────────────────────────────────>  │
  │  202 {upload_id, ...}  │                        │                      │
  │<───────────────────────│                        │                      │
  │                        │ run_pipeline(upload)   │                      │
  │                        │───────────────────────>│                      │
  │                        │                        │ parse CSV rows       │
  │                        │                        │ create RawRecords ──>│
  │                        │                        │ normalize each row   │
  │                        │                        │ create NormalizedRec>│
  │                        │                        │ run quality checks   │
  │                        │                        │ create ReviewIssues─>│
  │                        │                        │ create AuditLog ────>│
  │                        │                        │ set upload.status    │
  │                        │                        │  = completed ───────>│
  │                        │<───────────────────────│                      │
```

---

## Database Schema

All tables include a `tenant_id` foreign key. The `TenantScopedManager` (described in the Multi-Tenancy section) ensures every queryset is automatically filtered by the current request's tenant.

### Tenant

```sql
CREATE TABLE tenant (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        VARCHAR(255) NOT NULL,
    slug        VARCHAR(100) NOT NULL UNIQUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

| Field | Type | Constraints |
|---|---|---|
| id | UUID | PK, auto-generated |
| name | VARCHAR(255) | NOT NULL |
| slug | VARCHAR(100) | NOT NULL, UNIQUE |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |

### Upload

```sql
CREATE TABLE upload (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL REFERENCES tenant(id),
    source_type       VARCHAR(20) NOT NULL CHECK (source_type IN ('sap','utility','travel')),
    filename          VARCHAR(500) NOT NULL,
    status            VARCHAR(20) NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','processing','completed','failed')),
    uploader          VARCHAR(255) NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    row_count         INTEGER,
    normalized_count  INTEGER,
    issue_count       INTEGER,
    error_message     TEXT
);
```

| Field | Type | Notes |
|---|---|---|
| id | UUID | PK |
| tenant_id | UUID FK | NOT NULL |
| source_type | VARCHAR(20) | sap / utility / travel |
| filename | VARCHAR(500) | original filename as uploaded |
| status | VARCHAR(20) | pending → processing → completed / failed |
| uploader | VARCHAR(255) | username of authenticated user |
| created_at | TIMESTAMPTZ | upload submission time |
| updated_at | TIMESTAMPTZ | last status change time |
| row_count | INTEGER | nullable until completed |
| normalized_count | INTEGER | nullable until completed |
| issue_count | INTEGER | nullable until completed |
| error_message | TEXT | set only on failed uploads |

### RawRecord

Immutable. Written once during ingestion; never updated or deleted.

```sql
CREATE TABLE raw_record (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    upload_id   UUID NOT NULL REFERENCES upload(id) ON DELETE CASCADE,
    tenant_id   UUID NOT NULL REFERENCES tenant(id),
    row_index   INTEGER NOT NULL,  -- 1-based row number within the CSV
    raw_data    JSONB NOT NULL,    -- full row keyed by column header
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (upload_id, row_index)
);
```

| Field | Type | Notes |
|---|---|---|
| id | UUID | PK |
| upload_id | UUID FK | parent Upload |
| tenant_id | UUID FK | denormalised for fast tenant scoping |
| row_index | INTEGER | 1-based, unique within upload |
| raw_data | JSONB | verbatim column values from CSV row |
| created_at | TIMESTAMPTZ | creation time |

Immutability is enforced at the application layer: no `UPDATE` or `DELETE` is ever issued against this table. A database-level trigger can optionally enforce this (see Audit Log Design).

### NormalizedRecord

```sql
CREATE TABLE normalized_record (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    raw_record_id        UUID NOT NULL REFERENCES raw_record(id),
    upload_id            UUID NOT NULL REFERENCES upload(id),
    tenant_id            UUID NOT NULL REFERENCES tenant(id),
    source_type          VARCHAR(20) NOT NULL,
    normalization_status VARCHAR(30) NOT NULL
                           CHECK (normalization_status IN
                             ('clean','normalized_with_warnings','failed')),
    approval_status      VARCHAR(20) NOT NULL DEFAULT 'pending'
                           CHECK (approval_status IN
                             ('pending','approved','rejected','locked')),
    date                 DATE,
    quantity             NUMERIC(18,6),
    quantity_unit        VARCHAR(50),
    original_quantity    NUMERIC(18,6),
    original_unit        VARCHAR(50),
    co2e_kg              NUMERIC(18,6),
    site_location        VARCHAR(500),
    extra_fields         JSONB NOT NULL DEFAULT '{}',
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

| Field | Type | Notes |
|---|---|---|
| id | UUID | PK |
| raw_record_id | UUID FK | source RawRecord |
| upload_id | UUID FK | denormalised for filtering |
| tenant_id | UUID FK | denormalised for tenant scoping |
| source_type | VARCHAR(20) | sap / utility / travel |
| normalization_status | VARCHAR(30) | clean / normalized_with_warnings / failed |
| approval_status | VARCHAR(20) | pending / approved / rejected / locked |
| date | DATE | ISO 8601 canonical date |
| quantity | NUMERIC(18,6) | canonical unit quantity |
| quantity_unit | VARCHAR(50) | canonical unit label (e.g. liters, kWh, km) |
| original_quantity | NUMERIC(18,6) | pre-conversion value (null if already canonical) |
| original_unit | VARCHAR(50) | pre-conversion unit (null if already canonical) |
| co2e_kg | NUMERIC(18,6) | CO₂e in kilograms |
| site_location | VARCHAR(500) | site/location identifier |
| extra_fields | JSONB | source-specific fields (fuel_type, meter_id, traveler_id, etc.) |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | updated on every edit |

`original_quantity` and `original_unit` are always set together or both null — a CHECK constraint enforces this:

```sql
CONSTRAINT original_pair CHECK (
    (original_quantity IS NULL) = (original_unit IS NULL)
)
```

### ReviewIssue

```sql
CREATE TABLE review_issue (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    normalized_record_id  UUID NOT NULL REFERENCES normalized_record(id),
    tenant_id             UUID NOT NULL REFERENCES tenant(id),
    issue_type            VARCHAR(30) NOT NULL
                            CHECK (issue_type IN (
                              'missing_field','suspicious_value','statistical_outlier',
                              'malformed_date','duplicate_row','normalization_failure')),
    severity              VARCHAR(10) NOT NULL CHECK (severity IN ('warning','error')),
    field_name            VARCHAR(100),
    raw_value             TEXT,
    description           TEXT NOT NULL,
    status                VARCHAR(20) NOT NULL DEFAULT 'open'
                            CHECK (status IN ('open','resolved')),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

| Field | Type | Notes |
|---|---|---|
| id | UUID | PK |
| normalized_record_id | UUID FK | parent NormalizedRecord |
| tenant_id | UUID FK | denormalised for tenant scoping |
| issue_type | VARCHAR(30) | see CHECK constraint above |
| severity | VARCHAR(10) | warning / error |
| field_name | VARCHAR(100) | affected field name (nullable for row-level issues) |
| raw_value | TEXT | the raw value that triggered the issue |
| description | TEXT | human-readable explanation |
| status | VARCHAR(20) | open / resolved |
| created_at | TIMESTAMPTZ | |

### Approval

```sql
CREATE TABLE approval (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    normalized_record_id  UUID NOT NULL REFERENCES normalized_record(id),
    tenant_id             UUID NOT NULL REFERENCES tenant(id),
    analyst               VARCHAR(255) NOT NULL,
    decision              VARCHAR(20) NOT NULL CHECK (decision IN ('approved','rejected')),
    reason                TEXT,
    notes                 TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT rejection_requires_reason CHECK (
        decision != 'rejected' OR (reason IS NOT NULL AND length(reason) >= 10)
    )
);
```

| Field | Type | Notes |
|---|---|---|
| id | UUID | PK |
| normalized_record_id | UUID FK | the record being decided on |
| tenant_id | UUID FK | denormalised |
| analyst | VARCHAR(255) | username of the deciding analyst |
| decision | VARCHAR(20) | approved / rejected |
| reason | TEXT | required for rejections (min 10 chars), optional for approvals |
| notes | TEXT | optional free-text notes |
| created_at | TIMESTAMPTZ | decision timestamp |

### AuditLog

Insert-only. No `UPDATE` or `DELETE` is ever issued. A database-level trigger enforces this.

```sql
CREATE TABLE audit_log (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id    UUID NOT NULL REFERENCES tenant(id),
    actor        VARCHAR(255) NOT NULL,
    action_type  VARCHAR(50) NOT NULL,
    entity_type  VARCHAR(50) NOT NULL,
    entity_id    UUID NOT NULL,
    timestamp    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    snapshot     JSONB NOT NULL DEFAULT '{}'
);

-- Immutability trigger
CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_log rows are immutable';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER audit_log_immutable
BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();
```

| Field | Type | Notes |
|---|---|---|
| id | UUID | PK |
| tenant_id | UUID FK | |
| actor | VARCHAR(255) | username or 'system' for pipeline actions |
| action_type | VARCHAR(50) | upload_created, normalization_completed, record_edited, record_approved, record_rejected, record_locked |
| entity_type | VARCHAR(50) | Upload, NormalizedRecord, etc. |
| entity_id | UUID | ID of the affected entity |
| timestamp | TIMESTAMPTZ | event time |
| snapshot | JSONB | before/after field values relevant to the action |

---

## API Design

All endpoints are prefixed with `/api/`. All responses are JSON. Authentication is assumed (session or token); the authenticated user's tenant is resolved from the request context.

### Upload Endpoints

#### `POST /api/upload/sap`
#### `POST /api/upload/utility`
#### `POST /api/upload/travel`

**Request** — `multipart/form-data`

| Field | Type | Required |
|---|---|---|
| file | File | Yes — CSV file, max 50 MB |

**Success Response — 202 Accepted**

```json
{
  "upload_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "status": "processing",
  "filename": "sap_fuel_export_2024_q1.csv",
  "source_type": "sap",
  "created_at": "2024-03-15T09:30:00Z"
}
```

**Error Responses**

| Status | Condition |
|---|---|
| 400 | File is not valid UTF-8 |
| 400 | File has zero data rows |
| 400 | File exceeds 50 MB |
| 400 | Missing required columns for source type |
| 422 | File is not a valid CSV |

```json
{
  "error": "invalid_encoding",
  "message": "The uploaded file is not valid UTF-8 encoded text."
}
```

---

### Records Endpoints

#### `GET /api/records`

Returns a paginated list of NormalizedRecords for the authenticated tenant.

**Query Parameters**

| Parameter | Type | Description |
|---|---|---|
| page | integer | Page number (default: 1) |
| page_size | integer | Records per page (default: 50, max: 200) |
| source_type | string | Filter: sap / utility / travel |
| upload_id | UUID | Filter by upload |
| normalization_status | string | Filter: clean / normalized_with_warnings / failed |
| approval_status | string | Filter: pending / approved / rejected / locked |
| has_issues | boolean | Filter: true returns only records with open issues |
| ordering | string | Column to sort by, prefix `-` for descending (e.g. `-date`) |

**Response — 200 OK**

```json
{
  "count": 1250,
  "next": "/api/records?page=2",
  "previous": null,
  "results": [
    {
      "id": "...",
      "source_type": "sap",
      "date": "2024-01-15",
      "quantity": 450.0,
      "quantity_unit": "liters",
      "site_location": "Site-A",
      "co2e_kg": 1206.0,
      "normalization_status": "normalized_with_warnings",
      "approval_status": "pending",
      "has_errors": false,
      "issue_count": 1,
      "upload_id": "...",
      "issues": [
        {
          "id": "...",
          "issue_type": "suspicious_value",
          "severity": "warning",
          "field_name": "quantity",
          "raw_value": "450",
          "description": "Quantity value 450 is below expected range for this site.",
          "status": "open"
        }
      ]
    }
  ]
}
```

---

#### `GET /api/issues`

Returns a paginated list of open ReviewIssues for the authenticated tenant, ordered by severity descending (errors first), then by `created_at` ascending.

**Query Parameters**

| Parameter | Type | Description |
|---|---|---|
| page | integer | Page number |
| page_size | integer | Default 50, max 200 |
| severity | string | warning / error |
| issue_type | string | Filter by issue type |
| upload_id | UUID | Filter by upload |

**Response — 200 OK**

```json
{
  "count": 42,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": "...",
      "normalized_record_id": "...",
      "issue_type": "missing_field",
      "severity": "error",
      "field_name": "site_location",
      "raw_value": "",
      "description": "Required field 'site_location' is missing.",
      "status": "open",
      "created_at": "2024-03-15T09:31:00Z"
    }
  ]
}
```

---

#### `GET /api/records/:id`

Returns a single NormalizedRecord with its full audit trail.

**Response — 200 OK**

```json
{
  "id": "...",
  "raw_record_id": "...",
  "upload_id": "...",
  "source_type": "sap",
  "normalization_status": "clean",
  "approval_status": "approved",
  "date": "2024-01-15",
  "quantity": 450.0,
  "quantity_unit": "liters",
  "original_quantity": 118.87,
  "original_unit": "gallons",
  "co2e_kg": 1206.0,
  "site_location": "Site-A",
  "extra_fields": {
    "fuel_type": "diesel",
    "cost_center": "CC-1042"
  },
  "has_errors": false,
  "issues": [],
  "audit_log": [
    {
      "id": "...",
      "actor": "system",
      "action_type": "normalization_completed",
      "timestamp": "2024-03-15T09:31:05Z",
      "snapshot": {}
    },
    {
      "id": "...",
      "actor": "analyst@example.com",
      "action_type": "record_approved",
      "timestamp": "2024-03-15T10:15:00Z",
      "snapshot": { "decision": "approved", "notes": "Verified against invoice." }
    }
  ]
}
```

**Error Responses**

| Status | Condition |
|---|---|
| 404 | Record not found |
| 403 | Record belongs to a different tenant |

---

#### `PATCH /api/records/:id`

Edit editable fields on a NormalizedRecord. Only allowed when `approval_status` is `pending` or `rejected`.

**Request Body**

```json
{
  "date": "2024-01-16",
  "quantity": 460.0,
  "site_location": "Site-B",
  "extra_fields": {
    "fuel_type": "petrol"
  }
}
```

Only the fields provided in the request body are updated. `raw_record_id`, `upload_id`, `tenant_id`, `source_type`, and `created_at` are never editable.

**Response — 200 OK** — returns the updated NormalizedRecord (same shape as GET).

**Error Responses**

| Status | Condition |
|---|---|
| 409 | Record is `approved` or `locked` |
| 403 | Record belongs to a different tenant |
| 404 | Record not found |

---

#### `POST /api/records/:id/approve`

**Request Body**

```json
{
  "notes": "Verified against Q1 fuel invoice."
}
```

`notes` is optional.

**Response — 200 OK**

```json
{
  "id": "...",
  "approval_status": "approved",
  "approval": {
    "id": "...",
    "analyst": "analyst@example.com",
    "decision": "approved",
    "notes": "Verified against Q1 fuel invoice.",
    "created_at": "2024-03-15T10:15:00Z"
  }
}
```

**Error Responses**

| Status | Condition |
|---|---|
| 422 | Record has open ReviewIssues with severity `error` |
| 409 | Record is `locked` |
| 404 | Record not found |

---

#### `POST /api/records/:id/reject`

**Request Body**

```json
{
  "reason": "Quantity value appears to be in gallons, not liters. Needs re-upload.",
  "notes": "Contacted data owner on 2024-03-15."
}
```

`reason` is required and must be at least 10 characters. `notes` is optional.

**Response — 200 OK**

```json
{
  "id": "...",
  "approval_status": "rejected",
  "approval": {
    "id": "...",
    "analyst": "analyst@example.com",
    "decision": "rejected",
    "reason": "Quantity value appears to be in gallons, not liters. Needs re-upload.",
    "created_at": "2024-03-15T10:20:00Z"
  }
}
```

**Error Responses**

| Status | Condition |
|---|---|
| 400 | `reason` is missing or fewer than 10 characters |
| 409 | Record is `locked` |
| 404 | Record not found |

---

#### `POST /api/records/:id/lock`

No request body required.

**Response — 200 OK**

```json
{
  "id": "...",
  "approval_status": "locked",
  "locked_at": "2024-03-15T11:00:00Z",
  "locked_by": "analyst@example.com"
}
```

**Error Responses**

| Status | Condition |
|---|---|
| 422 | Record is not `approved` |
| 404 | Record not found |

---

#### `GET /api/uploads`

Returns a paginated list of Upload records for the authenticated tenant, ordered by `created_at` descending.

**Query Parameters**

| Parameter | Type | Description |
|---|---|---|
| page | integer | Page number |
| page_size | integer | Default 20, max 100 |
| status | string | Filter by upload status |
| source_type | string | Filter by source type |

**Response — 200 OK**

```json
{
  "count": 15,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": "...",
      "source_type": "sap",
      "filename": "sap_fuel_q1_2024.csv",
      "status": "completed",
      "uploader": "analyst@example.com",
      "created_at": "2024-03-15T09:30:00Z",
      "row_count": 250,
      "normalized_count": 248,
      "issue_count": 12
    }
  ]
}
```

---

## Ingestion Pipeline Design

The pipeline runs synchronously within the upload HTTP request. After the Upload record is created and the 202 response is sent, the pipeline executes in the same process. For the scale targeted (up to 50 MB CSV files), this is sufficient.

### Pipeline Steps

```
Step 1: File Validation
Step 2: Upload Record Creation
Step 3: RawRecord Creation
Step 4: Normalization (per source type)
Step 5: Quality Checks
Step 6: Status Assignment
Step 7: Upload Completion
```

### Step 1: File Validation

Before any database writes:

1. **Encoding check** — attempt to decode the entire file as UTF-8. If `UnicodeDecodeError` is raised, return HTTP 400.
2. **Size check** — reject files larger than 50 MB (52,428,800 bytes).
3. **CSV parse check** — attempt to parse the file with Python's `csv.DictReader`. If parsing fails, return HTTP 422.
4. **Row count check** — count data rows (excluding header). If zero, return HTTP 400.
5. **Schema check** — verify required columns are present for the declared source type (see column maps below).

**Required columns by source type:**

| Source | Required Columns |
|---|---|
| sap | date, fuel_type, quantity, quantity_unit, site_id, cost_center |
| utility | date, meter_id, quantity, quantity_unit, location, supplier |
| travel | date, traveler_id, origin, destination, transport_mode, distance, distance_unit |

### Step 2: Upload Record Creation

```python
upload = Upload.objects.create(
    tenant=request.tenant,
    source_type=source_type,
    filename=file.name,
    status='pending',
    uploader=request.user.username,
)
AuditService.log(actor='system', action='upload_created', entity=upload, snapshot={})
```

The 202 response is returned here. The pipeline then continues synchronously.

### Step 3: RawRecord Creation

```python
upload.status = 'processing'
upload.save()

raw_records = []
for i, row in enumerate(csv_reader, start=1):
    raw_records.append(RawRecord(
        upload=upload,
        tenant=upload.tenant,
        row_index=i,
        raw_data=dict(row),
    ))

RawRecord.objects.bulk_create(raw_records)
```

`bulk_create` is used for performance. All RawRecords for an upload are inserted in a single database round-trip.

### Step 4: Normalization

A `NormalizerFactory` selects the correct normalizer based on `source_type`:

```python
class NormalizerFactory:
    @staticmethod
    def get(source_type: str) -> BaseNormalizer:
        return {
            'sap': SAPNormalizer,
            'utility': UtilityNormalizer,
            'travel': TravelNormalizer,
        }[source_type]()
```

Each normalizer implements:

```python
class BaseNormalizer:
    def normalize(self, raw_record: RawRecord) -> NormalizedRecord:
        ...
```

**SAPNormalizer** produces:
- `date` — parsed to ISO 8601 (see date parsing below)
- `quantity` — converted to liters (see unit conversion)
- `quantity_unit` = `"liters"`
- `co2e_kg` — calculated using fuel type emission factor
- `site_location` — from `site_id` column
- `extra_fields` = `{"fuel_type": ..., "cost_center": ...}`

**UtilityNormalizer** produces:
- `date` — parsed to ISO 8601
- `quantity` — converted to kWh
- `quantity_unit` = `"kWh"`
- `co2e_kg` — calculated using grid electricity emission factor
- `site_location` — from `location` column
- `extra_fields` = `{"meter_id": ..., "supplier": ...}`

**TravelNormalizer** produces:
- `date` — parsed to ISO 8601
- `quantity` — distance converted to km
- `quantity_unit` = `"km"`
- `co2e_kg` — calculated using transport mode emission factor
- `site_location` — from `origin` + `destination`
- `extra_fields` = `{"traveler_id": ..., "transport_mode": ..., "origin": ..., "destination": ...}`

**Date Parsing** — attempted in this order:

```python
DATE_FORMATS = [
    '%Y-%m-%d',      # ISO 8601 — no conversion needed
    '%m/%d/%Y',      # US format
    '%d/%m/%Y',      # European format
    '%d-%b-%Y',      # DD-Mon-YYYY (e.g. 15-Jan-2024)
    '%d-%B-%Y',      # DD-Month-YYYY (e.g. 15-January-2024)
    '%Y/%m/%d',      # ISO variant
]
```

If none match, `normalization_status` is set to `normalized_with_warnings` and a `malformed_date` ReviewIssue is created.

**Normalization Status Logic:**

```
if any field is completely unparseable → normalization_status = 'failed'
elif any conversion or warning occurred → normalization_status = 'normalized_with_warnings'
else → normalization_status = 'clean'
```

### Step 5: Quality Checks

Quality checks run after normalization, operating on the full set of NormalizedRecords for the upload (needed for statistical outlier detection).

```python
class QualityChecker:
    def run(self, normalized_records: list[NormalizedRecord]) -> list[ReviewIssue]:
        issues = []
        issues += self._check_missing_fields(normalized_records)
        issues += self._check_suspicious_values(normalized_records)
        issues += self._check_statistical_outliers(normalized_records)
        issues += self._check_duplicate_rows(normalized_records)
        return issues
```

**Missing Field Check** — required fields per source type:

| Source | Required Fields |
|---|---|
| sap | date, quantity, site_location |
| utility | date, quantity, site_location |
| travel | date, quantity, site_location |

Severity: `error` for all missing required fields.

**Suspicious Value Check** — quantity is zero or negative.

Severity: `warning`.

**Statistical Outlier Check** — computed per upload, per field:

```python
import statistics

values = [r.quantity for r in records if r.quantity is not None]
if len(values) >= 3:
    mean = statistics.mean(values)
    stdev = statistics.stdev(values)
    for record in records:
        if record.quantity is not None and stdev > 0:
            z_score = abs(record.quantity - mean) / stdev
            if z_score > 3:
                # create statistical_outlier issue
```

Severity: `warning`. Requires at least 3 records to compute; skipped for smaller uploads.

**Duplicate Row Check** — within the same upload, rows with identical `raw_data` JSONB values:

```python
seen = {}
for record in sorted(records, key=lambda r: r.raw_record.row_index):
    key = frozenset(record.raw_record.raw_data.items())
    if key in seen:
        # create duplicate_row issue on this (later) record
    else:
        seen[key] = record
```

Severity: `warning`.

**Issue Severity Summary:**

| Issue Type | Severity |
|---|---|
| missing_field | error |
| suspicious_value | warning |
| statistical_outlier | warning |
| malformed_date | error |
| duplicate_row | warning |
| normalization_failure | error |

### Step 6: Status Assignment

After quality checks, `normalization_status` is finalised:

- If any `normalization_failure` issue exists → `failed`
- Else if any issue exists → `normalized_with_warnings`
- Else → `clean`

`approval_status` is always initialised to `pending`.

### Step 7: Upload Completion

```python
upload.status = 'completed'
upload.row_count = len(raw_records)
upload.normalized_count = len([r for r in normalized_records if r.normalization_status != 'failed'])
upload.issue_count = ReviewIssue.objects.filter(upload=upload).count()
upload.save()

AuditService.log(
    actor='system',
    action='normalization_completed',
    entity=upload,
    snapshot={'row_count': upload.row_count, 'issue_count': upload.issue_count}
)
```

If an unhandled exception occurs at any point:

```python
upload.status = 'failed'
upload.error_message = str(exception)
upload.save()
```

---

## Multi-Tenancy Design

### TenantScopedManager

Every model that carries a `tenant_id` uses `TenantScopedManager` as its default manager. The manager is initialised with the current tenant from a thread-local set by middleware.

```python
import threading

_thread_local = threading.local()

def set_current_tenant(tenant):
    _thread_local.tenant = tenant

def get_current_tenant():
    return getattr(_thread_local, 'tenant', None)


class TenantScopedManager(models.Manager):
    def get_queryset(self):
        qs = super().get_queryset()
        tenant = get_current_tenant()
        if tenant is not None:
            return qs.filter(tenant=tenant)
        return qs
```

**TenantMiddleware** sets the thread-local on every request:

```python
class TenantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            set_current_tenant(request.user.profile.tenant)
        else:
            set_current_tenant(None)
        response = self.get_response(request)
        set_current_tenant(None)  # clear after request
        return response
```

### Cross-Tenant Access Prevention

All ViewSets use `get_object()` which calls `get_queryset()`. Because `get_queryset()` is already tenant-scoped, a request for a resource belonging to another tenant will result in a `404` from `get_object_or_404`. The ViewSet then raises a `403` explicitly when the object is found in the unscoped queryset but not in the scoped one:

```python
class TenantScopedViewSet(viewsets.ModelViewSet):
    def get_object(self):
        try:
            return super().get_object()
        except Http404:
            # Check if the object exists at all (different tenant)
            unscoped = self.queryset.model.unscoped.filter(pk=self.kwargs['pk'])
            if unscoped.exists():
                raise PermissionDenied()
            raise
```

Each model exposes both a scoped and an unscoped manager:

```python
class NormalizedRecord(models.Model):
    objects = TenantScopedManager()   # default — always tenant-scoped
    unscoped = models.Manager()       # for cross-tenant existence checks only
```

### Enforcement Layers

| Layer | Mechanism |
|---|---|
| Middleware | Sets thread-local tenant on every request |
| ORM Manager | `TenantScopedManager` filters all querysets |
| ViewSet | `get_object()` raises 403 for cross-tenant access |
| Database | `tenant_id` NOT NULL constraint on all tables |

---

## Audit Log Design

### Immutability Enforcement

AuditLog immutability is enforced at two layers:

1. **Application layer** — `AuditService` only ever calls `AuditLog.objects.create()`. No `update()` or `delete()` calls exist in the codebase.
2. **Database layer** — a PostgreSQL trigger raises an exception on any `UPDATE` or `DELETE` against the `audit_log` table (see schema above).

### What Gets Logged

| Action | Trigger | `action_type` | `entity_type` | Snapshot Contents |
|---|---|---|---|---|
| Upload submitted | `POST /api/upload/*` | `upload_created` | `Upload` | `{filename, source_type, uploader}` |
| Normalization done | End of pipeline | `normalization_completed` | `Upload` | `{row_count, normalized_count, issue_count}` |
| Record edited | `PATCH /api/records/:id` | `record_edited` | `NormalizedRecord` | `{field: {before, after}, ...}` for each changed field |
| Record approved | `POST /api/records/:id/approve` | `record_approved` | `NormalizedRecord` | `{decision, notes, analyst}` |
| Record rejected | `POST /api/records/:id/reject` | `record_rejected` | `NormalizedRecord` | `{decision, reason, analyst}` |
| Record locked | `POST /api/records/:id/lock` | `record_locked` | `NormalizedRecord` | `{locked_by, record_id}` |

### AuditService

```python
class AuditService:
    @staticmethod
    def log(
        actor: str,
        action_type: str,
        entity,
        snapshot: dict,
        tenant=None,
    ) -> AuditLog:
        return AuditLog.objects.create(
            tenant=tenant or get_current_tenant(),
            actor=actor,
            action_type=action_type,
            entity_type=entity.__class__.__name__,
            entity_id=entity.pk,
            snapshot=snapshot,
        )
```

### Edit Snapshot Format

For `record_edited`, the snapshot captures only the changed fields:

```json
{
  "changes": {
    "quantity": {"before": 450.0, "after": 460.0},
    "site_location": {"before": "Site-A", "after": "Site-B"}
  }
}
```

This allows full reconstruction of the record's history by replaying the audit log from the initial normalization snapshot.

---

## Unit Conversion Reference

All conversions are applied during normalization. Both the converted value and the original value+unit are stored on the NormalizedRecord.

| From Unit | To Unit | Factor | Formula |
|---|---|---|---|
| gallons | liters | × 3.78541 | `liters = gallons × 3.78541` |
| MWh | kWh | × 1000 | `kWh = MWh × 1000` |
| miles | km | × 1.60934 | `km = miles × 1.60934` |

```python
UNIT_CONVERSIONS = {
    ('gallons', 'liters'): 3.78541,
    ('MWh', 'kWh'): 1000.0,
    ('miles', 'km'): 1.60934,
}

def convert_unit(value: float, from_unit: str, to_unit: str) -> float:
    key = (from_unit.lower(), to_unit.lower())
    factor = UNIT_CONVERSIONS.get(key)
    if factor is None:
        raise ValueError(f"No conversion defined from {from_unit} to {to_unit}")
    return value * factor
```

---

## Emission Factor Reference

CO₂e is calculated as: `co2e_kg = quantity_in_canonical_unit × emission_factor`

| Source | Fuel/Mode | Canonical Unit | Emission Factor | CO₂e Unit |
|---|---|---|---|---|
| SAP | Diesel | liters | 2.68 | kg CO₂e/liter |
| SAP | Petrol | liters | 2.31 | kg CO₂e/liter |
| Utility | Grid electricity (UK avg) | kWh | 0.233 | kg CO₂e/kWh |
| Travel | Air | km | 0.255 | kg CO₂e/km |
| Travel | Rail | km | 0.041 | kg CO₂e/km |
| Travel | Car | km | 0.171 | kg CO₂e/km |

```python
EMISSION_FACTORS = {
    # SAP fuel types
    ('sap', 'diesel'):  2.68,
    ('sap', 'petrol'):  2.31,
    # Utility
    ('utility', 'grid_uk'): 0.233,
    # Travel modes
    ('travel', 'air'):  0.255,
    ('travel', 'rail'): 0.041,
    ('travel', 'car'):  0.171,
}

def calculate_co2e(source_type: str, subtype: str, quantity: float) -> float:
    key = (source_type, subtype.lower())
    factor = EMISSION_FACTORS.get(key)
    if factor is None:
        return None  # unknown subtype — co2e_kg left null, issue created
    return quantity * factor
```

If the fuel type or transport mode is unrecognised, `co2e_kg` is left `null` and a `suspicious_value` ReviewIssue is created with `field_name="fuel_type"` or `field_name="transport_mode"`.

---

## Frontend Component Structure

The frontend is a single-page React application built with Vite and styled with Tailwind CSS. It communicates with the Django backend via the REST API.

### Component Tree

```
App
├── Layout
│   ├── Sidebar (navigation)
│   └── TopBar (tenant name, user info)
├── UploadPage
│   ├── SourceTypeSelector
│   ├── DropZone (drag-and-drop + file picker)
│   └── UploadProgressIndicator
├── RecordsPage
│   ├── FilterBar (source type, status, has_issues, upload_id)
│   ├── RecordsTable
│   │   ├── RecordRow (color-coded by issue severity)
│   │   └── Pagination
│   └── RecordDetailPanel (slide-over)
│       ├── RecordFields (editable form)
│       ├── IssuesPanel (open issues for this record)
│       ├── ApprovalActions (approve/reject/lock buttons)
│       └── AuditTrail (timeline of audit log entries)
├── IssuesPage
│   ├── IssuesPanel (full list, filterable)
│   └── Pagination
└── UploadsPage
    ├── UploadHistory (table of uploads with status badges)
    └── Pagination
```

### Component Specifications

#### `UploadPage`

- Drag-and-drop zone accepts `.csv` files only
- `SourceTypeSelector` — radio buttons for SAP / Utility / Travel (required before upload)
- On file drop or selection, shows filename and file size
- On submit, calls `POST /api/upload/{source_type}` and shows upload ID + status
- Displays inline error messages for 400/422 responses

#### `RecordsTable`

- Columns: Date, Source, Quantity, Unit, Site/Location, CO₂e (kg), Status, Issues, Approval
- Row background color:
  - Red tint — record has open `error`-severity issues
  - Yellow tint — record has open `warning`-severity issues only
  - No tint — clean record
- Locked records show a padlock icon (🔒) in the Approval column; all action buttons are disabled
- Clicking a row opens `RecordDetailPanel`
- Column headers are clickable for sorting; active sort column shows direction arrow
- `FilterBar` updates query params and re-fetches on change

#### `RecordDetailPanel`

- Slide-over panel (right side)
- Shows all NormalizedRecord fields
- Editable fields (when `approval_status` is `pending` or `rejected`): date, quantity, site_location, extra_fields
- Non-editable fields shown as read-only text: source_type, normalization_status, raw_record link
- `IssuesPanel` — lists open issues with severity badges; each issue has a "Mark Resolved" button
- `ApprovalActions` — shows contextual buttons based on current state:
  - `pending` → Approve button, Reject button
  - `approved` → Lock button, Reject button
  - `rejected` → Approve button
  - `locked` → all buttons disabled, padlock icon shown
- `AuditTrail` — chronological list of audit log entries with actor, action, timestamp, and snapshot diff

#### `ApprovalActions`

State guard logic (client-side, mirroring server-side rules):

```
approve button disabled when:
  - approval_status is 'approved', 'locked'
  - record has open error-severity issues

reject button disabled when:
  - approval_status is 'locked'

lock button visible only when:
  - approval_status is 'approved'

lock button disabled when:
  - approval_status is not 'approved'
```

Reject action opens a modal with a required reason text field (min 10 characters enforced client-side).

#### `IssuesPanel`

- Filterable by severity and issue type
- Each issue row shows: severity badge (red/yellow), issue type, field name, raw value, description
- "Mark Resolved" button calls `PATCH /api/records/:id` to update the issue status

#### `UploadHistory`

- Table columns: Filename, Source Type, Status, Rows, Issues, Uploaded By, Uploaded At
- Status badges: pending (grey), processing (blue spinner), completed (green), failed (red)
- Clicking a row navigates to RecordsPage filtered by that upload_id

---

## Django Project Structure

```
breathesg/                          # Django project root
├── manage.py
├── requirements.txt
├── .env.example
│
├── config/                         # Django project settings package
│   ├── __init__.py
│   ├── settings/
│   │   ├── base.py
│   │   ├── development.py
│   │   └── production.py
│   ├── urls.py
│   └── wsgi.py
│
├── apps/
│   ├── tenants/                    # Tenant model + middleware
│   │   ├── models.py               # Tenant
│   │   ├── middleware.py           # TenantMiddleware
│   │   ├── managers.py             # TenantScopedManager
│   │   └── migrations/
│   │
│   ├── ingestion/                  # Upload, RawRecord, NormalizedRecord
│   │   ├── models.py               # Upload, RawRecord, NormalizedRecord
│   │   ├── serializers.py
│   │   ├── views.py                # UploadViewSet, RecordViewSet
│   │   ├── urls.py
│   │   ├── pipeline/
│   │   │   ├── __init__.py
│   │   │   ├── runner.py           # IngestionPipeline.run()
│   │   │   ├── validators.py       # File validation (encoding, size, schema)
│   │   │   ├── normalizers/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── base.py         # BaseNormalizer
│   │   │   │   ├── sap.py          # SAPNormalizer
│   │   │   │   ├── utility.py      # UtilityNormalizer
│   │   │   │   └── travel.py       # TravelNormalizer
│   │   │   ├── quality.py          # QualityChecker
│   │   │   └── conversions.py      # UNIT_CONVERSIONS, EMISSION_FACTORS
│   │   └── migrations/
│   │
│   ├── reviews/                    # ReviewIssue, Approval
│   │   ├── models.py
│   │   ├── serializers.py
│   │   ├── views.py                # IssueViewSet, ApprovalViewSet
│   │   ├── urls.py
│   │   └── migrations/
│   │
│   └── audit/                      # AuditLog + AuditService
│       ├── models.py               # AuditLog
│       ├── service.py              # AuditService
│       └── migrations/
│
├── sample_data/                    # Sample CSV files with intentional issues
│   ├── sap_sample.csv
│   ├── utility_sample.csv
│   └── travel_sample.csv
│
└── docs/
    ├── MODEL.md
    ├── DECISIONS.md
    ├── TRADEOFFS.md
    └── SOURCES.md


frontend/                           # React + Vite frontend
├── package.json
├── vite.config.ts
├── tailwind.config.ts
├── index.html
│
└── src/
    ├── main.tsx
    ├── App.tsx
    ├── api/                        # API client functions
    │   ├── uploads.ts
    │   ├── records.ts
    │   └── issues.ts
    ├── components/
    │   ├── layout/
    │   │   ├── Sidebar.tsx
    │   │   └── TopBar.tsx
    │   ├── upload/
    │   │   ├── UploadPage.tsx
    │   │   ├── DropZone.tsx
    │   │   └── SourceTypeSelector.tsx
    │   ├── records/
    │   │   ├── RecordsPage.tsx
    │   │   ├── RecordsTable.tsx
    │   │   ├── RecordRow.tsx
    │   │   ├── RecordDetailPanel.tsx
    │   │   ├── ApprovalActions.tsx
    │   │   └── AuditTrail.tsx
    │   ├── issues/
    │   │   ├── IssuesPage.tsx
    │   │   └── IssuesPanel.tsx
    │   └── uploads/
    │       └── UploadHistory.tsx
    ├── hooks/
    │   ├── useRecords.ts
    │   ├── useIssues.ts
    │   └── useUploads.ts
    └── types/
        ├── record.ts
        ├── issue.ts
        └── upload.ts
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

This feature has substantial pure-function logic in the normalization pipeline, quality checker, and approval state machine — all of which are well-suited to property-based testing. The following properties are derived from the acceptance criteria prework analysis.

**Property Reflection:** After reviewing all testable criteria, several were consolidated:
- Criteria 1.2 and 1.3 (tenant isolation) are combined into one cross-tenant isolation property
- Criteria 4.1, 4.2, 4.3 (normalization completeness per source type) are combined into one property covering all source types
- Criteria 8.1, 8.2, 8.3 (approval record creation) are combined with 8.7 (audit log on approval) into one approval workflow property
- Criteria 9.1, 9.3, 9.4 (lock behavior) are combined into one lock workflow property
- Criteria 10.1, 10.2, 10.3 (audit log completeness and immutability) are combined into one audit log invariant property

---

### Property 1: Tenant Isolation

*For any* two tenants A and B with records in the system, a query executed in the context of tenant A shall never return any record whose `tenant_id` equals tenant B's ID, regardless of the record type (Upload, RawRecord, NormalizedRecord, ReviewIssue, Approval, AuditLog).

**Validates: Requirements 1.1, 1.2, 1.3**

---

### Property 2: Upload Record Completeness

*For any* valid CSV file uploaded to any of the three upload endpoints, the resulting Upload record shall have all of the following fields set to non-null values: `tenant_id`, `source_type`, `filename`, `uploader`, `status`, `created_at`.

**Validates: Requirements 2.2**

---

### Property 3: Non-UTF-8 Files Are Always Rejected

*For any* byte sequence that is not valid UTF-8, uploading it to any upload endpoint shall return an HTTP 400 response and shall not create any Upload, RawRecord, or NormalizedRecord in the database.

**Validates: Requirements 2.4**

---

### Property 4: RawRecord Count Equals CSV Row Count

*For any* valid CSV file with N data rows (N ≥ 1), after successful ingestion the number of RawRecords associated with the resulting Upload shall equal exactly N.

**Validates: Requirements 3.1**

---

### Property 5: RawRecord Row Index Sequence

*For any* Upload with N RawRecords, the set of `row_index` values across all RawRecords for that Upload shall equal exactly {1, 2, 3, ..., N} — a complete, non-duplicate, 1-based sequence.

**Validates: Requirements 3.3**

---

### Property 6: RawRecord Immutability

*For any* RawRecord, after its creation timestamp, the `raw_data` field shall remain byte-for-byte identical regardless of any subsequent operations performed on the system (edits, approvals, rejections, locks).

**Validates: Requirements 3.2**

---

### Property 7: Normalization Completeness Across Source Types

*For any* RawRecord from any of the three source types (SAP, utility, travel) that does not result in a `normalization_failure`, the resulting NormalizedRecord shall have non-null values for: `date`, `quantity`, `quantity_unit`, `co2e_kg`, `site_location`, and `normalization_status`.

**Validates: Requirements 4.1, 4.2, 4.3**

---

### Property 8: Unit Conversion Preserves Both Values

*For any* RawRecord whose quantity field is expressed in a non-canonical unit (gallons, MWh, or miles), the resulting NormalizedRecord shall have both `original_quantity` and `original_unit` set to non-null values, and neither shall be null while the other is set.

**Validates: Requirements 4.4**

---

### Property 9: Date Normalization Preserves Original

*For any* RawRecord whose date field is parseable but not in ISO 8601 format, the resulting NormalizedRecord shall have `date` in valid ISO 8601 format (`YYYY-MM-DD`) and `extra_fields` shall contain the original date string.

**Validates: Requirements 4.5**

---

### Property 10: Normalization Status Is Always Valid

*For any* NormalizedRecord at any point in its lifecycle, the `normalization_status` field shall be one of exactly three values: `clean`, `normalized_with_warnings`, or `failed`.

**Validates: Requirements 4.6**

---

### Property 11: Missing Required Fields Always Produce Issues

*For any* RawRecord where a required field (date, quantity, or site/location identifier) is absent or empty, the resulting NormalizedRecord shall have at least one ReviewIssue of type `missing_field` referencing that field.

**Validates: Requirements 5.1**

---

### Property 12: Zero or Negative Quantities Always Produce Issues

*For any* RawRecord where the quantity field parses to a value ≤ 0, the resulting NormalizedRecord shall have at least one ReviewIssue of type `suspicious_value` with `field_name` equal to the quantity field name.

**Validates: Requirements 5.2**

---

### Property 13: Statistical Outlier Detection

*For any* Upload containing at least 3 records where one record's quantity value is more than 3 standard deviations from the mean of all quantity values in that Upload, that record's NormalizedRecord shall have a ReviewIssue of type `statistical_outlier`.

**Validates: Requirements 5.3**

---

### Property 14: Duplicate Row Detection Targets Later Occurrence

*For any* Upload containing two or more rows with identical raw column values, the ReviewIssue of type `duplicate_row` shall be attached to the NormalizedRecord with the higher `row_index`, not the first occurrence.

**Validates: Requirements 5.5**

---

### Property 15: ReviewIssue Field Completeness

*For any* ReviewIssue created by the ingestion pipeline, the fields `issue_type`, `severity`, `description`, and `status` shall all be non-null, and `severity` shall be one of `warning` or `error`.

**Validates: Requirements 5.6**

---

### Property 16: Records Filter Correctness

*For any* filter applied to `GET /api/records` (source_type, upload_id, normalization_status, approval_status, has_issues), every record in the response shall satisfy the filter predicate, and no record that satisfies the predicate shall be absent from the full (unpaginated) result set.

**Validates: Requirements 6.2**

---

### Property 17: Issues Endpoint Ordering Invariant

*For any* set of open ReviewIssues returned by `GET /api/issues`, all `error`-severity issues shall appear before all `warning`-severity issues, and within each severity group the issues shall be ordered by `created_at` ascending.

**Validates: Requirements 6.3**

---

### Property 18: Edit Blocked on Approved or Locked Records

*For any* NormalizedRecord with `approval_status` of `approved` or `locked`, a `PATCH /api/records/:id` request shall return HTTP 409 and the record's fields shall remain unchanged.

**Validates: Requirements 7.4**

---

### Property 19: Edit Creates Audit Log with Before/After Values

*For any* successful edit of a NormalizedRecord, the resulting AuditLog entry shall contain a `snapshot` with a `changes` key that includes, for each modified field, both the `before` value (the value prior to the edit) and the `after` value (the new value).

**Validates: Requirements 7.2, 7.3**

---

### Property 20: Approval Workflow State Transitions and Audit

*For any* NormalizedRecord in `pending` or `rejected` state with no open `error`-severity issues, a successful `POST /api/records/:id/approve` shall: (a) set `approval_status` to `approved`, (b) create an Approval record with `decision=approved`, `analyst` set to the requesting user, and `created_at` set, and (c) create an AuditLog entry with `action_type=record_approved`.

**Validates: Requirements 8.1, 8.3, 8.7**

---

### Property 21: Rejection Requires Minimum-Length Reason

*For any* rejection request where the `reason` field has fewer than 10 characters (including empty or absent), the system shall return HTTP 400 and shall not create an Approval record or change the NormalizedRecord's `approval_status`.

**Validates: Requirements 8.4**

---

### Property 22: Approval Blocked by Open Error Issues

*For any* NormalizedRecord that has one or more open ReviewIssues with `severity=error`, a `POST /api/records/:id/approve` request shall return HTTP 422 and the `approval_status` shall remain unchanged.

**Validates: Requirements 8.5**

---

### Property 23: Lock Workflow — State Guards and Audit

*For any* NormalizedRecord with `approval_status=approved`, a successful `POST /api/records/:id/lock` shall: (a) set `approval_status` to `locked`, (b) create an AuditLog entry with `action_type=record_locked`, and (c) cause all subsequent edit, approve, and reject requests to return HTTP 409.

**Validates: Requirements 9.1, 9.3, 9.4**

---

### Property 24: Lock Requires Approved Status

*For any* NormalizedRecord whose `approval_status` is not `approved` (i.e., is `pending`, `rejected`, or `locked`), a `POST /api/records/:id/lock` request shall return HTTP 422 and the `approval_status` shall remain unchanged.

**Validates: Requirements 9.2**

---

### Property 25: Audit Log Completeness and Immutability

*For any* state-changing action performed on the system (upload creation, normalization completion, record edit, approval, rejection, lock), an AuditLog entry shall be created with non-null values for `tenant_id`, `actor`, `action_type`, `entity_type`, `entity_id`, and `timestamp`. Furthermore, *for any* AuditLog entry that has been created, no subsequent operation shall be able to modify or delete it.

**Validates: Requirements 10.1, 10.2, 10.3**

---

### Property 26: Upload Status Lifecycle Validity

*For any* Upload at any point in its lifecycle, the `status` field shall be one of exactly four values: `pending`, `processing`, `completed`, or `failed`. Furthermore, a `completed` Upload shall always have non-null `row_count`, `normalized_count`, and `issue_count`.

**Validates: Requirements 11.1, 11.3**

---

## Error Handling

### File Upload Errors

| Scenario | HTTP Status | Error Code | Message |
|---|---|---|---|
| File not UTF-8 | 400 | `invalid_encoding` | "The uploaded file is not valid UTF-8 encoded text." |
| File exceeds 50 MB | 400 | `file_too_large` | "File size exceeds the 50 MB limit." |
| Zero data rows | 400 | `empty_file` | "The uploaded file contains no data rows." |
| Missing required columns | 400 | `missing_columns` | "Required columns missing: {column_list}" |
| Not a valid CSV | 422 | `invalid_csv` | "The file could not be parsed as a CSV." |

All upload errors still create an Upload record with `status=failed` and the error message stored in `error_message`. This satisfies Requirement 2.2 (Upload records are created for all upload attempts including rejected files).

### Pipeline Errors

If an unhandled exception occurs during the pipeline:

1. The Upload status is set to `failed` with the exception message
2. Any partially-created RawRecords and NormalizedRecords are left in place (they are useful for debugging)
3. The exception is logged to the Django error log
4. No HTTP error is returned to the client (the 202 was already sent)

### API Validation Errors

All validation errors return a consistent shape:

```json
{
  "error": "validation_error",
  "message": "Human-readable summary",
  "details": {
    "field_name": ["Error message for this field"]
  }
}
```

### State Conflict Errors

State conflict errors (409) return:

```json
{
  "error": "state_conflict",
  "message": "Cannot edit a record with status 'locked'.",
  "current_status": "locked"
}
```

### Approval Blocked Errors

When approval is blocked by open error issues (422):

```json
{
  "error": "approval_blocked",
  "message": "Cannot approve: record has open error-severity issues.",
  "blocking_issues": [
    {
      "id": "...",
      "issue_type": "missing_field",
      "field_name": "site_location",
      "description": "Required field 'site_location' is missing."
    }
  ]
}
```

---

## Testing Strategy

### Dual Testing Approach

The testing strategy combines unit/example-based tests for specific scenarios with property-based tests for universal correctness guarantees.

**Property-Based Testing Library**: [Hypothesis](https://hypothesis.readthedocs.io/) (Python) for the Django backend.

Each property-based test runs a minimum of 100 iterations. Tests are tagged with the design property they validate using the format:

```python
# Feature: esg-data-ingestion, Property N: <property_text>
@settings(max_examples=100)
@given(...)
def test_property_N_description(self, ...):
    ...
```

### Unit Tests

Unit tests cover:

- **Normalizers** — specific input/output examples for each source type, including known date formats and unit conversions
- **QualityChecker** — specific examples for each issue type (missing field, suspicious value, duplicate row, malformed date)
- **Conversion functions** — exact conversion factor verification for gallons→liters, MWh→kWh, miles→km
- **Emission factor calculations** — exact CO₂e output for known inputs
- **API endpoints** — request/response shape verification, authentication, pagination
- **State machine** — specific transitions (pending→approved, approved→locked, locked→409)

### Property-Based Tests

Each of the 26 correctness properties above maps to one property-based test. Key generators:

```python
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase

# Generator: random CSV row for SAP source
sap_row = st.fixed_dictionaries({
    'date': st.one_of(
        st.dates().map(str),                          # ISO 8601
        st.dates().map(lambda d: d.strftime('%m/%d/%Y')),  # US format
        st.text(min_size=1, max_size=20),             # potentially malformed
    ),
    'fuel_type': st.sampled_from(['diesel', 'petrol', 'unknown']),
    'quantity': st.one_of(st.floats(min_value=-100, max_value=100000), st.just(0)),
    'quantity_unit': st.sampled_from(['liters', 'gallons', 'kg']),
    'site_id': st.one_of(st.text(min_size=1, max_size=50), st.just('')),
    'cost_center': st.text(min_size=0, max_size=20),
})

# Generator: multi-tenant scenario
two_tenant_scenario = st.tuples(
    st.lists(sap_row, min_size=1, max_size=20),  # tenant A records
    st.lists(sap_row, min_size=1, max_size=20),  # tenant B records
)
```

### Integration Tests

Integration tests cover:

- Full upload-to-approval workflow with a real PostgreSQL test database
- Tenant isolation verified end-to-end through the HTTP layer
- AuditLog immutability trigger verification (attempt UPDATE/DELETE at the database level)
- Sample CSV files — verify all intentional quality issues are detected

### Test Configuration

```python
# pytest.ini / pyproject.toml
[tool.pytest.ini_options]
DJANGO_SETTINGS_MODULE = "config.settings.test"
addopts = "--reuse-db"

# Hypothesis profile for CI
from hypothesis import settings, HealthCheck
settings.register_profile("ci", max_examples=200, suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("dev", max_examples=50)
```

### Frontend Tests

- **Component tests** (Vitest + React Testing Library) — RecordsTable rendering, ApprovalActions state guards, color-coding logic
- **API mock tests** — verify correct API calls are made with correct parameters
- No property-based tests for the frontend (UI rendering is not suitable for PBT)
