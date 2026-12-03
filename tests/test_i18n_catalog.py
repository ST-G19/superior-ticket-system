"""The shipped compiled catalog must match every source translation."""
import ast
import gettext
import re
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent


def test_traditional_chinese_catalog_is_complete_and_compiled():
    directory=ROOT/'locale/zh_Hant/LC_MESSAGES'
    source=(directory/'django.po').read_text()
    assert '#, fuzzy' not in source
    entries=re.findall(r'^msgid (".+")\nmsgstr (".*")$',source,re.M)
    assert len(entries)>300
    with (directory/'django.mo').open('rb') as stream: compiled=gettext.GNUTranslations(stream)
    for original,translated in entries:
        original,translated=ast.literal_eval(original),ast.literal_eval(translated)
        assert translated, original
        assert compiled.gettext(original)==translated, original
        assert sorted(re.findall(r'%\((\w+)\)s',original))==sorted(re.findall(r'%\((\w+)\)s',translated)),original
