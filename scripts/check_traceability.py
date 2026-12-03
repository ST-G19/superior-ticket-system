"""Validate requirement/test references; optionally regenerate the readable matrix."""
import ast
import json
import re
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
PATTERN=r'\b(?:FR-[CMS]-\d{3}|BR-\d{3}|DR-\d{3}|RR-\d{2}[a-c])\b'

def validate():
    expected=set(re.findall(PATTERN,(ROOT/'SRS.md').read_text()))
    matrix=json.loads((ROOT/'docs/traceability.json').read_text())
    assert set(matrix)==expected, f'Missing: {expected-set(matrix)}; unknown: {set(matrix)-expected}'
    assert len(expected)==96
    for requirement,references in matrix.items():
        assert references, f'{requirement} has no tests'
        for reference in references:
            path,name=reference.split('::')
            tree=ast.parse((ROOT/path).read_text())
            assert any(isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name==name and name.startswith('test_') for node in ast.walk(tree)),f'Missing test {reference}'
    return matrix

def document(matrix):
    lines=['# Requirement traceability','','All 63 retained requirement IDs and 33 refined rules map to executable tests under SRS v1.1. Role and ownership contracts follow the approved organizer self-service change; the original v1.0 SRS is archived. A mapping records test intent; passing results are recorded separately in `TDD.md`. The full specification remains a Review Draft.','','| SRS ID | Acceptance / regression tests |','|---|---|']
    for requirement,references in sorted(matrix.items()):
        links=['['+ref+'](../'+ref.split('::')[0]+')' for ref in references]
        lines.append('| '+requirement+' | '+'; '.join(links)+' |')
    (ROOT/'docs/TRACEABILITY.md').write_text('\n'.join(lines)+'\n')

if __name__=='__main__':
    matrix=validate()
    if '--write' in sys.argv: document(matrix)
    print(f'{len(matrix)} SRS IDs mapped; all referenced test functions exist.')
