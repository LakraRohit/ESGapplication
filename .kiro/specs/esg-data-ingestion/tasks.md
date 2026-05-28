# Implementation Plan: ESG Data Ingestion and Analyst Review System

## Overview

This plan implements the full ESG data ingestion system in two layers: a Django + DRF + PostgreSQL backend and a React + Vite + Tailwind CSS frontend. Tasks are ordered by dependency — infrastructure and models first, then the ingestion pipeline, then API endpoints, then the frontend, and finally documentation and sample data.

## Tasks

- [x] 1. Django project scaffolding
  - Create the `breathesg/` Django project root with `manage.py`
  - Create `config/` settings package with `base.py`, `development.py`, `production.py`, `urls.py`, `wsgi.py`
  - Create `requirements.txt` pinning Django 4.x, djangorestframework, psycopg2-binary, python-dotenv, hypothesis
  - Create `.env.example` with `DATABASE_URL`, `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`
  - Create `apps/` directory with `tenants/`, `ingestion/`, `reviews/`, `audit/` sub-packages (each with `__init__.py`)
  - _Requirements: 13.1, 13.2_

- [ ] 2. Database models and migrations
  - [x] 2.1 Implement Tenant model in `apps/tenants/models.py`
    - Fields: `id` (UUID PK), `name` (VARCHAR 255), `slug` (VARCHAR 100, UNIQUE), `created_at` (TIMESTAMPTZ)
    - _Requirements: 1.1_

  - [x] 2.2 Implement Upload model in `apps/ingestion/models.py`
    - Fields: `id`, `tenant_id` FK, `source_type` (sap/utility/travel CHECK), `filename`, `status` (pending/processing/completed/failed CHECK), `uploader`, `created_at`, `updated_at`, `row_count`, `normalized_count`, `issue_count`, `error_message`
    - _Requirements: 2.2, 11.1_

  - [x] 2.3 Implement RawRecord model in `apps/ingestion/models.py`
    - Fields: `id`, `upload_id` FK, `tenant_id` FK, `row_index` (INTEGER, 1-based), `raw_data` (JSONB), `created_at`
    - Add UNIQUE constraint on `(upload_id, row_index)`
    - _Requirements: 3.1, 3.3, 3.4_

  - [x] 2.4 Implement NormalizedRecord model in `apps/ingestion/models.py`
    - All fields per schema: `id`, `raw_record_id`, `upload_id`, `tenant_id`, `source_type`, `normalization_status`, `approval_status`, `date`, `quantity`, `quantity_unit`, `original_quantity`, `original_unit`, `co2e_kg`, `site_location`, `extra_fields`, `created_at`, `updated_at`
    - Add CHECK constraint: `(original_quantity IS NULL) = (original_unit IS NULL)`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.6_

  - [x] 2.5 Implement ReviewIssue model in `apps/reviews/models.py`
    - Fields: `id`, `normalized_record_id` FK, `tenant_id` FK, `issue_type` (CHECK), `severity` (warning/error CHECK), `field_name`, `raw_value`, `description`, `status` (open/resolved CHECK), `created_at`
    - _Requirements: 5.6, 5.7_

  - [x] 2.6 Implement Approval model in `apps/reviews/models.py`
    - Fields: `id`, `normalized_record_id` FK, `tenant_id` FK, `analyst`, `decision` (approved/rejected CHECK), `reason`, `notes`, `created_at`
    - Add CHECK constraint: `decision != 'rejected' OR (reason IS NOT NULL AND length(reason) >= 10)`
    - _Requirements: 8.3, 8.4_

  - [x] 2.7 Implement AuditLog model in `apps/audit/models.py`
    - Fields: `id`, `tenant_id` FK, `actor`, `action_type`, `entity_type`, `entity_id` (UUID), `timestamp`, `snapshot` (JSONB)
    - _Requirements: 10.1, 10.3_

  - [-] 2.8 Generate and apply all migrations
    - Run `makemigrations` for tenants, ingestion, reviews, audit apps
    - _Requirements: 1.1, 2.2, 3.1, 4.1, 5.6, 8.3, 10.1_

- [ ] 3. Multi-tenancy infrastructure
  - [-] 3.1 Implement thread-local helpers and TenantScopedManager in `apps/tenants/managers.py`
    - Write `set_current_tenant()`, `get_current_tenant()` using `threading.local()`
    - Write `TenantScopedManager` that filters all querysets by the thread-local tenant when set
    - Attach `objects = TenantScopedManager()` and `unscoped = models.Manager()` to Upload, RawRecord, NormalizedRecord, ReviewIssue, Approval, AuditLog
    - _Requirements: 1.2, 1.4_

  - [-] 3.2 Implement TenantMiddleware in `apps/tenants/middleware.py`
    - On each request, resolve tenant from `request.user.profile.tenant` when authenticated
    - Call `set_current_tenant(tenant)` before `get_response(request)` and `set_current_tenant(None)` after
    - Register middleware in `config/settings/base.py`
    - _Requirements: 1.2_

  - [-] 3.3 Implement TenantScopedViewSet base class in `apps/tenants/views.py`
    - Override `get_object()` to catch Http404, check unscoped queryset, and raise `PermissionDenied` (HTTP 403) if the object exists under a different tenant
    - _Requirements: 1.3_

  - [ ]* 3.4 Write property test for tenant isolation (Property 1)
    - **Property 1: Tenant Isolation**
    - **Validates: Requirements 1.1, 1.2, 1.3**
    - Use `two_tenant_scenario` generator; assert no record from tenant B appears in tenant A's queryset results

- [ ] 4. Audit service and AuditLog immutability
  - [-] 4.1 Implement AuditService in `apps/audit/service.py`
    - Write `AuditService.log(actor, action_type, entity, snapshot, tenant=None)` that calls `AuditLog.objects.create()` only — never `update()` or `delete()`
    - _Requirements: 10.1, 10.2_

  - [ ] 4.2 Add database-level immutability trigger via migration
    - Create a data migration in `apps/audit/migrations/` that runs the `prevent_audit_log_mutation` PL/pgSQL trigger on the `audit_log` table
    - _Requirements: 10.2, 10.5_

  - [ ]* 4.3 Write property test for audit log completeness and immutability (Property 25)
    - **Property 25: Audit Log Completeness and Immutability**
    - **Validates: Requirements 10.1, 10.2, 10.3**
    - For every state-changing action, assert an AuditLog entry is created with all required non-null fields; attempt UPDATE/DELETE at the DB layer and assert the trigger raises an exception

- [~] 5. Checkpoint — Ensure models, migrations, multi-tenancy, and audit service are correct
  - Run `python manage.py migrate` against a test database and confirm all tables are created
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 6. Ingestion pipeline — unit conversions and emission factors
  - [~] 6.1 Implement `UNIT_CONVERSIONS`, `EMISSION_FACTORS`, `convert_unit()`, and `calculate_co2e()` in `apps/ingestion/pipeline/conversions.py`
    - Conversions: gallons→liters (×3.78541), MWh→kWh (×1000), miles→km (×1.60934)
    - Emission factors per design table (diesel, petrol, grid_uk, air, rail, car)
    - Return `None` for unknown subtypes and create a `suspicious_value` issue
    - _Requirements: 4.4_

  - [ ]* 6.2 Write unit tests for conversion functions
    - Verify exact conversion factors for all three unit pairs
    - Verify exact CO₂e output for all known fuel/mode subtypes
    - _Requirements: 4.4_

- [ ] 7. Ingestion pipeline — file validators
  - [~] 7.1 Implement file validation functions in `apps/ingestion/pipeline/validators.py`
    - `validate_encoding(file)` — decode as UTF-8, raise HTTP 400 on `UnicodeDecodeError`
    - `validate_size(file)` — reject files > 52,428,800 bytes with HTTP 400
    - `validate_csv_parse(file)` — attempt `csv.DictReader` parse, raise HTTP 422 on failure
    - `validate_row_count(reader)` — raise HTTP 400 if zero data rows
    - `validate_schema(reader, source_type)` — check required columns per source type, raise HTTP 400 listing missing columns
    - _Requirements: 2.3, 2.4, 2.5_

  - [ ]* 7.2 Write property test for non-UTF-8 rejection (Property 3)
    - **Property 3: Non-UTF-8 Files Are Always Rejected**
    - **Validates: Requirements 2.4**
    - Generate arbitrary byte sequences that are not valid UTF-8; assert HTTP 400 and no DB records created

- [ ] 8. Ingestion pipeline — normalizers
  - [~] 8.1 Implement `BaseNormalizer` and `NormalizerFactory` in `apps/ingestion/pipeline/normalizers/base.py` and `__init__.py`
    - `BaseNormalizer.normalize(raw_record) -> NormalizedRecord` interface
    - `NormalizerFactory.get(source_type)` dispatch map
    - Implement date parsing loop over `DATE_FORMATS`; store original date string in `extra_fields` when conversion occurs
    - _Requirements: 4.5_

  - [~] 8.2 Implement `SAPNormalizer` in `apps/ingestion/pipeline/normalizers/sap.py`
    - Parse `date`, convert quantity to liters (store `original_quantity`/`original_unit` when non-canonical), calculate `co2e_kg` using fuel type factor, set `site_location` from `site_id`, populate `extra_fields` with `fuel_type` and `cost_center`
    - Set `normalization_status` per logic: `failed` / `normalized_with_warnings` / `clean`
    - _Requirements: 4.1, 4.4, 4.5, 4.6, 4.7_

  - [~] 8.3 Implement `UtilityNormalizer` in `apps/ingestion/pipeline/normalizers/utility.py`
    - Parse `date`, convert quantity to kWh, calculate `co2e_kg` using grid_uk factor, set `site_location` from `location`, populate `extra_fields` with `meter_id` and `supplier`
    - _Requirements: 4.2, 4.4, 4.5, 4.6_

  - [~] 8.4 Implement `TravelNormalizer` in `apps/ingestion/pipeline/normalizers/travel.py`
    - Parse `date`, convert distance to km, calculate `co2e_kg` using transport mode factor, set `site_location` from `origin + destination`, populate `extra_fields` with `traveler_id`, `transport_mode`, `origin`, `destination`
    - _Requirements: 4.3, 4.4, 4.5, 4.6_

  - [ ]* 8.5 Write property test for normalization completeness across source types (Property 7)
    - **Property 7: Normalization Completeness Across Source Types**
    - **Validates: Requirements 4.1, 4.2, 4.3**
    - For any non-failed RawRecord from any source type, assert `date`, `quantity`, `quantity_unit`, `co2e_kg`, `site_location`, `normalization_status` are all non-null

  - [ ]* 8.6 Write property test for unit conversion preserving both values (Property 8)
    - **Property 8: Unit Conversion Preserves Both Values**
    - **Validates: Requirements 4.4**
    - For any RawRecord with a non-canonical unit, assert `original_quantity` and `original_unit` are both non-null and neither is null while the other is set

  - [ ]* 8.7 Write property test for date normalization preserving original (Property 9)
    - **Property 9: Date Normalization Preserves Original**
    - **Validates: Requirements 4.5**
    - For any parseable non-ISO-8601 date, assert `date` is valid ISO 8601 and `extra_fields` contains the original date string

  - [ ]* 8.8 Write property test for normalization status validity (Property 10)
    - **Property 10: Normalization Status Is Always Valid**
    - **Validates: Requirements 4.6**
    - For any NormalizedRecord, assert `normalization_status` is one of `clean`, `normalized_with_warnings`, `failed`

- [ ] 9. Ingestion pipeline — quality checker
  - [~] 9.1 Implement `QualityChecker` in `apps/ingestion/pipeline/quality.py`
    - `_check_missing_fields()` — create `missing_field` issue (severity `error`) for absent/empty required fields per source type
    - `_check_suspicious_values()` — create `suspicious_value` issue (severity `warning`) when quantity ≤ 0
    - `_check_statistical_outliers()` — compute mean/stdev per upload per field (min 3 records); create `statistical_outlier` issue (severity `warning`) for z-score > 3
    - `_check_duplicate_rows()` — detect identical `raw_data` within same upload; attach `duplicate_row` issue (severity `warning`) to the later-occurring record
    - `run(normalized_records)` — call all four checks and return combined issue list
    - _Requirements: 5.1, 5.2, 5.3, 5.5, 5.6_

  - [ ]* 9.2 Write property test for missing required fields always producing issues (Property 11)
    - **Property 11: Missing Required Fields Always Produce Issues**
    - **Validates: Requirements 5.1**
    - For any RawRecord with an absent/empty required field, assert at least one `missing_field` ReviewIssue referencing that field

  - [ ]* 9.3 Write property test for zero or negative quantities always producing issues (Property 12)
    - **Property 12: Zero or Negative Quantities Always Produce Issues**
    - **Validates: Requirements 5.2**
    - For any RawRecord with quantity ≤ 0, assert at least one `suspicious_value` ReviewIssue with the quantity field name

  - [ ]* 9.4 Write property test for statistical outlier detection (Property 13)
    - **Property 13: Statistical Outlier Detection**
    - **Validates: Requirements 5.3**
    - For any upload with ≥ 3 records where one quantity is > 3 std devs from the mean, assert a `statistical_outlier` ReviewIssue on that record

  - [ ]* 9.5 Write property test for duplicate row detection targeting later occurrence (Property 14)
    - **Property 14: Duplicate Row Detection Targets Later Occurrence**
    - **Validates: Requirements 5.5**
    - For any upload with two identical raw rows, assert the `duplicate_row` issue is on the record with the higher `row_index`

  - [ ]* 9.6 Write property test for ReviewIssue field completeness (Property 15)
    - **Property 15: ReviewIssue Field Completeness**
    - **Validates: Requirements 5.6**
    - For any ReviewIssue, assert `issue_type`, `severity`, `description`, `status` are non-null and `severity` is `warning` or `error`

- [ ] 10. Ingestion pipeline — runner
  - [~] 10.1 Implement `IngestionPipeline.run()` in `apps/ingestion/pipeline/runner.py`
    - Step 1: call file validators (encoding, size, CSV parse, row count, schema)
    - Step 2: create Upload record with `status=pending`; call `AuditService.log(upload_created)`; return 202 response
    - Step 3: set `status=processing`; bulk-create RawRecords
    - Step 4: run `NormalizerFactory.get(source_type).normalize()` per RawRecord; bulk-create NormalizedRecords
    - Step 5: run `QualityChecker.run(normalized_records)`; bulk-create ReviewIssues
    - Step 6: assign `normalization_status` per logic (failed/normalized_with_warnings/clean)
    - Step 7: set `status=completed`, set `row_count`, `normalized_count`, `issue_count`; call `AuditService.log(normalization_completed)`
    - Wrap pipeline in try/except: on unhandled exception set `status=failed` and store `error_message`
    - _Requirements: 2.2, 3.1, 3.3, 4.6, 4.7, 11.2, 11.3, 11.4_

  - [ ]* 10.2 Write property test for RawRecord count equals CSV row count (Property 4)
    - **Property 4: RawRecord Count Equals CSV Row Count**
    - **Validates: Requirements 3.1**
    - For any valid CSV with N data rows, assert exactly N RawRecords are created for the resulting Upload

  - [ ]* 10.3 Write property test for RawRecord row index sequence (Property 5)
    - **Property 5: RawRecord Row Index Sequence**
    - **Validates: Requirements 3.3**
    - For any Upload with N RawRecords, assert the set of `row_index` values equals {1, 2, ..., N}

  - [ ]* 10.4 Write property test for RawRecord immutability (Property 6)
    - **Property 6: RawRecord Immutability**
    - **Validates: Requirements 3.2**
    - After any subsequent operation (edit, approve, reject, lock), assert `raw_data` on each RawRecord is byte-for-byte identical to its value at creation

  - [ ]* 10.5 Write property test for upload record completeness (Property 2)
    - **Property 2: Upload Record Completeness**
    - **Validates: Requirements 2.2**
    - For any valid CSV upload, assert the resulting Upload has non-null `tenant_id`, `source_type`, `filename`, `uploader`, `status`, `created_at`

  - [ ]* 10.6 Write property test for upload status lifecycle validity (Property 26)
    - **Property 26: Upload Status Lifecycle Validity**
    - **Validates: Requirements 11.1, 11.3**
    - At any point in the lifecycle, assert `status` is one of `pending`, `processing`, `completed`, `failed`; assert a `completed` Upload has non-null `row_count`, `normalized_count`, `issue_count`

- [~] 11. Checkpoint — Ensure ingestion pipeline is correct end-to-end
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 12. Upload API endpoints
  - [~] 12.1 Implement `UploadViewSet` in `apps/ingestion/views.py` with three upload actions
    - `POST /api/upload/sap`, `POST /api/upload/utility`, `POST /api/upload/travel` — each accepts `multipart/form-data` with a `file` field
    - Call `IngestionPipeline.run()` and return 202 with `{upload_id, status, filename, source_type, created_at}`
    - Return structured error responses (400/422) per error handling design
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

  - [~] 12.2 Implement `UploadSerializer` in `apps/ingestion/serializers.py`
    - Serialize Upload fields for the 202 response and the uploads list endpoint
    - _Requirements: 2.6_

  - [~] 12.3 Wire upload URLs in `apps/ingestion/urls.py` and include in `config/urls.py`
    - _Requirements: 2.1_

- [ ] 13. Records API endpoints
  - [~] 13.1 Implement `GET /api/records` in `RecordViewSet.list()`
    - Paginated (default 50, max 200); support filtering by `source_type`, `upload_id`, `normalization_status`, `approval_status`, `has_issues`; support `ordering` query param
    - Include nested `issues` list and `has_errors` flag in each record response
    - _Requirements: 6.1, 6.2, 6.4_

  - [ ]* 13.2 Write property test for records filter correctness (Property 16)
    - **Property 16: Records Filter Correctness**
    - **Validates: Requirements 6.2**
    - For any filter combination, assert every returned record satisfies the predicate and no matching record is absent from the full result set

  - [~] 13.3 Implement `GET /api/records/:id` in `RecordViewSet.retrieve()`
    - Return full NormalizedRecord with nested `issues` and `audit_log` (ordered by timestamp ascending)
    - Return 404 if not found; return 403 if record belongs to a different tenant (via `TenantScopedViewSet`)
    - _Requirements: 6.1, 10.4_

  - [~] 13.4 Implement `PATCH /api/records/:id` in `RecordViewSet.partial_update()`
    - Allow editing `date`, `quantity`, `site_location`, `extra_fields` only when `approval_status` is `pending` or `rejected`
    - Return 409 if `approved` or `locked`; call `AuditService.log(record_edited)` with before/after snapshot
    - _Requirements: 7.1, 7.2, 7.3, 7.4_

  - [ ]* 13.5 Write property test for edit blocked on approved or locked records (Property 18)
    - **Property 18: Edit Blocked on Approved or Locked Records**
    - **Validates: Requirements 7.4**
    - For any record with `approval_status` of `approved` or `locked`, assert PATCH returns 409 and fields remain unchanged

  - [ ]* 13.6 Write property test for edit creates audit log with before/after values (Property 19)
    - **Property 19: Edit Creates Audit Log with Before/After Values**
    - **Validates: Requirements 7.2, 7.3**
    - For any successful edit, assert the AuditLog snapshot contains a `changes` key with `before` and `after` for each modified field

- [ ] 14. Issues API endpoint
  - [~] 14.1 Implement `GET /api/issues` in `IssueViewSet.list()` in `apps/reviews/views.py`
    - Paginated (default 50, max 200); ordered by severity descending (errors first) then `created_at` ascending
    - Support filtering by `severity`, `issue_type`, `upload_id`
    - _Requirements: 6.3_

  - [ ]* 14.2 Write property test for issues endpoint ordering invariant (Property 17)
    - **Property 17: Issues Endpoint Ordering Invariant**
    - **Validates: Requirements 6.3**
    - For any set of open ReviewIssues, assert all `error` issues appear before all `warning` issues, and within each group ordering is by `created_at` ascending

- [ ] 15. Approval workflow endpoints
  - [~] 15.1 Implement `POST /api/records/:id/approve` as a custom action on `RecordViewSet`
    - Check for open `error`-severity issues → return 422 with `blocking_issues` list if any exist
    - Check `approval_status != locked` → return 409 if locked
    - Set `approval_status=approved`; create Approval record; call `AuditService.log(record_approved)`
    - _Requirements: 8.1, 8.3, 8.5, 8.6, 8.7_

  - [ ]* 15.2 Write property test for approval workflow state transitions and audit (Property 20)
    - **Property 20: Approval Workflow State Transitions and Audit**
    - **Validates: Requirements 8.1, 8.3, 8.7**
    - For any pending/rejected record with no open error issues, assert approve sets `approval_status=approved`, creates Approval record, and creates AuditLog entry with `action_type=record_approved`

  - [ ]* 15.3 Write property test for approval blocked by open error issues (Property 22)
    - **Property 22: Approval Blocked by Open Error Issues**
    - **Validates: Requirements 8.5**
    - For any record with open `error`-severity issues, assert approve returns 422 and `approval_status` is unchanged

  - [~] 15.4 Implement `POST /api/records/:id/reject` as a custom action on `RecordViewSet`
    - Validate `reason` is present and ≥ 10 characters → return 400 if not
    - Check `approval_status != locked` → return 409 if locked
    - Set `approval_status=rejected`; create Approval record; call `AuditService.log(record_rejected)`
    - _Requirements: 8.2, 8.4, 8.6, 8.7_

  - [ ]* 15.5 Write property test for rejection requires minimum-length reason (Property 21)
    - **Property 21: Rejection Requires Minimum-Length Reason**
    - **Validates: Requirements 8.4**
    - For any rejection request with `reason` fewer than 10 characters, assert HTTP 400 and no Approval record created

  - [~] 15.6 Implement `POST /api/records/:id/lock` as a custom action on `RecordViewSet`
    - Check `approval_status == approved` → return 422 if not
    - Set `approval_status=locked`; call `AuditService.log(record_locked)`
    - _Requirements: 9.1, 9.2, 9.3_

  - [ ]* 15.7 Write property test for lock workflow state guards and audit (Property 23)
    - **Property 23: Lock Workflow — State Guards and Audit**
    - **Validates: Requirements 9.1, 9.3, 9.4**
    - For any approved record, assert lock sets `approval_status=locked`, creates AuditLog entry, and all subsequent edit/approve/reject return 409

  - [ ]* 15.8 Write property test for lock requires approved status (Property 24)
    - **Property 24: Lock Requires Approved Status**
    - **Validates: Requirements 9.2**
    - For any record not in `approved` status, assert lock returns 422 and `approval_status` is unchanged

- [ ] 16. Upload history endpoint
  - [~] 16.1 Implement `GET /api/uploads` in `UploadViewSet.list()`
    - Paginated (default 20, max 100); ordered by `created_at` descending
    - Support filtering by `status` and `source_type`
    - Return `{id, source_type, filename, status, uploader, created_at, row_count, normalized_count, issue_count}`
    - _Requirements: 11.5_

- [ ] 17. Serializers and URL wiring for reviews and audit apps
  - [~] 17.1 Implement `ReviewIssueSerializer` and `ApprovalSerializer` in `apps/reviews/serializers.py`
    - _Requirements: 5.6, 8.3_

  - [~] 17.2 Implement `AuditLogSerializer` in `apps/audit/serializers.py`
    - _Requirements: 10.3, 10.4_

  - [~] 17.3 Wire all app URLs in `apps/reviews/urls.py`, `apps/audit/urls.py`, and include in `config/urls.py`
    - _Requirements: 6.1, 6.3, 8.1, 8.2, 9.1_

- [~] 18. Checkpoint — Ensure all backend API endpoints are correct
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 19. Frontend scaffolding
  - [~] 19.1 Initialise Vite + React + TypeScript project in `frontend/`
    - Create `package.json` with pinned versions of react, react-dom, vite, typescript, tailwindcss, @types/react
    - Create `vite.config.ts` with proxy to Django dev server (`/api` → `http://localhost:8000`)
    - Create `tailwind.config.ts` and `index.html`
    - _Requirements: 6.5_

  - [~] 19.2 Define TypeScript types in `frontend/src/types/`
    - `record.ts` — `NormalizedRecord`, `ReviewIssue`, `AuditLogEntry`, `Approval` interfaces
    - `upload.ts` — `Upload` interface
    - `issue.ts` — `ReviewIssue` interface (re-export or extend)
    - _Requirements: 6.5_

  - [~] 19.3 Implement API client functions in `frontend/src/api/`
    - `uploads.ts` — `postUpload(sourceType, file)`, `getUploads(params)`
    - `records.ts` — `getRecords(params)`, `getRecord(id)`, `patchRecord(id, body)`, `approveRecord(id, body)`, `rejectRecord(id, body)`, `lockRecord(id)`
    - `issues.ts` — `getIssues(params)`
    - _Requirements: 6.1, 6.3, 8.1, 8.2, 9.1_

- [ ] 20. Layout components
  - [~] 20.1 Implement `Sidebar` in `frontend/src/components/layout/Sidebar.tsx`
    - Navigation links to Upload, Records, Issues, Uploads pages
    - _Requirements: 6.5_

  - [~] 20.2 Implement `TopBar` in `frontend/src/components/layout/TopBar.tsx`
    - Display tenant name and authenticated user info
    - _Requirements: 6.5_

  - [~] 20.3 Implement `App.tsx` with `Layout` wrapper and React Router routes for all four pages
    - _Requirements: 6.5_

- [ ] 21. Upload page
  - [~] 21.1 Implement `SourceTypeSelector` in `frontend/src/components/upload/SourceTypeSelector.tsx`
    - Radio buttons for SAP / Utility / Travel; selection required before upload is enabled
    - _Requirements: 2.1_

  - [~] 21.2 Implement `DropZone` in `frontend/src/components/upload/DropZone.tsx`
    - Accept `.csv` files only via drag-and-drop and file picker
    - Show filename and file size on selection
    - _Requirements: 2.1_

  - [~] 21.3 Implement `UploadPage` in `frontend/src/components/upload/UploadPage.tsx`
    - Compose `SourceTypeSelector` and `DropZone`; on submit call `postUpload()` and display upload ID + status
    - Display inline error messages for 400/422 responses
    - _Requirements: 2.1, 2.6_

- [ ] 22. Records table and hooks
  - [~] 22.1 Implement `useRecords` hook in `frontend/src/hooks/useRecords.ts`
    - Fetch from `GET /api/records` with filter/sort/pagination params; re-fetch on param change
    - _Requirements: 6.1, 6.2_

  - [~] 22.2 Implement `RecordRow` in `frontend/src/components/records/RecordRow.tsx`
    - Columns: Date, Source, Quantity, Unit, Site/Location, CO₂e (kg), Status, Issues, Approval
    - Red tint for open `error` issues; yellow tint for `warning`-only issues; no tint for clean records
    - Show padlock icon (🔒) and disable action buttons for `locked` records
    - _Requirements: 6.5, 6.6, 9.6_

  - [~] 22.3 Implement `RecordsTable` with `FilterBar` and `Pagination` in `frontend/src/components/records/RecordsTable.tsx`
    - Clickable column headers for sorting with direction arrow
    - `FilterBar` updates query params and re-fetches on change
    - Clicking a row opens `RecordDetailPanel`
    - _Requirements: 6.5, 6.7_

- [ ] 23. Record detail panel
  - [~] 23.1 Implement `AuditTrail` in `frontend/src/components/records/AuditTrail.tsx`
    - Chronological list of audit log entries with actor, action type, timestamp, and snapshot diff
    - _Requirements: 10.4_

  - [~] 23.2 Implement `IssuesPanel` in `frontend/src/components/issues/IssuesPanel.tsx`
    - List open issues with severity badges (red/yellow), issue type, field name, raw value, description
    - "Mark Resolved" button calls `PATCH /api/records/:id` to update issue status
    - Filterable by severity and issue type
    - _Requirements: 7.5_

  - [~] 23.3 Implement `ApprovalActions` in `frontend/src/components/records/ApprovalActions.tsx`
    - Show contextual buttons based on `approval_status`: pending → Approve + Reject; approved → Lock + Reject; rejected → Approve; locked → all disabled with padlock
    - Approve button disabled when record has open error-severity issues
    - Reject action opens modal with required reason field (min 10 chars enforced client-side)
    - _Requirements: 8.1, 8.2, 9.1, 9.6_

  - [~] 23.4 Implement `RecordDetailPanel` in `frontend/src/components/records/RecordDetailPanel.tsx`
    - Slide-over panel (right side) composing editable `RecordFields` form, `IssuesPanel`, `ApprovalActions`, `AuditTrail`
    - Editable fields when `approval_status` is `pending` or `rejected`: date, quantity, site_location, extra_fields
    - Non-editable fields shown as read-only text: source_type, normalization_status, raw_record link
    - _Requirements: 7.1, 7.4_

- [ ] 24. Issues page
  - [~] 24.1 Implement `useIssues` hook in `frontend/src/hooks/useIssues.ts`
    - Fetch from `GET /api/issues` with filter/pagination params
    - _Requirements: 6.3_

  - [~] 24.2 Implement `IssuesPage` in `frontend/src/components/issues/IssuesPage.tsx`
    - Full paginated issues list using `IssuesPanel` with severity and issue type filters
    - _Requirements: 6.3_

- [ ] 25. Upload history page
  - [~] 25.1 Implement `useUploads` hook in `frontend/src/hooks/useUploads.ts`
    - Fetch from `GET /api/uploads` with filter/pagination params
    - _Requirements: 11.5_

  - [~] 25.2 Implement `UploadHistory` in `frontend/src/components/uploads/UploadHistory.tsx`
    - Table columns: Filename, Source Type, Status, Rows, Issues, Uploaded By, Uploaded At
    - Status badges: pending (grey), processing (blue spinner), completed (green), failed (red)
    - Clicking a row navigates to RecordsPage filtered by that `upload_id`
    - _Requirements: 11.5_

  - [~] 25.3 Implement `UploadsPage` in `frontend/src/components/uploads/UploadsPage.tsx` (or wire `UploadHistory` into the router)
    - _Requirements: 11.5_

- [~] 26. Checkpoint — Ensure all frontend components render and interact correctly
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 27. Sample CSV files
  - [~] 27.1 Create `sample_data/sap_sample.csv` with ≥ 20 data rows including intentional quality issues
    - At least one row with missing `site_id`
    - At least one row with quantity in gallons instead of liters
    - At least one row with date in `MM/DD/YYYY` format
    - At least one row with a suspiciously large quantity value (statistical outlier)
    - _Requirements: 12.1, 12.4_

  - [~] 27.2 Create `sample_data/utility_sample.csv` with ≥ 20 data rows including intentional quality issues
    - At least one row with missing `meter_id`
    - At least one row with quantity in MWh instead of kWh
    - At least one row with a malformed date string
    - At least one exact duplicate row
    - _Requirements: 12.2, 12.4_

  - [~] 27.3 Create `sample_data/travel_sample.csv` with ≥ 20 data rows including intentional quality issues
    - At least one row with missing `destination`
    - At least one row with distance in miles instead of km
    - At least one row with zero-value distance
    - At least one row with an unrecognised transport mode
    - _Requirements: 12.3, 12.4_

- [ ] 28. Documentation artifacts
  - [~] 28.1 Write `docs/MODEL.md` describing every database model, its fields, field types, constraints, and relationships
    - _Requirements: 13.1_

  - [~] 28.2 Write `docs/DECISIONS.md` with ADR entries covering: Django + DRF choice, PostgreSQL choice, multi-tenancy approach, normalization pipeline design, audit log immutability strategy
    - _Requirements: 13.2_

  - [~] 28.3 Write `docs/TRADEOFFS.md` covering: synchronous vs. asynchronous ingestion, single-tenant vs. multi-tenant auth, and omitted features
    - _Requirements: 13.3_

  - [~] 28.4 Write `docs/SOURCES.md` citing emission factor sources, unit conversion references, and external standards referenced
    - _Requirements: 13.4_

- [~] 29. Final checkpoint — Ensure all tests pass and the full system is wired together
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Checkpoints at tasks 5, 11, 18, 26, and 29 ensure incremental validation
- Property-based tests use [Hypothesis](https://hypothesis.readthedocs.io/) with `@settings(max_examples=100)`
- Unit tests cover specific examples; property tests cover universal correctness guarantees
- The ingestion pipeline runs synchronously in-process — no Celery or Redis required
- All models carry `tenant_id` and use `TenantScopedManager` as the default manager

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["2.1"] },
    { "id": 1, "tasks": ["2.2", "2.3", "2.4", "2.5", "2.6", "2.7"] },
    { "id": 2, "tasks": ["2.8", "3.1", "3.2", "3.3", "4.1", "4.2"] },
    { "id": 3, "tasks": ["3.4", "4.3", "6.1", "7.1"] },
    { "id": 4, "tasks": ["6.2", "7.2", "8.1"] },
    { "id": 5, "tasks": ["8.2", "8.3", "8.4"] },
    { "id": 6, "tasks": ["8.5", "8.6", "8.7", "8.8", "9.1"] },
    { "id": 7, "tasks": ["9.2", "9.3", "9.4", "9.5", "9.6", "10.1"] },
    { "id": 8, "tasks": ["10.2", "10.3", "10.4", "10.5", "10.6"] },
    { "id": 9, "tasks": ["12.1", "12.2", "12.3", "13.1", "15.1", "15.4", "15.6", "16.1"] },
    { "id": 10, "tasks": ["13.2", "13.3", "13.4", "14.1", "15.2", "15.3", "15.5", "15.7", "15.8"] },
    { "id": 11, "tasks": ["13.5", "13.6", "14.2", "17.1", "17.2", "17.3"] },
    { "id": 12, "tasks": ["19.1", "19.2"] },
    { "id": 13, "tasks": ["19.3", "20.1", "20.2", "20.3"] },
    { "id": 14, "tasks": ["21.1", "21.2", "22.1"] },
    { "id": 15, "tasks": ["21.3", "22.2", "24.1", "25.1"] },
    { "id": 16, "tasks": ["22.3", "23.1", "23.2", "24.2", "25.2"] },
    { "id": 17, "tasks": ["23.3", "25.3"] },
    { "id": 18, "tasks": ["23.4"] },
    { "id": 19, "tasks": ["27.1", "27.2", "27.3", "28.1", "28.2", "28.3", "28.4"] }
  ]
}
```
