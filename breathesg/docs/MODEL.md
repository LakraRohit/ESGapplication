# MODEL.md — Database Model Reference

## Tenant (`tenant` table)

| Field | Type | Constraints | Notes |
|---|---|---|---|
| id | UUID | PK, auto-generated | |
| name | VARCHAR(255) | NOT NULL | Display name |
| slug | VARCHAR(100) | NOT NULL, UNIQUE | URL-safe identifier |
| created_at | TIMESTAMPTZ | NOT NULL, auto | |

**Relationships:**
- One Tenant → many Uploads (1:N)
- One Tenant → many UserProfiles (1:N)
- One Tenant → many RawRecords (1:N, denormalised)
- One Tenant → many NormalizedRecords (1:N, denormalised)
- One Tenant → many ReviewIssues (1:N, denormalised)
- One Tenant → many Approvals (1:N, denormalised)
- One Tenant → many AuditLogs (1:N, denormalised)

---

## UserProfile (`user_profile` table)

| Field | Type | Constraints | Notes |
|---|---|---|---|
| id | BigInt | PK, auto | |
| user | FK → auth.User | NOT NULL, OneToOne | |
| tenant | FK → Tenant | NOT NULL | |

**Relationships:**
- One UserProfile → one User (1:1)
- One UserProfile → one Tenant (N:1)

---

## Upload (`upload` table)

| Field | Type | Constraints | Notes |
|---|---|---|---|
| id | UUID | PK, auto-generated | |
| tenant | FK → Tenant | NOT NULL | |
| source_type | VARCHAR(20) | NOT NULL, CHECK(sap/utility/travel) | |
| filename | VARCHAR(500) | NOT NULL | Original filename |
| status | VARCHAR(20) | NOT NULL, DEFAULT pending, CHECK | pending/processing/completed/failed |
| uploader | VARCHAR(255) | NOT NULL | Username |
| created_at | TIMESTAMPTZ | NOT NULL, auto | |
| updated_at | TIMESTAMPTZ | NOT NULL, auto | |
| row_count | INTEGER | NULL | Set on completion |
| normalized_count | INTEGER | NULL | Set on completion |
| issue_count | INTEGER | NULL | Set on completion |
| error_message | TEXT | NULL | Set on failure |

**Relationships:**
- One Upload → many RawRecords (1:N)
- One Upload → many NormalizedRecords (1:N, denormalised)

---

## RawRecord (`raw_record` table)

**Immutable** — never updated or deleted after creation.

| Field | Type | Constraints | Notes |
|---|---|---|---|
| id | UUID | PK, auto-generated | |
| upload | FK → Upload | NOT NULL, CASCADE | |
| tenant | FK → Tenant | NOT NULL | Denormalised |
| row_index | INTEGER | NOT NULL | 1-based row number |
| raw_data | JSONB | NOT NULL | Verbatim CSV row |
| created_at | TIMESTAMPTZ | NOT NULL, auto | |

**Constraints:** UNIQUE(upload, row_index)

**Relationships:**
- One RawRecord → one NormalizedRecord (1:1)

---

## NormalizedRecord (`normalized_record` table)

| Field | Type | Constraints | Notes |
|---|---|---|---|
| id | UUID | PK, auto-generated | |
| raw_record | FK → RawRecord | NOT NULL, CASCADE | |
| upload | FK → Upload | NOT NULL, CASCADE | Denormalised |
| tenant | FK → Tenant | NOT NULL, CASCADE | Denormalised |
| source_type | VARCHAR(20) | NOT NULL | sap/utility/travel |
| normalization_status | VARCHAR(30) | NOT NULL | clean/normalized_with_warnings/failed |
| approval_status | VARCHAR(20) | NOT NULL, DEFAULT pending | pending/approved/rejected/locked |
| date | DATE | NULL | ISO 8601 |
| quantity | NUMERIC(18,6) | NULL | Canonical unit |
| quantity_unit | VARCHAR(50) | NULL | liters/kwh/km |
| original_quantity | NUMERIC(18,6) | NULL | Pre-conversion value |
| original_unit | VARCHAR(50) | NULL | Pre-conversion unit |
| co2e_kg | NUMERIC(18,6) | NULL | CO2e in kg |
| site_location | VARCHAR(500) | NULL | Site/location identifier |
| extra_fields | JSONB | NOT NULL, DEFAULT {} | Source-specific fields |
| created_at | TIMESTAMPTZ | NOT NULL, auto | |
| updated_at | TIMESTAMPTZ | NOT NULL, auto | |

**Constraints:** CHECK((original_quantity IS NULL) = (original_unit IS NULL))

**Relationships:**
- One NormalizedRecord → many ReviewIssues (1:N)
- One NormalizedRecord → many Approvals (1:N)

---

## ReviewIssue (`review_issue` table)

| Field | Type | Constraints | Notes |
|---|---|---|---|
| id | UUID | PK, auto-generated | |
| normalized_record | FK → NormalizedRecord | NOT NULL, CASCADE | |
| tenant | FK → Tenant | NOT NULL | Denormalised |
| issue_type | VARCHAR(30) | NOT NULL, CHECK | missing_field/suspicious_value/statistical_outlier/malformed_date/duplicate_row/normalization_failure |
| severity | VARCHAR(10) | NOT NULL, CHECK | warning/error |
| field_name | VARCHAR(100) | NULL | Affected field |
| raw_value | TEXT | NULL | Triggering value |
| description | TEXT | NOT NULL | Human-readable explanation |
| status | VARCHAR(20) | NOT NULL, DEFAULT open | open/resolved |
| created_at | TIMESTAMPTZ | NOT NULL, auto | |

---

## Approval (`approval` table)

| Field | Type | Constraints | Notes |
|---|---|---|---|
| id | UUID | PK, auto-generated | |
| normalized_record | FK → NormalizedRecord | NOT NULL, CASCADE | |
| tenant | FK → Tenant | NOT NULL | Denormalised |
| analyst | VARCHAR(255) | NOT NULL | Username |
| decision | VARCHAR(20) | NOT NULL, CHECK | approved/rejected |
| reason | TEXT | NULL | Required for rejections (min 10 chars) |
| notes | TEXT | NULL | Optional analyst notes |
| created_at | TIMESTAMPTZ | NOT NULL, auto | |

**Constraints:** CHECK(decision != 'rejected' OR (reason IS NOT NULL AND length(reason) >= 10))

---

## AuditLog (`audit_log` table)

**Insert-only** — never updated or deleted. Protected by a PostgreSQL trigger.

| Field | Type | Constraints | Notes |
|---|---|---|---|
| id | UUID | PK, auto-generated | |
| tenant | FK → Tenant | NOT NULL | |
| actor | VARCHAR(255) | NOT NULL | Username or 'system' |
| action_type | VARCHAR(50) | NOT NULL | upload_created/normalization_completed/record_edited/record_approved/record_rejected/record_locked |
| entity_type | VARCHAR(50) | NOT NULL | Model class name |
| entity_id | UUID | NOT NULL | PK of affected entity |
| timestamp | TIMESTAMPTZ | NOT NULL, auto | Server-assigned UTC |
| snapshot | JSONB | NOT NULL, DEFAULT {} | Before/after field values |
