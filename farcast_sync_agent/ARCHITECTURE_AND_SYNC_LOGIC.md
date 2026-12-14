# 📘 FarCast DB — Sync Agent Architecture & Synchronization Logic

> **Location:** `farcast_sync_agent/`  
> **Target Database:** Supabase Cloud PostgreSQL  
> **Trigger Mechanisms:** Manual ([`run_sync.bat`](run_sync.bat)) or Automated ([`setup_scheduler.bat`](setup_scheduler.bat))

---

## 1. Executive Summary & Purpose

The **FarCast Sync Agent** is an autonomous, standalone ingestion pipeline. Its purpose is to bridge files located on the company's internal network file server (`\\in-fs1\Farcast R&D\Farcast 2.0\...`) directly into the production **Supabase PostgreSQL** cloud database.

### Key Capabilities:
1. **Direct Network Integration:** Reads registration workbooks, nomenclature sheets, cytokine runs, and histopathology master files directly from the office UNC network paths.
2. **File-Lock Immunity:** If a scientist has an Excel file open in Excel on their computer, the agent automatically creates a temporary shadow copy to avoid `PermissionError` file-lock crashes.
3. **Idempotent Data Sync:** Can be run multiple times safely without creating duplicates or corrupting existing records.
4. **Nomenclature Intelligence:** Automatically maps raw arms (`ARM1`, `RXA`, `RxB`) to exact drug combinations based on tumor indication.
5. **Zero-Downtime Portal Cache Invalidation:** Calls the web portal's `/api/refresh` endpoint so new data appears live instantly.
6. **Audit & Alerting:** Logs runs into Supabase `audit_logs` and emails detailed HTML digests (or crash alerts).

---

## 2. End-to-End Architecture Workflow

```mermaid
flowchart TD
    subgraph Office_Server ["Office Server (\\in-fs1\Farcast R&D)"]
        A1["Sample Registration Sheet\n(Post ReBoot all sample data.xlsx)"]
        A2["Cytokine Masterfiles\n(Run XXX masterfileformat.xlsx)"]
        A3["Histopathology Masterfiles\n(*.xlsx in Processing/Archive)"]
        A4["Nomenclature Sheet\n(Nomenclature_protected_Mar2025.xlsx)"]
    end

    subgraph Sync_Agent ["farcast_sync_agent (Python Pipeline)"]
        B0["sync_all.py\n(Master Orchestrator)"]
        B1["metadata_sync.py\n(Schema standardizer)"]
        B2["assay_sync.py\n(Cytokine & Histo parsers)"]
        B3["nomenclature_resolver.py\n(Indication + Arm mapper)"]
        B4["email_notifier.py\n(HTML summary or alerts)"]
    end

    subgraph Supabase ["Supabase Cloud Database (PostgreSQL)"]
        C1[("metadata")]
        C2[("assay_cytokine")]
        C3[("assay_histopathology")]
        C4[("overlay")]
        C5[("audit_logs")]
    end

    subgraph Portal ["FarCast Web Portal (Railway / Local)"]
        D1["/api/refresh\n(Reload in-memory cache)"]
    end

    A1 -->|Resilient Read| B1
    A2 -->|Run Scan| B2
    A3 -->|Recursive Walk| B2
    A4 -->|Indication Tabs| B3

    B0 --> B1
    B0 --> B2
    B0 --> B3

    B1 -->|Atomic Upsert| C1
    B2 -->|Atomic Upsert| C2
    B2 -->|Atomic Upsert| C3
    B3 -->|Regenerate Table| C4
    B0 -->|Append Log| C5

    B0 -->|Ping HTTP GET/POST| D1
    B0 -->|Send Report| B4
```

---

## 3. Deep Dive: How the Code Works if Data is Already Present

A critical feature of the Sync Agent is **idempotency**: whether running for the first time or re-running on an already populated database, it maintains total integrity. 

Here is exactly how existing data is handled across each table:

### A. The Clinical `metadata` Table (`metadata_sync.py`)
* **Strategy:** **Chunked Atomic Upsert (Delete-then-Insert)**
* **Batch Size:** `500` samples per transaction (`CHUNK_SIZE = 500`).
* **Execution Logic:**
  ```python
  for start in range(0, len(df), CHUNK_SIZE):
      chunk = df.iloc[start:start + CHUNK_SIZE]
      chunk_sids = chunk['Sample_ID'].unique().tolist()

      with conn.begin():
          # 1. Delete any existing rows in Supabase matching these Sample_IDs
          conn.execute(
              text('DELETE FROM "metadata" WHERE "Sample_ID" = ANY(:sids)'),
              {'sids': chunk_sids}
          )
          # 2. Append the fresh rows from the current Excel file
          chunk.to_sql('metadata', conn, if_exists='append', index=False)
  ```
* **What happens to already present data?**
  1. **Modified Sample:** If a sample `FBR1Y240116` was already in the database and a user changed its `CancerType` or added a `FinalQualification` in the Excel sheet, the old row is cleanly removed and the new row is written.
  2. **Unchanged Sample:** The old row is replaced with the identical fresh row. No duplicate rows are ever created.
  3. **New Sample:** The delete statement matches 0 rows, and the new sample is appended.
  4. **Atomicity Guarantee:** Because `DELETE` and `to_sql` run inside `with conn.begin():`, if network drops midway through a chunk, the transaction rolls back, leaving no half-inserted state.

---

### B. The `assay_cytokine` Table (`assay_sync.py`)
* **Strategy:** **Per-Sample Chunked Atomic Replacement**
* **Execution Logic:**
  ```python
  for start in range(0, len(combined), CHUNK_SIZE):
      chunk = combined.iloc[start:start + CHUNK_SIZE]
      chunk_sids = chunk['Sample_ID'].unique().tolist()
      with conn.begin():
          conn.execute(
              text('DELETE FROM "assay_cytokine" WHERE "Sample_ID" = ANY(:sids)'),
              {'sids': chunk_sids}
          )
          chunk.to_sql('assay_cytokine', conn, if_exists='append', index=False)
  ```
* **What happens to already present data?**
  * Cytokine data often has multiple rows per sample (e.g., T0, T72, various treatment arms).
  * If a sample `FBR1Y240116` has 12 cytokine rows currently in Supabase and the office directory re-processes that run, all 12 old rows for that sample are deleted, and the new rows are inserted.
  * Samples belonging to older runs that are *not* part of the current file scan remain completely untouched in the database.

---

### C. The `assay_histopathology` Table (`assay_sync.py`)
* **Strategy:** **Per-Sample Chunked Atomic Replacement**
* **Execution Logic:**
  ```python
  for start in range(0, len(combined), CHUNK_SIZE):
      chunk = combined.iloc[start:start + CHUNK_SIZE]
      chunk_sids = chunk['Sample_ID'].unique().tolist()
      with conn.begin():
          conn.execute(
              text('DELETE FROM "assay_histopathology" WHERE "Sample_ID" = ANY(:sids)'),
              {'sids': chunk_sids}
          )
          chunk.to_sql('assay_histopathology', conn, if_exists='append', index=False)
  ```
* **What happens to already present data?**
  * Histopathology masterfiles contain explant-level quantification (`Plate_NO`, `Tumor_%`, `Ki67`, `CD8_TILs`, etc.).
  * If a histopathology file is updated on the server (e.g., pathologist adds CD8 scores or re-grades necrosis), the agent deletes the existing rows for that sample and populates the updated data.
  * If an Excel file on the server has no changes, it safely overwrites the sample's existing rows with identical values.

---

### D. The `overlay` Table (`nomenclature_resolver.py`)
* **Strategy:** **Strict Evidence-Based Table Re-computation (Drop & Replace)**
* **Execution Logic:**
  ```python
  with engine.connect() as conn:
      with conn.begin():
          conn.execute(text('DROP TABLE IF EXISTS "overlay" CASCADE;'))
          df_overlay.to_sql('overlay', conn, if_exists='replace', index=False)
          conn.execute(text('CREATE INDEX IF NOT EXISTS idx_overlay_sid ON "overlay"("Sample_ID");'))
          conn.execute(text('CREATE INDEX IF NOT EXISTS idx_overlay_arm ON "overlay"("Arm_Code");'))
  ```
* **Why recreate the entire table?**
  * The `overlay` table is a **derived view** connecting `(Sample_ID, Arm_Code)` &rarr; `Drug`.
  * **Strict Histopathology-Only Arm Rule:** It queries active arms **strictly from `assay_histopathology`**. Arm codes in Cytokine and other assays are uncleaned and non-standardized (e.g. `ANTICD3_ACTUAL`, `EXO+LYSIS`, etc.); only Histopathology arm codes are cleaned and proper.
  * It queries Supabase directly:
    1. Gets all active arms present in `assay_histopathology` (excluding Cytokine and other assays).
    2. Gets the `CancerType` for each sample from `metadata`.
    3. Looks up the indication tab in `Nomenclature_protected_Mar2025.xlsx`.
    4. Resolves the exact drug name (e.g., `Nivolumab`, `Pembrolizumab + Carboplatin`).
  * By dropping and recreating `overlay` atomically:
    * **Zero Stale Records:** If an arm was deleted from an assay, its overlay entry is automatically eliminated.
    * **Instant Nomenclature Propagation:** If the science team modifies drug names or adds a new arm in `Nomenclature_protected_Mar2025.xlsx`, all existing samples update instantly on the next sync.
    * **Zero Phantom Arms:** Only samples with genuine assay data receive overlay rows (no fake baseline arms).

---

### E. The `audit_logs` Table (`sync_all.py`)
* **Strategy:** **Append-Only Immutable Ledger**
* **Execution Logic:**
  * Every execution writes a new record into `audit_logs`:
    * `actor_email`: `'system_office_cron'`
    * `action`: `'OFFICE_SERVER_SYNC'`
    * `details`: JSON payload containing runtime duration, row counts, warnings, and success/failure status.
    * `timestamp`: Current database timestamp `NOW()`.

---

## 4. Pipeline Execution Lifecycle (Step-by-Step)

When `sync_all.py` is executed, the following 6 phases occur in sequence:

### Phase 1: Database Pre-Flight Check (`get_verified_db_engine`)
* Tests connection to Supabase using `SELECT 1`.
* If a network hiccup occurs, it retries up to 3 times (`MAX_NETWORK_RETRIES`) with a 5-second backoff (`RETRY_DELAY_SECONDS`).
* Automatically formats `postgres://` to `postgresql+psycopg2://`.

### Phase 2: Metadata Synchronization (`metadata_sync.py`)
1. Reads `Post ReBoot all sample data_2020 to till.xlsx`.
2. Uses `read_excel_resilient()`: If the file is open by a user, it copies it to a `%TEMP%` file first, avoiding OS file locks.
3. Standardizes column headers using `COL_MAP` (e.g., `Register` &rarr; `Sample_ID`, `CASE No` &rarr; `CaseNo`).
4. Maps `RegisterType` to `Study` (only `R&D` and `Biopharma`).
5. Drops unneeded `Unnamed:` columns and strips whitespace.
6. Performs chunked delete-then-insert into Supabase `metadata`.

### Phase 3: Assay File Extraction & Sync (`assay_sync.py`)
* **Cytokines:**
  1. Inspects `\\in-fs1\...\Assays\Cytokine\` for all run directories.
  2. Finds files matching `*masterfileformat*.xlsx`.
  3. Maps analyte columns (`IP-10 (CXCL10)` &rarr; `IP-10_CXCL10`, etc.).
  4. Standardizes Arm strings (`RxA` &rarr; `RXA`, `Arm-1` &rarr; `ARM1`).
  5. Performs chunked atomic upsert into `assay_cytokine`.
* **Histopathology:**
  1. Recursively traverses `HISTOPATHOLOGY_DIR`, `HISTO_ARCHIVE_DIR`, and `HISTO_PROCESSING_DIR`.
  2. Identifies master sheets containing `Arms` and explant scoring metrics.
  3. Extracts Sample ID from sheet column or filename prefix.
  4. Performs chunked atomic upsert into `assay_histopathology`.

### Phase 4: Treatment Overlay Resolution (`nomenclature_resolver.py`)
1. Parses `Nomenclature_protected_Mar2025.xlsx` across all indication sheets (`HNSCC`, `CaBr`, `Ovary`, `RCC`, `Prostrate`, `Lung`, `CRC`, `Gastric`, `PBMC`, `Esophagus`).
2. Builds two lookup levels:
   * **Level 1 (Indication-Specific):** `(Indication, Arm)` &rarr; `Drug` (e.g. `('HNSCC', 'RXB')` &rarr; `Cisplatin`).
   * **Level 2 (Global Fallback):** `Arm` &rarr; `Drug`.
3. Resolves each sample's cancer type to the correct sheet using `INDICATION_SHEET_MAP`.
4. Fetches active arms **exclusively from `assay_histopathology`** (arms from Cytokines and other assays are ignored because their arm codes are uncleaned and non-standardized).
5. Resolves arms:
   * Checks `(Indication, Arm)`.
   * Normalizes numbered arms (`ARM1` &rarr; `RXA`, `ARM2` &rarr; `RXB`).
   * Special case: `RXA`, `ARM1`, `T0` default to `'Control'` if no other drug specified.
6. Replaces the `overlay` table in Supabase.

### Phase 5: Portal Cache Invalidation (`reload_portal_caches`)
1. Sends an HTTP request to `LOCAL_REFRESH_URL` (`http://localhost:5052/api/refresh`).
2. Sends an HTTP request to `RAILWAY_APP_URL` (`https://<railway-domain>/api/refresh`).
3. The web portal reloads its internal in-memory assay dictionary and stats, allowing web users to see the new data immediately without redeploying.

### Phase 6: Post-Flight Logging & Alerting (`email_notifier.py`)
* Always logs details into local `logs/sync_YYYY-MM-DD_HH-MM-SS.log` and `logs/sync_latest.log`.
* Records execution into Supabase `audit_logs`.
* Sends HTML email:
  * **On Success:** Summary table of all rows upserted, elapsed time, and list of any unmatched arms.
  * **On Failure:** High-priority red alert with full Python stack trace and path to the log file.

---

## 5. Resilience & Fault Tolerance Engineering

| Potential Problem | How the Sync Agent Protects the System |
| :--- | :--- |
| **Excel file is open by a colleague** | `read_excel_resilient()` catches `PermissionError` and creates a local temporary copy to read the data without disturbing the user. |
| **Network disconnects midway** | Chunked writes use transactional context (`with conn.begin():`). If a chunk fails, it rolls back; no half-written or corrupted chunks remain. |
| **Transient Database connection drop** | `get_verified_db_engine()` executes 3 retry attempts with exponential backoff before failing. |
| **Assay column naming variations** | `HISTO_COL_MAP` and `CYTO_COL_MAP` automatically translate common typos or legacy aliases (`cas-3_tumor` &rarr; `Cas-3`, `ki67` &rarr; `Ki67`). |
| **Inconsistent Arm naming** | `standardize_arm()` strips spaces, hyphens, and underscores and converts to uppercase (`rx a` &rarr; `RXA`, `Arm - 02` &rarr; `ARM2`). |
| **Zero portal downtime needed** | Instead of restarting backend containers, the agent pings `/api/refresh` to hot-reload in-memory data structures. |

---

## 6. How to Run & Automate

### Manual Run:
* Double-click [`run_sync.bat`](run_sync.bat) or run in terminal:
  ```cmd
  cd farcast_sync_agent
  python sync_all.py
  ```

### Automated Scheduling:
* Right-click [`setup_scheduler.bat`](setup_scheduler.bat) &rarr; **Run as Administrator**.
* Select option:
  * `[1]` Weekly (Fridays at 8:00 PM)
  * `[2]` Daily (Every night at 11:00 PM)
  * `[3]` Hourly (Every 1 hour)
* Windows Task Scheduler will run the script in the background automatically.

