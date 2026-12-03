"""DR-002: ERD and requirement evidence must match actual source artifacts."""
import re
from pathlib import Path
from tickets import models
from scripts.check_traceability import validate
ROOT=Path(__file__).resolve().parent.parent

def test_erd_matches_all_model_fields():
    erd=(ROOT/'docs/ERD.md').read_text()
    for name in ['Account','Organizer','Concert','Show','Zone','Seat','Promo','Order','Ticket','Claim']:
        body=re.search(r'\b'+name+r' \{(.*?)\}',erd,re.S).group(1)
        actual={line.strip().split()[1] for line in body.strip().splitlines()}
        expected={f.column for f in getattr(models,name)._meta.fields}
        assert actual==expected,name

def test_all_srs_ids_have_existing_executable_tests():
    assert len(validate())==96
