from __future__ import annotations

import builtins
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from holy_sheet import from_csv


@pytest.mark.parametrize('kind', ['absolute', 'relative', 'parent relative'])
def test_csv_contents_never_select_a_local_file(tmp_path, monkeypatch, kind):
    nested = tmp_path / 'nested'
    nested.mkdir()
    text = 'Name,Value\nSynthetic,17\n'
    (tmp_path / 'owned.csv').write_text(text, encoding='utf-8')
    (nested / 'owned.csv').write_text(text, encoding='utf-8')
    monkeypatch.chdir(nested)
    name = {'absolute': str(tmp_path / 'owned.csv'), 'relative': 'owned.csv', 'parent relative': '../owned.csv'}[kind]
    with patch('os.path.isfile', wraps=os.path.isfile) as stat, patch('os.access', wraps=os.access) as access, patch('builtins.open', wraps=builtins.open) as opened:
        result = from_csv(name, {'source': 'bytes'})
        assert not stat.called
        assert not access.called
        assert not opened.called
    assert result['sheets'][0]['columns'][0]['header'] == name
    assert result['sheets'][0]['rows'] == []
    actual = from_csv(name, {'source': 'path'})
    assert actual['sheets'][0]['rows'][0] == ['Synthetic', 17]
    assert from_csv(name) == actual
    assert from_csv(text, {'source': 'bytes'}) == actual


def test_missing_explicit_path_is_an_error(tmp_path):
    with pytest.raises(RuntimeError):
        from_csv(str(tmp_path / 'absent.csv'), {'source': 'path'})
    with pytest.raises(RuntimeError):
        from_csv('Name,Value\nSynthetic,17\n', {'source': 'path'})


@pytest.mark.parametrize('options', [{}, {'source': 'bytes'}, {'source': 'path'}])
def test_scheme_addresses_are_not_probed(options):
    address = 'ftp://example.com/owned.csv'
    with patch('os.path.isfile', wraps=os.path.isfile) as stat, patch('os.access', wraps=os.access) as access, patch('builtins.open', wraps=builtins.open) as opened:
        if options.get('source') == 'path':
            with pytest.raises(RuntimeError):
                from_csv(address, options)
        else:
            assert from_csv(address, options)['sheets'][0]['columns'][0]['header'] == address
        assert not stat.called
        assert not access.called
        assert not opened.called


@pytest.mark.parametrize('mode', [None, 'auto', False, 7])
def test_invalid_source_is_refused(mode):
    with pytest.raises(ValueError):
        from_csv('Name\nSynthetic', {'source': mode})
