"""Entry point for loading a pinned, audited FIBO subset into the existing bank/cib Fluree ledger."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ontology.fibo_bridge import main
if __name__=='__main__':main()
