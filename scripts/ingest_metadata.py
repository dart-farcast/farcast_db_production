"""
FarCast DB — Metadata Ingestion Script
Ingests 'Post ReBoot all sample data_2020 to till.xlsx' into Supabase 'metadata' table.
Strictly excludes all samples where CancerType is 'healthy blood'.
Preserves exact schema columns and formats.
"""
import sys
import os
import pandas as pd
from sqlalchemy import text

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'farcast_sync_agent')))

from backend.database.data_loader import get_db_engine, extract_year
from farcast_sync_agent.metadata_sync import COL_MAP

EXCEL_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'Post ReBoot all sample data_2020 to till.xlsx'))

def run_metadata_ingestion():
    print("=" * 70)
    print("FARCAST DB — CLINICAL METADATA INGESTION (EXCLUDING HEALTHY BLOOD)")
    print("=" * 70)
    print(f"Reading: {EXCEL_PATH}")

    xl = pd.ExcelFile(EXCEL_PATH)
    sheet_name = 'All Sample 2020 to till ' if 'All Sample 2020 to till ' in xl.sheet_names else xl.sheet_names[0]
    print(f"Using sheet: '{sheet_name}'")

    raw_df = pd.read_excel(EXCEL_PATH, sheet_name=sheet_name, dtype=str)
    print(f"Total raw rows read from Excel: {len(raw_df)}")

    # 1. Clean and Map Columns
    df = raw_df.loc[:, ~raw_df.columns.astype(str).str.startswith("Unnamed:")].copy()
    df.rename(columns=COL_MAP, inplace=True)

    # 2. Normalize Study / RegisterType
    if 'RegisterType' in df.columns and not df['RegisterType'].isna().all():
        df['Study'] = df['RegisterType']
        df['PrimaryStudy'] = df['RegisterType']
    elif 'Study' in df.columns:
        df['PrimaryStudy'] = df['Study']
        df['RegisterType'] = df['Study']

    if 'FinalQualification' in df.columns:
        df['FinalQualification_Consolidated'] = df['FinalQualification']

    # 3. Clean Sample_ID
    df['Sample_ID'] = df['Sample_ID'].astype(str).str.strip().replace({'nan': '', 'None': '', 'NaN': ''})
    df = df[df['Sample_ID'].ne('') & df['Sample_ID'].ne('Register')]

    # 4. STRICT RULE: Filter out any "Healthy Blood" samples
    healthy_mask = df['CancerType'].astype(str).str.strip().str.lower() == 'healthy blood'
    healthy_count = healthy_mask.sum()
    print(f"Identified {healthy_count} 'Healthy Blood' samples to permanently exclude.")
    if healthy_count > 0:
        excluded_sids = df[healthy_mask]['Sample_ID'].tolist()
        print(f"  Excluded Sample IDs ({len(excluded_sids)}): {excluded_sids}")
        df = df[~healthy_mask].copy()

    # 5. Clean string whitespace
    for c in df.columns:
        df[c] = df[c].fillna('').astype(str).str.strip().replace({'nan': '', 'None': '', 'NaN': ''})

    # 6. Retrieve standard Supabase column schema
    engine = get_db_engine()
    with engine.connect() as conn:
        db_cols = [
            r[0] for r in conn.execute(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name='metadata' ORDER BY ordinal_position"
            )).fetchall()
        ]
        # Preserve Platform_Response overrides if present
        plat_rows = conn.execute(text('SELECT "Sample_ID", "Platform_Response" FROM "metadata" WHERE "Platform_Response" IS NOT NULL AND "Platform_Response" != \'\'')).fetchall()
        plat_map = {r[0].strip(): r[1].strip() for r in plat_rows if r[0]}

    for c in db_cols:
        if c not in df.columns:
            df[c] = ''

    if 'Platform_Response' in df.columns:
        df['Platform_Response'] = df['Sample_ID'].map(lambda s: plat_map.get(s, ''))

    # Reorder exactly to Supabase schema
    df = df[db_cols]
    print(f"\nPrepared {len(df)} standardized metadata rows across {df['Sample_ID'].nunique()} unique samples.")

    # 7. Atomic Table Replacement in Supabase
    print("\nUploading to Supabase 'metadata' table...")
    with engine.connect() as conn:
        with conn.begin():
            conn.execute(text('DROP TABLE IF EXISTS "metadata" CASCADE;'))
            df.to_sql('metadata', conn, if_exists='replace', index=False)
            conn.execute(text('CREATE INDEX IF NOT EXISTS idx_metadata_sample_id ON "metadata"("Sample_ID");'))
            conn.execute(text('CREATE INDEX IF NOT EXISTS idx_metadata_study ON "metadata"("Study");'))
            conn.execute(text('CREATE INDEX IF NOT EXISTS idx_metadata_cancer ON "metadata"("CancerType");'))

    print("Upload complete. Verifying live Supabase counts...")
    with engine.connect() as conn:
        total_meta = conn.execute(text('SELECT count(*) FROM "metadata"')).scalar()
        healthy_left = conn.execute(text('SELECT count(*) FROM "metadata" WHERE LOWER("CancerType") LIKE \'%healthy%blood%\'')).scalar()
        qualified_meta = conn.execute(text('SELECT count(*) FROM "metadata" WHERE "FinalQualification" = \'Qualified\'')).scalar()
        rd_meta = conn.execute(text('SELECT count(*) FROM "metadata" WHERE "Study" = \'R&D\'')).scalar()
        biopharma_meta = conn.execute(text('SELECT count(*) FROM "metadata" WHERE "Study" = \'Biopharma\'')).scalar()

    print("=" * 70)
    print("VERIFICATION RESULTS IN SUPABASE:")
    print(f"  Total Metadata Rows:       {total_meta} (Expected: 2169)")
    print(f"  Healthy Blood Rows Left:   {healthy_left} (Expected: 0)")
    print(f"  Qualified Samples:         {qualified_meta} (Expected: 1583)")
    print(f"  Internal R&D Samples:      {rd_meta} (Expected: 1929)")
    print(f"  Biopharma Samples:         {biopharma_meta} (Expected: 240)")
    print("=" * 70)

if __name__ == '__main__':
    run_metadata_ingestion()
