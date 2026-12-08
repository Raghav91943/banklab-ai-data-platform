"""Read-only Stage 2 v0.3.5 reconciliation of existing Gold IRIs vs FIBO-first review.

The review is deliberately NOT a migration: no DB queries/writes or ontology imports.
Do not use this source to approve mappings or materialise RDF ABox data.
"""
import csv
from pathlib import Path
from .redesign_iri import load_definitions, ROOT

CROSSWALK = ROOT / "reference" / "stage2_v0_3_5_compatibility_crosswalk.csv"
EXPECTED = {
    "UNCHANGED": 10,
    "RECLASSIFY_TECHNICAL_METADATA_ONLY": 3,
    "FIBO_PROPOSAL_REQUIRES_RESOURCE_RESOLUTION": 5,
    "ALTERNATIVE_LOCAL_IRI_NOT_MIGRATED": 4,
}


def load_reconciliation(path=CROSSWALK, definitions=None):
    """Return the reviewed 22 rows only if they agree with original stable YAML.

    Fails closed on missing, duplicate, altered or newly invented Gold mappings.
    Any new Gold headers still need explicit review through the existing catalogue.
    """
    defs = load_definitions() if definitions is None else definitions
    with Path(path).open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 22 or len(defs["field_terms"]) != 22:
        raise ValueError("Expected exactly 22 explicitly reviewed Gold fields")
    seen = set()
    counts = dict.fromkeys(EXPECTED, 0)
    for r in rows:
        key = r["Gold dataset"] + "." + r["Gold column"]
        if key in seen or key not in defs["field_terms"]:
            raise ValueError("Duplicate or unknown Gold field: " + key)
        seen.add(key)
        if r["v0.3.4 stable local IRI"] != defs["field_terms"][key]["iri"]:
            raise ValueError("Attempt to replace stable local IRI: " + key)
        if r["v0.3.4 state"] != "DRAFT (preserved)" or r["Approved for graph assertion?"] != "NO":
            raise ValueError("Unexpected approval or graph assertion: " + key)
        if r["Change assessment"] not in counts:
            raise ValueError("Unknown review classification: " + key)
        counts[r["Change assessment"]] += 1
        if r["v3.1 proposed kind"] == "CLASS":
            raise ValueError("A FIBO class must not be used as a field predicate: " + key)
    if set(defs["field_terms"]) != seen or counts != EXPECTED:
        raise ValueError("Incomplete or inconsistent Stage 2 review crosswalk")
    return rows


def reconciliation_summary(rows=None):
    rows = load_reconciliation() if rows is None else rows
    return {
        "reviewed_gold_fields": len(rows),
        "retained_local_field_iris": len(rows),
        "unchanged": sum(r["Change assessment"] == "UNCHANGED" for r in rows),
        "proposed_fibo_targets_not_migrated": sum(r["Change assessment"] == "FIBO_PROPOSAL_REQUIRES_RESOURCE_RESOLUTION" for r in rows),
        "proposed_local_renames_not_migrated": sum(r["Change assessment"] == "ALTERNATIVE_LOCAL_IRI_NOT_MIGRATED" for r in rows),
        "technical_metadata_only_reclassification": sum(r["Change assessment"] == "RECLASSIFY_TECHNICAL_METADATA_ONLY" for r in rows),
        "runtime_catalogue_ids_verified": False,
        "approved": False,
        "fluree_loaded": False,
    }


if __name__ == "__main__":
    import json
    print(json.dumps(reconciliation_summary(), indent=2))
