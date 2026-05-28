# Requirements Document

## Introduction

This feature delivers an enterprise-grade ESG (Environmental, Social, and Governance) data ingestion and analyst review system. The system accepts CSV exports from three corporate data sources — SAP fuel exports, utility electricity exports, and corporate travel exports — and processes them through a pipeline that preserves raw data, normalizes inconsistent records, flags suspicious or incomplete entries, and routes them through an analyst approval workflow with a full audit trail.

The system is designed for internal ESG analysts at enterprises that must report emissions and energy consumption data to regulators, auditors, and sustainability frameworks (e.g., GHG Protocol, CDP, GRI). Data quality, traceability, and auditability are first-class concerns.

---

## Glossary

- **Tenant**: An organizational unit (e.g., a company or business division) that owns its own isolated data within the system.
- **Upload**: A single CSV file submission event, associated with a Tenant, a data source type, and a timestamp.
- **RawRecord**: An unmodified row from an uploaded CSV file, stored verbatim as received.
- **NormalizedRecord**: A structured, unit-normalized representation of a RawRecord, produced by the ingestion pipeline.
- **ReviewIssue**: A flag attached to a NormalizedRecord indicating a data quality problem detected during normalization (e.g., missing field, suspicious value, malformed date).
- **Approval**: A record of an analyst's decision to approve or reject a NormalizedRecord, including the analyst identity and timestamp.
- **AuditLog**: An immutable, append-only log entry recording every state-changing action in the system.
- **Lock**: A state applied to an approved NormalizedRecord that prevents further modification, signifying the record is finalized for audit or reporting.
- **Analyst**: An authenticated user with permission to review, approve, reject, and edit NormalizedRecords.
- **Ingestion Pipeline**: The server-side process that parses an uploaded CSV, creates RawRecords, produces NormalizedRecords, and generates ReviewIssues.
- **Data Source**: One of three supported CSV formats: SAP Fuel, Utility Electricity, or Corporate Travel.
- **Emission Factor**: A coefficient used to convert activity data (e.g., liters of fuel) into CO₂-equivalent emissions.
- **CO₂e**: Carbon dioxide equivalent, the standard unit for expressing greenhouse gas emissions.
- **Unit Normalization**: The process of converting heterogeneous units (e.g., gallons, liters, kWh, MWh) into a canonical unit for each data type.

---

## Requirements

### Requirement 1: Multi-Tenant Data Isolation

**User Story:** As an ESG platform administrator, I want each tenant's data to be fully isolated, so that one organization cannot access or affect another organization's records.

#### Acceptance Criteria

1. THE System SHALL associate every Upload, RawRecord, NormalizedRecord, ReviewIssue, Approval, and AuditLog with exactly one Tenant.
2. WHEN an authenticated user makes any API request, THE System SHALL scope all query results to the user's associated Tenant.
3. IF a request attempts to access a resource belonging to a different Tenant, THEN THE System SHALL return an HTTP 403 Forbidden response.
4. THE System SHALL enforce Tenant scoping at the database query layer, not only at the API layer.

---

### Requirement 2: CSV File Upload

**User Story:** As an ESG analyst, I want to upload CSV files from SAP, utility providers, and travel systems, so that I can bring raw source data into the review system.

#### Acceptance Criteria

1. THE System SHALL accept CSV file uploads via the following endpoints:
   - `POST /upload/sap` for SAP fuel export files
   - `POST /upload/utility` for utility electricity export files
   - `POST /upload/travel` for corporate travel export files
2. WHEN a CSV file is uploaded, THE System SHALL create an Upload record for all upload attempts including rejected files, capturing: tenant ID, data source type, original filename, upload timestamp, uploader identity, and upload status.
3. THE System SHALL accept CSV files up to 50 MB in size.
4. IF an uploaded file is not valid UTF-8 encoded text, THEN THE System SHALL reject the upload with an HTTP 400 response and a descriptive error message, regardless of whether the encoding issue was detected before or during processing.
5. IF an uploaded file has zero data rows (empty or header-only), THEN THE System SHALL reject the upload with an HTTP 400 response indicating the file contains no processable data.
6. WHEN a file is accepted, THE System SHALL return an HTTP 202 response containing the Upload ID and a status of `processing`.

---

### Requirement 3: Raw Record Preservation

**User Story:** As an ESG auditor, I want every uploaded CSV row to be stored exactly as received, so that I can always trace a normalized record back to its original source data.

#### Acceptance Criteria

1. WHEN an Upload is accepted, THE Ingestion Pipeline SHALL create one RawRecord per CSV data row, storing the full row content as a JSON object keyed by column header.
2. THE System SHALL preserve RawRecords immutably; no process SHALL modify or delete a RawRecord after creation.
3. THE System SHALL store the row index (1-based) of each RawRecord within its source Upload.
4. WHEN a RawRecord is created, THE System SHALL record the Upload ID, Tenant ID, row index, raw column data, and creation timestamp.
5. THE System SHALL retain RawRecords for the lifetime of the associated Upload.

---

### Requirement 4: Data Normalization

**User Story:** As an ESG analyst, I want raw CSV data automatically normalized into a consistent structure, so that I can compare and aggregate records across different data sources.

#### Acceptance Criteria

1. WHEN a RawRecord is created from a SAP fuel export, THE Ingestion Pipeline SHALL produce a NormalizedRecord containing: date (ISO 8601), fuel type, quantity in liters, site identifier, cost center, and CO₂e estimate in kilograms.
2. WHEN a RawRecord is created from a utility electricity export, THE Ingestion Pipeline SHALL produce a NormalizedRecord containing: date (ISO 8601), meter identifier, quantity in kWh, location, supplier name, and CO₂e estimate in kilograms.
3. WHEN a RawRecord is created from a corporate travel export, THE Ingestion Pipeline SHALL produce a NormalizedRecord containing: date (ISO 8601), traveler identifier (anonymized), origin, destination, transport mode, distance in kilometers, and CO₂e estimate in kilograms.
4. WHEN a quantity field is expressed in a non-canonical unit (e.g., gallons, MWh, miles), THE Ingestion Pipeline SHALL convert it to the canonical unit and record both the original value and the original unit together on the NormalizedRecord; recording only one without the other is not permitted.
5. WHEN a date field is parseable but not in ISO 8601 format (e.g., `MM/DD/YYYY`, `DD-Mon-YYYY`), THE Ingestion Pipeline SHALL convert it to ISO 8601 and record the original date string on the NormalizedRecord.
6. THE NormalizedRecord SHALL carry a `normalization_status` field with one of the values: `clean`, `normalized_with_warnings`, or `failed`.
7. IF a RawRecord cannot be normalized at all (e.g., completely unparseable row), THEN THE Ingestion Pipeline SHALL set `normalization_status` to `failed` and create a ReviewIssue of type `normalization_failure`.

---

### Requirement 5: Data Quality Detection

**User Story:** As an ESG analyst, I want the system to automatically flag suspicious or incomplete records, so that I can focus my review effort on records that need attention.

#### Acceptance Criteria

1. WHEN a required field (date, quantity, site/location identifier) is missing or empty in a RawRecord, THE Ingestion Pipeline SHALL create a ReviewIssue of type `missing_field` linked to the resulting NormalizedRecord.
2. WHEN a numeric quantity value is zero or negative, THE Ingestion Pipeline SHALL create a ReviewIssue of type `suspicious_value` linked to the NormalizedRecord.
3. WHEN a numeric quantity value exceeds three standard deviations from the mean of all other records in the same Upload for the same field, THE Ingestion Pipeline SHALL create a ReviewIssue of type `statistical_outlier` linked to the NormalizedRecord.
4. WHEN a date field cannot be parsed into any recognized date format, THE Ingestion Pipeline SHALL create a ReviewIssue of type `malformed_date` linked to the NormalizedRecord.
5. WHEN a duplicate row is detected within the same Upload (identical raw column values), THE Ingestion Pipeline SHALL create a ReviewIssue of type `duplicate_row` on the later-occurring NormalizedRecord.
6. THE ReviewIssue SHALL record: issue type, severity (`warning` or `error`), a human-readable description, the affected field name, and the raw value that triggered the issue.
7. THE System SHALL allow a NormalizedRecord to have zero or more ReviewIssues.

---

### Requirement 6: Analyst Review Dashboard

**User Story:** As an ESG analyst, I want a dashboard that shows me all normalized records and their issues, so that I can efficiently review and act on data quality problems.

#### Acceptance Criteria

1. THE System SHALL expose a `GET /records` endpoint that returns a paginated list of NormalizedRecords for the authenticated Tenant, including associated ReviewIssues and approval status.
2. THE `GET /records` endpoint SHALL support filtering by: data source type, upload ID, normalization status, approval status, and presence of open ReviewIssues.
3. THE System SHALL expose a `GET /issues` endpoint that returns a paginated list of open ReviewIssues for the authenticated Tenant, ordered by severity descending then by creation timestamp ascending.
4. WHEN a NormalizedRecord has one or more ReviewIssues of severity `error`, THE System SHALL include an `has_errors` flag set to `true` in the record's API response.
5. THE Frontend SHALL display NormalizedRecords in a tabular view with columns for: date, source type, quantity, unit, site/location, CO₂e, normalization status, issue count, and approval status.
6. THE Frontend SHALL visually distinguish records with open issues using color-coded indicators (yellow for warnings, red for errors).
7. THE Frontend SHALL allow analysts to filter and sort the records table by any displayed column.

---

### Requirement 7: Analyst Edit Before Approval

**User Story:** As an ESG analyst, I want to correct field values on a NormalizedRecord before approving it, so that I can fix data quality issues without rejecting valid records.

#### Acceptance Criteria

1. THE System SHALL allow an authenticated Analyst to update editable fields on a NormalizedRecord that has not yet been approved or locked.
2. WHEN an Analyst edits a NormalizedRecord, THE System SHALL create an AuditLog entry recording: the analyst identity, timestamp, field name, previous value, and new value.
3. WHEN an Analyst edits a NormalizedRecord, THE System SHALL preserve the original NormalizedRecord field values in the AuditLog; THE System SHALL NOT overwrite the associated RawRecord.
4. IF an Analyst attempts to edit a NormalizedRecord with an `approved` or `locked` status, THEN THE System SHALL return an HTTP 409 Conflict response; the associated RawRecord SHALL remain unaffected by this restriction and may still be read.
5. WHEN an Analyst resolves a ReviewIssue by editing the flagged field to a valid value, THE System SHALL allow the Analyst to mark the ReviewIssue as `resolved`.

---

### Requirement 8: Approval Workflow

**User Story:** As an ESG analyst, I want to approve or reject individual normalized records, so that only verified data is included in ESG reports.

#### Acceptance Criteria

1. THE System SHALL expose a `POST /approve/:id` endpoint that sets a NormalizedRecord's status to `approved` and creates an Approval record.
2. THE System SHALL expose a `POST /reject/:id` endpoint that sets a NormalizedRecord's status to `rejected` and creates an Approval record with a required rejection reason.
3. WHEN a NormalizedRecord's status is successfully updated to `approved`, THE System SHALL create an Approval record containing: analyst identity, decision (`approved`), timestamp, and any analyst notes.
4. WHEN a NormalizedRecord's status is successfully updated to `rejected`, THE System SHALL create an Approval record containing: analyst identity, decision (`rejected`), rejection reason (required, minimum 10 characters), and timestamp.
5. IF an Analyst attempts to approve a NormalizedRecord that has open ReviewIssues of severity `error`, THEN THE System SHALL return an HTTP 422 Unprocessable Entity response with a message listing the blocking issues.
6. IF an Analyst attempts to approve or reject a NormalizedRecord with status `locked`, THEN THE System SHALL return an HTTP 409 Conflict response.
7. WHEN a NormalizedRecord is approved or rejected, THE System SHALL create an AuditLog entry for the action.

---

### Requirement 9: Audit Lock

**User Story:** As an ESG compliance officer, I want to lock approved records so they cannot be modified, so that the data submitted to regulators or auditors is immutable.

#### Acceptance Criteria

1. THE System SHALL expose a `POST /lock/:id` endpoint that sets an approved NormalizedRecord's status to `locked`.
2. IF a NormalizedRecord's status is not `approved` at the time of a lock request, THEN THE System SHALL return an HTTP 422 Unprocessable Entity response.
3. WHEN a NormalizedRecord is locked, THE System SHALL create an AuditLog entry recording: the analyst identity, timestamp, and the record ID.
4. WHILE a NormalizedRecord has status `locked`, THE System SHALL reject any attempt to edit, approve, or reject it with an HTTP 409 Conflict response.
5. THE System SHALL NOT provide any endpoint or mechanism to unlock a locked NormalizedRecord.
6. THE Frontend SHALL display locked records with a distinct visual indicator (e.g., a padlock icon) and disable all action buttons for those records.

---

### Requirement 10: Audit Trail

**User Story:** As an ESG auditor, I want a complete, immutable log of every action taken on every record, so that I can reconstruct the full history of any data point.

#### Acceptance Criteria

1. THE System SHALL create an AuditLog entry for every state-changing action, including: upload creation, normalization completion, record edit, approval, rejection, and lock.
2. THE AuditLog SHALL be append-only; no process SHALL update or delete an AuditLog entry after creation.
3. EACH AuditLog entry SHALL contain: entry ID, tenant ID, actor identity, action type, target entity type, target entity ID, timestamp, and a JSON snapshot of relevant before/after field values.
4. THE System SHALL expose audit log data as part of the NormalizedRecord detail response, returning all AuditLog entries for that record ordered by timestamp ascending.
5. THE System SHALL enforce AuditLog immutability at the database layer using insert-only permissions or equivalent constraint on the audit log table.

---

### Requirement 11: Upload Status Tracking

**User Story:** As an ESG analyst, I want to see the processing status of each upload, so that I know when data is ready for review.

#### Acceptance Criteria

1. THE Upload record SHALL maintain a `status` field with one of the values: `pending`, `processing`, `completed`, `failed`.
2. WHEN ingestion begins for an Upload, THE System SHALL set the Upload status to `processing`.
3. WHEN all RawRecords and NormalizedRecords for an Upload have been created, THE System SHALL set the Upload status to `completed` and record the total row count, normalized count, and issue count.
4. IF the Ingestion Pipeline encounters an unrecoverable error processing an Upload, THEN THE System SHALL set the Upload status to `failed` and store the error message on the Upload record.
5. THE Frontend SHALL display upload history with status indicators and summary statistics (total rows, issues found, records approved).

---

### Requirement 12: Sample Data with Intentional Quality Issues

**User Story:** As a developer or tester, I want sample CSV files that contain realistic data quality problems, so that I can verify the ingestion pipeline handles real-world messiness correctly.

#### Acceptance Criteria

1. THE System SHALL include a sample SAP fuel CSV file containing: at least one row with a missing site identifier, at least one row with quantity expressed in gallons instead of liters, at least one row with a date in `MM/DD/YYYY` format, and at least one row with a suspiciously large quantity value.
2. THE System SHALL include a sample utility electricity CSV file containing: at least one row with a missing meter identifier, at least one row with quantity expressed in MWh instead of kWh, at least one row with a malformed date string, and at least one duplicate row.
3. THE System SHALL include a sample corporate travel CSV file containing: at least one row with a missing destination, at least one row with distance expressed in miles instead of kilometers, at least one row with a zero-value distance, and at least one row with an unrecognized transport mode.
4. THE sample files SHALL contain a minimum of 20 data rows each to provide statistically meaningful outlier detection; IF the sample files are absent at system initialization time, THEN THE System SHALL treat this as a fatal configuration error and prevent startup.

---

### Requirement 13: Documentation Artifacts

**User Story:** As a developer joining the project, I want architecture and decision documentation, so that I can understand the system's design rationale without reverse-engineering the code.

#### Acceptance Criteria

1. THE System SHALL include a `MODEL.md` file describing every database model, its fields, field types, constraints, and relationships.
2. THE System SHALL include a `DECISIONS.md` file documenting key architectural decisions using an ADR (Architecture Decision Record) format, covering: choice of Django + DRF, PostgreSQL, multi-tenancy approach, normalization pipeline design, and audit log immutability strategy.
3. THE System SHALL include a `TRADEOFFS.md` file explicitly listing what was simplified or deferred and why, covering at minimum: synchronous vs. asynchronous ingestion, single-tenant vs. multi-tenant auth, and omitted features.
4. THE System SHALL include a `SOURCES.md` file citing emission factor sources, unit conversion references, and any external standards referenced in the implementation.
