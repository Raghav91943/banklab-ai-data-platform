from dataclasses import dataclass
from pathlib import Path
import os
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
# Existing BankLab files are usually one directory above this addon.
for candidate in (ROOT / '.env', ROOT.parent / '.env'):
    if candidate.exists():
        load_dotenv(candidate, override=False)

@dataclass(frozen=True)
class Settings:
    pg_dsn: str = os.getenv('BANKLAB_PG_DSN', os.getenv('DATABASE_URL', ''))
    fluree_base: str = os.getenv('BANKLAB_FLUREE_BASE', 'http://localhost:8090')
    fluree_ledger: str = os.getenv('BANKLAB_FLUREE_LEDGER', 'bank/cib')
    fluree_api: str = os.getenv('BANKLAB_FLUREE_API', 'legacy')
    fluree_max_triples: int = int(os.getenv('BANKLAB_FLUREE_MAX_TRIPLES', '3000'))
    fluree_token: str = os.getenv('BANKLAB_FLUREE_TOKEN', '')
    gemini_key: str = os.getenv('GEMINI_API_KEY', os.getenv('GOOGLE_API_KEY', ''))
    gemini_model: str = os.getenv('BANKLAB_GEMINI_MODEL', 'gemini-3.8-flash')
    source_dir: Path = Path(os.getenv('BANKLAB_SOURCE_DIR', str(ROOT.parent))).expanduser()

settings = Settings()
