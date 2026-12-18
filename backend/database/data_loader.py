"""
FarCast DB v2 — Data Loader Module
Direct Database Loader: Loads multi-omics assay data, metadata, and overlay exclusively from PostgreSQL (Supabase Cloud).
No local file fallbacks.
"""
import os
import re
import pandas as pd
from sqlalchemy import create_engine, inspect, text

SID_ALIASES = ['sample_id', 'sampleid', 'sample id', 'register']
ARM_ALIASES = ['arms', 'arm', 'arm_code', 'treatment arms']

KNOWN_ASSAYS = {
    'assay_histopathology': 'Histopathology',
    'assay_cytokine':       'Cytokine Release Assay',
    'assay_nanostring':     'NanoString',
    'assay_mihc':           'mIHC',
    'assay_flow_cytometry': 'Flow Cytometry',
    'assay_flow':           'Flow Cytometry'
}


def extract_year(val) -> str:
    """Extract clean 4-digit year from date string or datetime value."""
    if not val or pd.isna(val):
        return ''
    s = str(val).strip()
    if not s or s.lower() in ('nan', 'none', 'null'):
        return ''
    if len(s) >= 4 and s[:4].isdigit() and 2010 <= int(s[:4]) <= 2035:
        return s[:4]
    if len(s) >= 4 and s[-4:].isdigit() and 2010 <= int(s[-4:]) <= 2035:
        return s[-4:]
    m = re.search(r'(20\d\d)', s)
    if m:
        return m.group(1)
    return ''


def clean_df(df: pd.DataFrame) -> pd.DataFrame:
    df = df.loc[:, ~df.columns.str.startswith('Unnamed:')]
    df.columns = df.columns.str.strip().str.replace('\n', ' ')
    for c in df.select_dtypes('object').columns:
        df[c] = df[c].str.strip()
    return df.fillna('')


def clean_drug_value(d, arm_code='') -> str:
    """Filter out unmapped arm codes (RXA, RXB, ARM1) and remarks/notes from drug values."""
    if not d or pd.isna(d):
        return ''
    d_clean = str(d).strip()
    if d_clean.lower() == 'control':
        return 'Control'
    d_upper = d_clean.upper()
    if any(phrase in d_upper for phrase in [
        'NOT MENTIONED', 'MISSED DETAILS', 'INSERT STUDY', 'TX RECEIVED WITH', 'DRUG DETAILS'
    ]):
        return ''
    if d_upper.startswith('ARM') or d_upper.startswith('RX'):
        return ''
    return d_clean


def is_sample_qualified(val) -> bool:
    """Determine if sample is qualified based on Final Qualification column."""
    if not val or pd.isna(val):
        return False
    v = str(val).strip().lower()
    if any(rej in v for rej in ('reject', 'compromised', 'contaminat', 'terminated', 'invalid', 'low tumor')):
        return False
    return v == 'qualified' or 'passed' in v


def find_col(df: pd.DataFrame, aliases: list):
    for c in df.columns:
        if c.strip().lower() in aliases:
            return c
    return None


# ── Default DB URL: PgBouncer transaction-mode pooler (port 6543) ─────────────
# Port 6543 = Supabase PgBouncer (transaction mode) — handles far more concurrent
# connections than the direct session-mode port 5432.
DEFAULT_DB_URL = "postgresql://postgres.nviuiklcusydkxoctlsj:farcast2026@aws-0-ap-northeast-1.pooler.supabase.com:6543/postgres"

def get_db_engine():
    from dotenv import load_dotenv
    load_dotenv()
    load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))
    load_dotenv(os.path.join(os.path.dirname(__file__), '..', '..', '.env'))

    db_url = os.environ.get('DATABASE_URL', '').strip() or DEFAULT_DB_URL

    # psycopg2 rejects Prisma-style ?pgbouncer=true query parameter
    db_url = re.sub(r'[?&]pgbouncer=true', '', db_url)
    if '?' not in db_url and '&' in db_url:
        db_url = db_url.replace('&', '?', 1)

    if db_url.startswith('postgres://'):
        db_url = db_url.replace('postgres://', 'postgresql+psycopg2://', 1)
    elif db_url.startswith('postgresql://'):
        db_url = db_url.replace('postgresql://', 'postgresql+psycopg2://', 1)

    return create_engine(
        db_url,
        # ── Connection pool tuning ───────────────────────────────────────────
        pool_size=10,          # keep 10 connections warm
        max_overflow=20,       # allow up to 30 total under burst load
        pool_pre_ping=True,    # test connection health before each checkout
        pool_recycle=300,      # recycle connections every 5 min (avoids stale TCP)
        connect_args={'connect_timeout': 15}
    )


def load_metadata() -> pd.DataFrame:
    """Load metadata table strictly from PostgreSQL database."""
    try:
        engine = get_db_engine()
        df = pd.read_sql_query(text('SELECT * FROM "metadata"'), engine)
        if not df.empty and 'Sample_ID' in df.columns:
            print(f"  Successfully loaded {len(df)} metadata rows from Database.")
            df = clean_df(df)

            # Strictly exclude Healthy Blood samples from all portal analysis & counts
            c_col = next((c for c in ['CancerType', 'Cancer Type', 'cancer_type'] if c in df.columns), None)
            if c_col:
                df = df[df[c_col].str.strip().str.lower() != 'healthy blood']
            
            # Enforce Study strictly equals RegisterType (R&D or Biopharma)
            if 'RegisterType' in df.columns:
                df['Study'] = df['RegisterType']
            elif 'Study' in df.columns:
                df['RegisterType'] = df['Study']

            # Extract Received Year from 'Sample Received Date' (or fallback 'CollectionDate')
            date_col = next((c for c in ['Sample Received Date', 'Sample_Received_Date', 'CollectionDate', 'DateOfCollection'] if c in df.columns), None)
            if date_col:
                df['Year'] = df[date_col].apply(extract_year)
            else:
                df['Year'] = ''
            return df
    except Exception as e:
        print(f"  [Metadata Loader Error] Failed loading metadata from Database: {e}")
    return pd.DataFrame()


def load_pre_reboot_metadata() -> pd.DataFrame:
    """Load pre-reboot historical bio-repository metadata table from PostgreSQL database."""
    try:
        engine = get_db_engine()
        df = pd.read_sql_query(text('SELECT * FROM "pre_reboot_metadata" ORDER BY id ASC'), engine)
        if not df.empty:
            print(f"  Successfully loaded {len(df)} pre-reboot metadata rows from Database.")
            return clean_df(df)
    except Exception as e:
        print(f"  [Pre-Reboot Loader Error] Failed loading pre_reboot_metadata from Database: {e}")
    return pd.DataFrame()


def compute_pre_reboot_stats(df: pd.DataFrame) -> dict:
    """Compute summary metrics for pre-reboot bio-repository samples."""
    if df.empty:
        return {
            'total_samples': 0,
            'years': {},
            'main_cancer_types': {},
            'primary_studies': {},
            'hospitals': {},
            'ffpe_available_count': 0,
            'scored_samples_count': 0,
            'image_samples_count': 0,
        }
    
    years = df['year'].replace('', pd.NA).dropna().value_counts().to_dict() if 'year' in df.columns else {}
    main_cancers = df['main_cancer_type'].replace('', pd.NA).dropna().value_counts().head(20).to_dict() if 'main_cancer_type' in df.columns else {}
    studies = df['primary_study'].replace('', pd.NA).dropna().value_counts().head(15).to_dict() if 'primary_study' in df.columns else {}
    hospitals = df['hospital'].replace('', pd.NA).dropna().value_counts().head(15).to_dict() if 'hospital' in df.columns else {}
    
    t0_ffpe_mask = (
        df['t0_ffpe_block_availability'].astype(str).str.strip().str.lower() == 'yes'
    ) if 't0_ffpe_block_availability' in df.columns else pd.Series(False, index=df.index)
    t72_ffpe_mask = (
        df['t72_ffpe_block_availability'].astype(str).str.strip().str.lower() == 'yes'
    ) if 't72_ffpe_block_availability' in df.columns else pd.Series(False, index=df.index)
    legacy_ffpe_mask = (
        df['ffpe_block_availability'].astype(str).str.strip().str.lower() == 'yes'
    ) if 'ffpe_block_availability' in df.columns else pd.Series(False, index=df.index)

    ffpe_count = int((t0_ffpe_mask | t72_ffpe_mask | legacy_ffpe_mask).sum())
    t0_ffpe_count = int(t0_ffpe_mask.sum())
    t72_ffpe_count = int(t72_ffpe_mask.sum())

    scored_mask = pd.Series(False, index=df.index)
    if 't0_score' in df.columns:
        scored_mask |= df['t0_score'].astype(str).str.strip().replace({'': pd.NA, 'nan': pd.NA, 'None': pd.NA}).notna()
    if 't72_score' in df.columns:
        scored_mask |= df['t72_score'].astype(str).str.strip().replace({'': pd.NA, 'nan': pd.NA, 'None': pd.NA}).notna()
    scored_count = int(scored_mask.sum())

    image_mask = pd.Series(False, index=df.index)
    for col in ['t0_images', 't72_images', 'markers_t0', 'markers_t72']:
        if col in df.columns:
            vals = df[col].astype(str).str.strip().str.lower()
            image_mask |= ~vals.isin({'', 'nan', 'none', 'na', 'n', 'no', '0'})
    image_count = int(image_mask.sum())

    return {
        'total_samples': len(df),
        'years': years,
        'main_cancer_types': main_cancers,
        'primary_studies': studies,
        'hospitals': hospitals,
        'ffpe_available_count': ffpe_count,
        't0_ffpe_available_count': t0_ffpe_count,
        't72_ffpe_available_count': t72_ffpe_count,
        'scored_samples_count': scored_count,
        'image_samples_count': image_count,
    }


def build_pre_reboot_indexes(df: pd.DataFrame) -> dict:
    """Build fast lookup indexes for pre-reboot bio-repository search."""
    cancer_idx = {}
    main_cancer_idx = {}
    study_idx = {}
    hospital_idx = {}
    year_idx = {}

    for idx_val, row in df.iterrows():
        c = str(row.get('cancer_type', '')).strip().lower()
        mc = str(row.get('main_cancer_type', '')).strip().lower()
        st = str(row.get('primary_study', '')).strip().lower()
        h = str(row.get('hospital', '')).strip().lower()
        y = str(row.get('year', '')).strip().lower()
        
        if c: cancer_idx.setdefault(c, set()).add(idx_val)
        if mc: main_cancer_idx.setdefault(mc, set()).add(idx_val)
        if st: study_idx.setdefault(st, set()).add(idx_val)
        if h: hospital_idx.setdefault(h, set()).add(idx_val)
        if y: year_idx.setdefault(y, set()).add(idx_val)

    return {
        'cancer': cancer_idx,
        'main_cancer': main_cancer_idx,
        'study': study_idx,
        'hospital': hospital_idx,
        'year': year_idx,
        'all_indices': set(df.index),
    }


def build_overlay() -> pd.DataFrame:
    """Load overlay table strictly from PostgreSQL database."""
    try:
        engine = get_db_engine()
        df = pd.read_sql_query(text('SELECT * FROM "overlay"'), engine)
        if not df.empty and 'Sample_ID' in df.columns:
            print(f"  Successfully loaded {len(df)} overlay rows from Database.")
            df = clean_df(df)
            if 'Drug' in df.columns:
                df['Drug'] = df['Drug'].apply(clean_drug_value)
            return df
    except Exception as e:
        print(f"  [Overlay Loader Error] Failed loading overlay from Database: {e}")
    return pd.DataFrame(columns=['Sample_ID', 'Arm_Code', 'Drug'])


def load_assay_dfs(assay_paths: dict = None) -> dict:
    """Load all assay tables strictly from PostgreSQL database."""
    dfs = {}
    try:
        engine = get_db_engine()
        insp = inspect(engine)
        all_tables = set(insp.get_table_names())
        try:
            all_tables.update(insp.get_table_names(schema='public'))
        except Exception:
            pass

        def _get_assay_name(tbl_str: str) -> str:
            tbl_clean = tbl_str.lower().strip()
            if tbl_clean in KNOWN_ASSAYS:
                return KNOWN_ASSAYS[tbl_clean]
            for k, v in KNOWN_ASSAYS.items():
                if k.replace('assay_', '') in tbl_clean:
                    return v
            return tbl_str.replace('assay_', '').replace('_', ' ').title()

        for table in all_tables:
            if table.startswith('assay_'):
                name = _get_assay_name(table)
                try:
                    df = pd.read_sql_query(text(f'SELECT * FROM "{table}"'), engine)
                    if not df.empty:
                        dfs[name] = clean_df(df)
                        print(f"  Successfully loaded {len(df)} rows for {name} from Database.")
                except Exception as err:
                    print(f"  [Assay Loader Error] Failed querying {table}: {err}")

        for tbl, name in KNOWN_ASSAYS.items():
            if name not in dfs:
                try:
                    df = pd.read_sql_query(text(f'SELECT * FROM "{tbl}"'), engine)
                    if not df.empty:
                        dfs[name] = clean_df(df)
                        print(f"  Successfully loaded {len(df)} rows for {name} from Database.")
                except Exception:
                    pass

    except Exception as e:
        print(f"  [Assay Loader Error] Database connection failed: {e}")

    return dfs


def build_assay_presence_map(assay_dfs: dict) -> dict:
    presence = {}
    for name, df in assay_dfs.items():
        sid_col = find_col(df, SID_ALIASES)
        if not sid_col:
            continue
        for sid in df[sid_col].str.strip().unique():
            if sid:
                presence.setdefault(sid, [])
                if name not in presence[sid]:
                    presence[sid].append(name)
    return presence


def compute_stats(meta: pd.DataFrame, overlay: pd.DataFrame, assay_dfs: dict, is_scoped: bool = False) -> dict:
    drugs     = overlay['Drug'].replace('', pd.NA).dropna() if not overlay.empty and 'Drug' in overlay.columns else pd.Series(dtype=object)
    study_col = 'Study' if 'Study' in meta.columns else ('RegisterType' if 'RegisterType' in meta.columns else None)
    indications = (meta['CancerType'].replace('', pd.NA).dropna().value_counts().to_dict()
                   if 'CancerType' in meta.columns else {})
    study_list = (sorted(meta[study_col].replace('', pd.NA).dropna().unique().tolist())
                  if study_col else [])
    scoped_sids = set(meta['Sample_ID'].astype(str).str.strip().dropna()) if (is_scoped and not meta.empty and 'Sample_ID' in meta.columns) else None
    a_samples = {}
    for name, df in assay_dfs.items():
        sid_col = find_col(df, SID_ALIASES)
        if sid_col and sid_col in df.columns:
            sids_series = df[sid_col].astype(str).str.strip().replace('', pd.NA).dropna()
            if scoped_sids is not None:
                a_samples[name] = int(sids_series[sids_series.isin(scoped_sids)].nunique())
            else:
                a_samples[name] = int(sids_series.nunique())
        else:
            a_samples[name] = 0

    total_samples = int(meta['Sample_ID'].nunique()) if not meta.empty and 'Sample_ID' in meta.columns else 0

    # Qualification Breakdown
    qual_col = next((c for c in ['FinalQualification', 'Final Qualification', 'Final_Qualification'] if c in meta.columns), None)
    if qual_col and not meta.empty:
        is_qual_mask = meta[qual_col].apply(is_sample_qualified)
        qualified_samples = int(meta[is_qual_mask]['Sample_ID'].nunique())
    else:
        is_qual_mask = pd.Series(True, index=meta.index) if not meta.empty else pd.Series(dtype=bool)
        qualified_samples = total_samples

    disqualified_samples = max(0, total_samples - qualified_samples)

    # R&D vs BioPharma stats
    rd_mask = meta[study_col].astype(str).str.strip().str.lower().isin(['r&d', 'internal r&d']) if study_col and not meta.empty else pd.Series(False, index=meta.index)
    bio_mask = meta[study_col].astype(str).str.strip().str.lower().isin(['biopharma', 'bio pharma']) if study_col and not meta.empty else pd.Series(False, index=meta.index)

    internal_rd_total = int(meta[rd_mask]['Sample_ID'].nunique()) if not meta.empty else 0
    internal_rd_qualified = int(meta[rd_mask & is_qual_mask]['Sample_ID'].nunique()) if not meta.empty and qual_col else 0

    biopharma_total = int(meta[bio_mask]['Sample_ID'].nunique()) if not meta.empty else 0
    biopharma_qualified = int(meta[bio_mask & is_qual_mask]['Sample_ID'].nunique()) if not meta.empty and qual_col else 0

    year_list = (sorted([str(y).strip() for y in meta['Year'].replace('', pd.NA).dropna().unique() if str(y).strip()], reverse=True)
                 if 'Year' in meta.columns else [])
    years_dict = (meta['Year'].replace('', pd.NA).dropna().value_counts().to_dict()
                  if 'Year' in meta.columns else {})

    return {
        'samples':                total_samples,
        'qualified_samples':      qualified_samples,
        'disqualified_samples':   disqualified_samples,
        'internal_rd_total':      internal_rd_total,
        'internal_rd_qualified':  internal_rd_qualified,
        'biopharma_total':        biopharma_total,
        'biopharma_qualified':    biopharma_qualified,
        'drugs':                  int(drugs.nunique()) if not drugs.empty else 0,
        'assay_samples':          a_samples,
        'studies':                int(meta[study_col].nunique()) if study_col and not meta.empty else 0,
        'indications':            indications,
        'top_drugs':              drugs.value_counts().head(20).index.tolist() if not drugs.empty else [],
        'study_list':             study_list,
        'year_list':              year_list,
        'years':                  years_dict,
    }


def build_indexes(meta: pd.DataFrame, overlay: pd.DataFrame) -> dict:
    """Pre-build {value: set(sample_ids)} for fast multi-select search."""
    drug_index    = {}
    arm_index     = {}
    cancer_index  = {}
    study_index   = {}
    site_index    = {}
    project_index = {}
    year_index    = {}

    for _, row in overlay.iterrows():
        d = row['Drug'].strip()
        a = row['Arm_Code'].strip().upper()
        s = row['Sample_ID']
        if d:
            drug_index.setdefault(d.lower(), set()).add(s)
        if a:
            arm_index.setdefault(a.lower(), set()).add(s)

    for col, idx in [('CancerType', cancer_index), ('Study', study_index),
                     ('TumorSite', site_index),    ('Project_ID', project_index),
                     ('Year', year_index)]:
        if col not in meta.columns:
            continue
        for _, row in meta.iterrows():
            v = row[col].strip()
            s = row['Sample_ID']
            if v:
                idx.setdefault(v.lower(), set()).add(s)

    all_sids = set(meta['Sample_ID'].unique()) if not meta.empty and 'Sample_ID' in meta.columns else set()
    qual_col = next((c for c in ['FinalQualification', 'Final Qualification', 'Final_Qualification'] if c in meta.columns), None)
    if qual_col and not meta.empty:
        qual_mask = meta[qual_col].apply(is_sample_qualified)
        qualified_sids = set(meta[qual_mask]['Sample_ID'].unique())
    else:
        qualified_sids = all_sids.copy()

    return {
        'drug':           drug_index,
        'arm':            arm_index,
        'cancer':         cancer_index,
        'study':          study_index,
        'site':           site_index,
        'project':        project_index,
        'year':           year_index,
        'all_sids':       all_sids,
        'qualified_sids': qualified_sids,
    }
