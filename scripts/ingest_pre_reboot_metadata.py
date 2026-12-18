import os
import pandas as pd
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(os.path.join(BASE_DIR, ".env"))

DEFAULT_DB_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres.nviuiklcusydkxoctlsj:farcast2026@aws-0-ap-northeast-1.pooler.supabase.com:5432/postgres"
).strip()
if DEFAULT_DB_URL.startswith("postgres://"):
    DEFAULT_DB_URL = DEFAULT_DB_URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif DEFAULT_DB_URL.startswith("postgresql://"):
    DEFAULT_DB_URL = DEFAULT_DB_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

EXCEL_PATH = os.path.join(
    BASE_DIR,
    "Sample Metrics Sheet_Pathology details_ Images, Score & Block Details_biorepository .xlsb.xlsx"
)

def main():
    print(f"Loading Master Sheet from: {EXCEL_PATH}")
    df = pd.read_excel(EXCEL_PATH, sheet_name="Master Sheet", dtype=str)
    print(f"Raw shape: {df.shape}")

    # Drop completely empty / unnamed columns
    cols_to_keep = [c for c in df.columns if not str(c).startswith("Unnamed:")]
    df = df[cols_to_keep].copy()

    # Drop rows without MBT
    df["MBT"] = df["MBT"].fillna("").astype(str).str.strip()
    df = df[df["MBT"].ne("") & df["MBT"].ne("nan")].copy()
    print(f"Valid rows with MBT: {len(df)}")

    # Clean column names for SQL
    col_mapping = {
        "S.No.": "s_no",
        "S.No": "s_no",
        "Year ": "year",
        "Year": "year",
        "Month": "month",
        "Date": "collection_date",
        "MBT": "mbt",
        "Study Name": "study_name",
        "Study 1": "study_1",
        "Study 2": "study_2",
        "Cancer Type": "cancer_type",
        "Main Cancer Types": "main_cancer_type",
        "Primary Study": "primary_study",
        "Physician": "physician",
        "Hospital": "hospital",
        "Relationship Name": "relationship_name",
        "Type of Relationship": "type_of_relationship",
        "Age": "age",
        "Gender": "gender",
        "pTNM": "ptnm",
        "Type of procedure": "procedure_type",
        "Sample Type": "sample_type",
        "T0/FFPE Block Availability": "t0_ffpe_block_availability",
        "T72-FFPE Block Availability": "t72_ffpe_block_availability",
        "FFPE Block Availability": "ffpe_block_availability",
        "T0 Images ": "t0_images",
        "T0 Images": "t0_images",
        "Markers": "markers_t0",
        "T72 Images": "t72_images",
        "Markers2": "markers_t72",
        "T0 Score": "t0_score",
        "T72 Score": "t72_score",
        "Final Qualification": "final_qualification",
        "final qualification": "final_qualification",
        "Qualification Status": "qualification_status",
        "Comments": "comments",
        "Column3": "column3",
    }

    df = df.rename(columns={k: v for k, v in col_mapping.items() if k in df.columns})

    # Ensure standard columns exist
    expected_cols = [
        "s_no", "year", "month", "collection_date", "mbt", "study_name", "study_1", "study_2",
        "cancer_type", "main_cancer_type", "primary_study", "physician", "hospital",
        "relationship_name", "type_of_relationship", "age", "gender", "ptnm",
        "procedure_type", "sample_type", "t0_ffpe_block_availability", "t72_ffpe_block_availability",
        "ffpe_block_availability", "t0_images", "markers_t0", "t72_images", "markers_t72",
        "t0_score", "t72_score", "qualification_status", "final_qualification", "comments", "column3"
    ]
    for col in expected_cols:
        if col not in df.columns:
            df[col] = ""

    # Clean fields
    for c in expected_cols:
        if c == "collection_date":
            df[c] = pd.to_datetime(df[c], errors="coerce").dt.strftime("%Y-%m-%d").fillna("")
        elif c in ["year", "s_no"]:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int).astype(str).replace("0", "")
        else:
            df[c] = df[c].fillna("").astype(str).str.strip().replace({"nan": "", "None": "", "NaT": "", "NaN": ""})

    # Normalize T0/T72 FFPE Block Availability & compute combined ffpe_block_availability
    def _norm_yes_no(val: str) -> str:
        v = val.strip().lower()
        if v == "yes":
            return "Yes"
        if v == "no":
            return "No"
        return val.strip()

    df["t0_ffpe_block_availability"] = df["t0_ffpe_block_availability"].apply(_norm_yes_no)
    df["t72_ffpe_block_availability"] = df["t72_ffpe_block_availability"].apply(_norm_yes_no)

    t0_yes = df["t0_ffpe_block_availability"].str.lower() == "yes"
    t72_yes = df["t72_ffpe_block_availability"].str.lower() == "yes"
    df["ffpe_block_availability"] = ""
    df.loc[t0_yes | t72_yes, "ffpe_block_availability"] = "Yes"

    # Move '1st level attrition' from primary_study to qualification_status and set primary_study to 'NA'
    attrition_mask = df["primary_study"].astype(str).str.strip().str.lower() == "1st level attrition"
    df.loc[attrition_mask, "qualification_status"] = "1st level attrition"
    df.loc[attrition_mask, "primary_study"] = "NA"

    # Keep only expected columns in exact order
    df = df[expected_cols].copy()

    engine = create_engine(DEFAULT_DB_URL, connect_args={"connect_timeout": 15})
    with engine.begin() as conn:
        print("Dropping old pre_reboot_metadata and creating updated schema in Supabase...")
        conn.execute(text("DROP TABLE IF EXISTS pre_reboot_metadata CASCADE;"))
        conn.execute(text("""
            CREATE TABLE pre_reboot_metadata (
                id SERIAL PRIMARY KEY,
                s_no TEXT,
                year TEXT,
                month TEXT,
                collection_date TEXT,
                mbt TEXT,
                study_name TEXT,
                study_1 TEXT,
                study_2 TEXT,
                cancer_type TEXT,
                main_cancer_type TEXT,
                primary_study TEXT,
                physician TEXT,
                hospital TEXT,
                relationship_name TEXT,
                type_of_relationship TEXT,
                age TEXT,
                gender TEXT,
                ptnm TEXT,
                procedure_type TEXT,
                sample_type TEXT,
                t0_ffpe_block_availability TEXT,
                t72_ffpe_block_availability TEXT,
                ffpe_block_availability TEXT,
                t0_images TEXT,
                markers_t0 TEXT,
                t72_images TEXT,
                markers_t72 TEXT,
                t0_score TEXT,
                t72_score TEXT,
                qualification_status TEXT,
                final_qualification TEXT,
                comments TEXT,
                column3 TEXT
            );
            CREATE INDEX idx_pre_reboot_mbt ON pre_reboot_metadata(mbt);
            CREATE INDEX idx_pre_reboot_cancer ON pre_reboot_metadata(main_cancer_type);
            CREATE INDEX idx_pre_reboot_year ON pre_reboot_metadata(year);
        """))

    print(f"Inserting {len(df)} rows into pre_reboot_metadata...")
    chunk_size = 2000
    for i in range(0, len(df), chunk_size):
        chunk = df.iloc[i:i + chunk_size]
        chunk.to_sql("pre_reboot_metadata", engine, if_exists="append", index=False, method="multi")
        print(f"  Inserted {min(i + chunk_size, len(df))} / {len(df)} rows...")

    with engine.connect() as conn:
        cnt = conn.execute(text("SELECT COUNT(*) FROM pre_reboot_metadata")).scalar()
        t0_cnt = conn.execute(text("SELECT COUNT(*) FROM pre_reboot_metadata WHERE LOWER(t0_ffpe_block_availability) = 'yes'")).scalar()
        t72_cnt = conn.execute(text("SELECT COUNT(*) FROM pre_reboot_metadata WHERE LOWER(t72_ffpe_block_availability) = 'yes'")).scalar()
        print(f"Done! Live Supabase pre_reboot_metadata: {cnt} rows | T0 FFPE=Yes: {t0_cnt} | T72 FFPE=Yes: {t72_cnt}")

if __name__ == "__main__":
    main()
