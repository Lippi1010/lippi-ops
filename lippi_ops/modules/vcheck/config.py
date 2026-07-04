import os
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[3]
DEFAULT_DATA_DIR = ROOT_DIR / "data" / "vcheck"


class Settings:
    raw_db_url = os.getenv(
        "LIPPI_OPS_VCHECK_DB",
        os.getenv("LIPPI_VCHECK_DB", f"sqlite:///{(DEFAULT_DATA_DIR / 'lippi-vcheck.db').as_posix()}"),
    )
    if raw_db_url.startswith("postgres://"):
        db_url = "postgresql+psycopg2://" + raw_db_url[len("postgres://") :]
    elif raw_db_url.startswith("postgresql://"):
        db_url = "postgresql+psycopg2://" + raw_db_url[len("postgresql://") :]
    else:
        db_url = raw_db_url
    secret_key = os.getenv("LIPPI_OPS_MODULE_SECRET_KEY", os.getenv("LIPPI_VCHECK_SECRET_KEY", ""))
    report_dir = Path(
        os.getenv("LIPPI_OPS_VCHECK_REPORT_DIR", os.getenv("LIPPI_VCHECK_REPORT_DIR", str(DEFAULT_DATA_DIR / "reports")))
    )
    default_cron = os.getenv("LIPPI_OPS_VCHECK_CRON", os.getenv("LIPPI_VCHECK_CRON", "0 2 * * *"))


settings = Settings()
