"""Static checks on run.ps1 and scripts/secrets.ps1 (INV-2, INV-3, INV-5)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUN = (ROOT / "run.ps1").read_text(encoding="utf-8")
SECRETS = (ROOT / "scripts" / "secrets.ps1").read_text(encoding="utf-8")
EGRESS_TEST = ROOT / "tests" / "security" / "test_egress.ps1"


def _function_body(text: str, name: str) -> str:
    start = text.index(f"function {name}")
    nxt = text.find("\nfunction ", start + 1)
    return text[start : nxt if nxt != -1 else len(text)]


def test_powershell_files_are_ascii_without_bom() -> None:
    paths = [ROOT / "run.ps1", ROOT / "scripts" / "secrets.ps1"]
    if EGRESS_TEST.exists():
        paths.append(EGRESS_TEST)
    for path in paths:
        raw = path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), path.name
        assert all(b < 128 for b in raw), path.name


def test_down_never_removes_volumes() -> None:
    assert not re.search(r"down['\"]?\s*,?\s*['\"]?(-v|--volumes)\b", RUN)
    block = RUN[RUN.index("'down' {") : RUN.index("'logs' {")]
    code = [ln for ln in block.splitlines() if not ln.strip().startswith("#")]
    assert not any("-v" in ln for ln in code)


def test_models_pull_always_disconnects_egress() -> None:
    body = _function_body(RUN, "Invoke-ModelsPull")
    assert "finally" in body
    finally_part = body[body.index("finally") :]
    assert "'network', 'disconnect'" in finally_part
    assert "'network', 'connect'" in body
    assert "inspect" in finally_part  # post-check that egress is gone


def test_up_disconnects_leftover_egress() -> None:
    assert "Disconnect-OllamaEgress" in _function_body(RUN, "Invoke-Up")


def test_env_file_is_never_read_in_full() -> None:
    for text in (RUN, SECRETS):
        for forbidden in ("Get-Content", "ReadAllText", "ReadAllLines", "Import-", "cat "):
            assert forbidden not in text, forbidden
    for match in re.finditer(r"Select-String[^\n]*", RUN + SECRETS):
        assert "-Pattern" in match.group(0)
        assert "^" in match.group(0)


def test_no_secret_variable_is_printed() -> None:
    for line in (RUN + SECRETS).splitlines():
        if "Write-Host" in line or "Write-Output" in line:
            assert not re.search(r"\$(v|value|k|m|b)\b", line), line
            assert "ANTHROPIC_API_KEY=" not in line


def test_pytest_never_gets_locals_flags() -> None:
    for line in RUN.splitlines():
        if "pytest" in line and not line.strip().startswith("#"):
            assert "--showlocals" not in line
            assert not re.search(r"\s-l(\s|$)", line)


def test_security_tests_have_runtime_branch_and_message() -> None:
    body = _function_body(RUN, "Invoke-SecurityTests")
    assert "LLW_RUNTIME_TESTS" in body
    assert "test_egress.ps1" in body
    assert "Stack non attivo" in body


@pytest.mark.parametrize("name", ["Sync-Secrets", "Get-EnvValue"])
def test_secret_functions_exist(name: str) -> None:
    assert f"function {name}" in SECRETS


def test_initialize_volumes_is_isolated_and_does_not_follow_symlinks() -> None:
    body = _function_body(RUN, "Initialize-Volumes")
    assert "'--network', 'none'" in body
    assert "'-R', '-h'" in body


def test_audit_export_never_prints_the_content() -> None:
    body = _function_body(RUN, "Invoke-AuditExport")
    assert "Write-Host" in body
    assert "WriteAllBytes" in body and "exports" in body
    for line in body.splitlines():
        if "Write-Host" in line:
            assert "$b64" not in line and "$file" in line or "$b64" not in line
    assert "Get-Content" not in body
    assert "audit-export" in RUN[RUN.index("switch ($Command)") :]
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "exports/" in gitignore


def test_eval_rag_is_implemented_and_never_exits_zero_without_measure() -> None:
    body = _function_body(RUN, "Invoke-EvalRag")
    assert "generate.py" in body and "eval/rag/tests" in body.replace("\\", "/")
    assert "run_eval.py" in body
    assert "Write-Host" not in body or "$report" not in body
    dispatch = RUN[RUN.index("switch ($Command)") :]
    assert "'eval-rag' { Invoke-EvalRag }" in dispatch
    stub = dispatch[dispatch.index("-in @(") : dispatch.index(")", dispatch.index("-in @("))]
    assert "eval-rag" not in stub


def test_models_pull_verifies_the_pinned_digest() -> None:
    body = _function_body(RUN, "Invoke-ModelsPull")
    assert "models.lock.json" in body
    assert "/api/tags" in body and "digest" in body
    assert "Il modello scaricato non corrisponde alla versione fissata" in body
    assert "exit 1" in body[body.index("non corrisponde") - 200 : body.index("non corrisponde") + 200]
    # only the model name and the outcome are printed, never the full digest
    for line in body.splitlines():
        if "Write-Host" in line:
            assert "$digest" not in line


def test_reindex_is_implemented_and_never_prints_paths() -> None:
    body = _function_body(RUN, "Invoke-Reindex")
    assert "/rag/reindex" in body and "/rag/status" in body
    assert "reindex-cli" in body and "admin" in body
    assert "docker" in body and "webui" in body
    assert "$Path" in body or "$SubPath" in body
    # only counts and worker state are printed: no list of documents, no relative paths
    assert "rel_path" not in body
    for line in body.splitlines():
        if "Write-Host" in line:
            assert "$b64" not in line and "rel_path" not in line
    dispatch = RUN[RUN.index("switch ($Command)") :]
    assert "'reindex' { Invoke-Reindex" in dispatch
    stub = dispatch[dispatch.index("-in @(") : dispatch.index(")", dispatch.index("-in @("))]
    assert "reindex" not in stub and "backup" in stub
    assert "non ancora implementato" not in RUN[RUN.index("function Show-Usage") :].split("reindex")[1][:80]
    RUN.encode("ascii")  # the file stays pure ASCII


def test_confirm_deletions_asks_to_type_the_count_and_never_prints_paths() -> None:
    body = _function_body(RUN, "Invoke-ConfirmDeletions").split("\nswitch ($Command)")[0]
    assert "/rag/status" in body and "/rag/confirm-deletions" in body
    assert "confirm-cli" in body and "admin" in body
    assert "docker" in body and "webui" in body
    # the operator must TYPE the number shown; there is no option to skip the question
    assert "Read-Host" in body and "pending_deletions" in body
    assert not re.search(r"-(Force|Yes|Confirm|Assume\w*)\b", body)
    assert "rel_path" not in body
    for line in body.splitlines():
        if "Write-Host" in line:
            assert "rel_path" not in line and "$b64" not in line
    # the polling loop has a time limit
    assert "Start-Sleep" in body and ("deadline" in body.lower() or "attempt" in body.lower())
    param_line = next(line for line in RUN.splitlines() if line.startswith("param("))
    assert "Force" not in param_line and "Yes" not in param_line
    dispatch = RUN[RUN.index("switch ($Command)") :]
    assert "'confirm-deletions' { Invoke-ConfirmDeletions" in dispatch
    assert "confirm-deletions" in RUN[RUN.index("function Show-Usage") : RUN.index("function Show-Usage") + 1500]
    RUN.encode("ascii")


# --- DEBT T-37 (plan 009, step 17) ------------------------------------------------------------

EGRESS = EGRESS_TEST.read_text(encoding="utf-8")


def test_egress_get_id_ignores_oneoff_containers_and_never_picks_at_random() -> None:
    body = _function_body(EGRESS, "Get-Id")
    assert "com.docker.compose.oneoff=False" in body
    assert "Select-Object -First 1" not in body  # no arbitrary pick among several containers
    assert "piu di un container" in body
    assert "$script:Errors.Add" in body
    # a stopped container of the service is still looked up (`-a`): it stays a violation
    assert "ps -a -q" in body


def test_rag_smokes_label_their_containers_and_clean_leftovers() -> None:
    compose = (ROOT / "tests" / "security" / "_compose.py").read_text(encoding="utf-8")
    assert 'SMOKE_LABEL = "llw.test=rag-smoke"' in compose
    assert "def remove_smoke_leftovers" in compose and "llw_rag-smoke-" in compose
    for name in ("test_rag_ingest.py", "test_rag_retrieval_smoke.py"):
        text = (ROOT / "tests" / "integration" / name).read_text(encoding="utf-8")
        assert "SMOKE_LABEL" in text and "remove_smoke_leftovers()" in text, name
        assert "com.docker.compose" not in text, name  # never the labels of the `core` service


# --- plan 010, step 12: private measurement commands (D14, D16, INV-7, INV-10) -----------------


def test_private_eval_commands_are_isolated_and_read_only() -> None:
    body = _function_body(RUN, "Invoke-EvalPrivate")
    folder = _function_body(RUN, "Resolve-PrivateFolder")
    dispatch = RUN[RUN.index("switch ($Command)") :]
    assert "'eval-private' {" in dispatch and "'eval-private-anon' {" in dispatch
    usage = RUN[RUN.index("function Show-Usage") : RUN.index("function Get-ComposeArgs")]
    assert "eval-private " in usage and "eval-private-anon" in usage
    # default folder, refusal inside the repository and inside the archive
    assert "llw-privato" in folder and "USERPROFILE" in folder
    assert "$Root" in folder and "ARCHIVE_PATH" in folder and "Test-InsideFolder" in folder
    # the folder and the index are read only; only `risultati` is writable
    assert "{0}:/private:ro" in body and "{0}_rag-index:/data/rag-index:ro" in body
    assert "{0}:/private/risultati'" in body
    assert "llw_core.rag.eval_cli" in body and "private-retrieval" in body
    assert body.count("-v',") == 4 and "{0}:/app/models.lock.json:ro" in body
    # throwaway container on the internal network only, no secret, labelled, hardened
    assert "'llw.test=private-eval'" in body or "llw.test=private-eval" in body
    assert "{0}_internal" in body and "'--read-only'" in body and "'--cap-drop', 'ALL'" in body
    assert "no-new-privileges" in body and "'--rm'" in body
    for forbidden in ("secrets", "env-file", "--env-file", "ANTHROPIC", "core_internal_key"):
        assert forbidden not in body, forbidden
    assert "'--network', 'host'" not in body and "'-p'" not in body
    # the stack must be active
    assert "Test-StackRunning" in body and "Stack non attivo" in body
    # only names of settings are forwarded; nothing is printed from the private data
    for line in body.splitlines():
        if "Write-Host" in line:
            assert "$private" not in line and "$results" not in line
    RUN.encode("ascii")


def test_private_eval_prints_and_logs_no_content() -> None:
    rag = ROOT / "services" / "core" / "llw_core" / "rag"
    module = (rag / "private_eval.py").read_text(encoding="utf-8")
    assert "logging" not in module and "print(" not in module
    cli = (rag / "eval_cli.py").read_text(encoding="utf-8")
    private = cli[cli.index("# --- private measurement") :]
    for line in private.splitlines():
        if line.strip().startswith("print("):
            assert "question" not in line and "row" not in line and "path" not in line, line
