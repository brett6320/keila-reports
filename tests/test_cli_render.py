import os
import re
import stat
from pathlib import Path

import pytest

from keila_reports.cli import build_parser, main, run
from keila_reports.config import ConfigError, load_config
from keila_reports.keila_client import KeilaClient
from keila_reports.mailgun_client import MailgunClient

ENV = {"KEILA_BASE_URL": "https://keila.example.org", "KEILA_API_TOKEN": "SECRET-TOKEN",
       "MAILGUN_API_KEY": "SECRET-KEY", "MAILGUN_DOMAIN": "example.org"}


def _run(tmp_path, argv, keila_session, mailgun_session):
    args = build_parser().parse_args(argv + ["--out", str(tmp_path), "--from", "2026-12-01", "--to", "2026-12-10"])
    cfg = load_config(ENV)
    return run(args, cfg, KeilaClient(cfg.keila_base_url, cfg.keila_token, keila_session),
               MailgunClient(cfg.mailgun_api_key, cfg.mailgun_domain, cfg.mailgun_base_url, mailgun_session), log=lambda *_: None)


def test_all_html_requirements(tmp_path, keila_session, mailgun_session):
    (path,) = _run(tmp_path, ["--all", "--format", "html"], keila_session, mailgun_session)
    html = path.read_text()
    assert '<html lang="en" data-theme="dark">' in html
    assert 'id="theme"' in html and "localStorage" in html
    assert html.count('type="search"') == 3 and html.count("th class=\"sortable") > 20
    assert not re.search(r'(src|href)="https?://', html) and "<link" not in html  # self-contained, no CDN
    assert "&lt;b&gt;your&lt;/b&gt;" in html and "<b>your</b>" not in html  # PII/HTML escaped
    assert "SECRET" not in html
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_single_user_scope(tmp_path, keila_session, mailgun_session):
    (path,) = _run(tmp_path, ["--user", "alice@example.com", "--format", "html"], keila_session, mailgun_session)
    html = path.read_text()
    assert "bob@example.com" not in html and "Keila contact status: active" in html
    assert "Recipients (" not in html  # per-recipient rollup is all-mode only


def test_user_by_keila_id_resolves_email(tmp_path, keila_session, mailgun_session):
    (path,) = _run(tmp_path, ["--user", "c_3", "--format", "html"], keila_session, mailgun_session)
    assert "carol@example.com" in path.read_text() and "alice@example.com" not in path.read_text()
    assert "carol@example.com" in path.name


def test_pdf_generated(tmp_path, keila_session, mailgun_session):
    pytest.importorskip("weasyprint")
    (path,) = _run(tmp_path, ["--all", "--format", "pdf"], keila_session, mailgun_session)
    assert path.read_bytes().startswith(b"%PDF")


def test_config_errors_name_variables_not_values():
    with pytest.raises(ConfigError, match="KEILA_API_TOKEN") as e:
        load_config({"KEILA_BASE_URL": "https://k.example.org", "MAILGUN_API_KEY": "SECRET-KEY", "MAILGUN_DOMAIN": "d"})
    assert "SECRET" not in str(e.value)
    with pytest.raises(ConfigError, match="https"):
        load_config({**ENV, "KEILA_BASE_URL": "http://keila.example.org"})
    assert "SECRET" not in repr(load_config(ENV))
    assert load_config({**ENV, "MAILGUN_REGION": "eu"}).mailgun_base_url == "https://api.eu.mailgun.net"


def test_dry_run_makes_no_calls_and_leaks_nothing(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("KEILA_API_TOKEN", "SECRET-TOKEN")
    assert main(["--all", "--dry-run", "--out", str(tmp_path / "x")]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "SECRET" not in out and not (tmp_path / "x").exists()


def test_cli_validation(capsys):
    with pytest.raises(SystemExit):
        main([])  # one of --user/--all required
    with pytest.raises(SystemExit):
        main(["--all", "--from", "2026-12-10", "--to", "2026-12-01"])
    for k in ENV:
        os.environ.pop(k, None)
    assert main(["--all"]) == 2
    assert "missing required environment variable" in capsys.readouterr().err
