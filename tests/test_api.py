"""Test the API over real local HTTP, and the commands that share its service.

Every value in these tests is made up. No row comes from the supplied dataset.
"""

import http.client
import json
import socket
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from sources import write_cohort, write_people

from medsurance.api.app import create_app
from medsurance.cli import main
from medsurance.ingestion.staging import ingest

FILTERS = (
    "--diagnosis 44054006 --medication metformin --minimum-age 18 "
    "--lab-code 4548-4 --lab-operator gt --lab-value 5.7 --lab-unit % "
    "--lab-timing after_first_medication"
)
PRESET = "/api/v1/cohorts/presets/metformin-hba1c"
QUERY = "/api/v1/cohorts/query"
OFFICIAL = (
    '{"diagnosis_code": "44054006", "medication": "metformin",'
    ' "minimum_age_at_first_medication": 18,'
    ' "lab": {"code": "4548-4", "operator": "gt", "value": 5.7, "unit": "%"},'
    ' "lab_timing": "after_first_medication"}'
)
MARKER = "Zz9Marker"


def dataset(workspace: Path, quality: str) -> dict[str, str]:
    """Return the part of an answer that describes the published dataset."""
    text = (workspace / "active.json").read_text(encoding="utf-8")
    snapshot_id = json.loads(text)["snapshot_id"]
    return {"snapshot_id": snapshot_id, "data_quality": quality}


def released(workspace: Path, count: int, quality: str = "REVIEW_REQUIRED") -> Any:  # noqa: ANN401
    """Return the whole answer for a count that can be shown."""
    answer = {"status": "released", "count": count, **dataset(workspace, quality)}
    return 200, answer


def hidden(workspace: Path, quality: str = "REVIEW_REQUIRED") -> Any:  # noqa: ANN401
    """Return the whole answer for a hidden count."""
    reason = "minimum_cohort_size"
    answer = {"status": "suppressed", "count": None, "reason": reason}
    return 200, answer | dataset(workspace, quality)


@contextmanager
def running_api(workspace: Path) -> Iterator[int]:
    """Serve one workspace on a free local port."""
    listener = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(create_app(workspace), log_config=None))
    thread = threading.Thread(target=server.run, args=([listener],))
    thread.start()
    while not server.started:
        time.sleep(0.01)
    try:
        yield listener.getsockname()[1]
    finally:
        server.should_exit = True
        thread.join()


def call(
    port: int,
    path: str,
    body: str | bytes | Iterator[bytes] | None = None,
    **headers: str,
) -> tuple[int, Any]:
    """Send one request. Return the status and the JSON answer, or the plain text."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    method = "GET" if body is None else "POST"
    if body is not None:
        headers = {"Content-Type": "application/json", **headers}
    connection.request(method, path, body, headers)
    response = connection.getresponse()
    text = response.read().decode()
    connection.close()
    if response.headers["Content-Type"] == "application/json":
        return response.status, json.loads(text)
    return response.status, text


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Publish 12 patients who match the official question, and some who do not.

    Each other group breaks one rule. Without that rule the count is 13, 14, 15 or 16.
    One rejected HbA1c record flags the dataset.
    """
    groups: list[tuple[int, dict[str, list[dict[str, str]]]]] = [
        (11, {}),
        (1, {"observations": [{}, {"UNITS": "mmol/mol"}]}),
        (1, {"conditions": [{"CODE": "73211009"}]}),
        (2, {"patients": [{"BIRTHDATE": "2000-05-01"}]}),  # Metformin at 9.
        (3, {"observations": [{"DATE": "2009-01-01"}]}),  # Before metformin.
        (4, {"observations": [{"VALUE": "5.5"}]}),
    ]
    cases = [case for size, case in groups for _ in range(size)]
    people = {f"p{number}": case for number, case in enumerate(cases)}
    folder = tmp_path_factory.mktemp("api")
    ingest(write_people(folder / "source", people), folder / "work")
    return folder / "work"


@pytest.fixture(scope="module")
def port(workspace: Path) -> Iterator[int]:
    """Serve that dataset."""
    with running_api(workspace) as port:
        yield port


def test_official_question_is_the_same_everywhere(
    port: int, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The preset, the general query and the command give one answer."""
    assert call(port, PRESET) == released(workspace, 12)
    assert call(port, QUERY, OFFICIAL) == released(workspace, 12)
    command = ["query", "--workspace", str(workspace)]
    assert main([*command, "--preset", "metformin-hba1c"]) == 0
    preset = capsys.readouterr().out
    assert "type 2 diabetes" in preset
    assert "on a later day" in preset
    assert "Answer: 12 patients\n" in preset
    assert f"Dataset: {dataset(workspace, '')['snapshot_id']}\n" in preset
    assert "A rejected record could change this answer" in preset
    assert "Double-checked: Not by this command." in preset
    assert main([*command, *FILTERS.split()]) == 0
    assert capsys.readouterr().out == preset


@pytest.mark.parametrize(
    ("option", "changed", "expected"),
    [
        ("--diagnosis 44054006", "", 13),
        ("--diagnosis 44054006", "--diagnosis 73211009", None),
        ("--medication metformin", "--medication warfarin", None),
        ("--minimum-age 18", "", 14),
        ("--minimum-age 18", "--minimum-age 9", 14),
        ("--minimum-age 18", "--minimum-age 30", None),
        ("--lab-code 4548-4", "--lab-code 20570-8", None),
        ("--lab-operator gt", "--lab-operator lt", None),
        ("--lab-value 5.7", "--lab-value 5.4", 16),
        ("--lab-value 5.7", "--lab-value 6.1", None),
        ("--lab-value 5.7", "--lab-value 6.09999999999999999999", 12),
        ("--lab-value 5.7", "--lab-value 5.49999999999999999999", 16),
        ("--lab-value 5.7", "--lab-value 5.5", 12),
        ("--lab-timing after_first_medication", "", 15),
        ("--lab-timing after_first_medication", "--lab-timing any_date", 15),
    ],
)
def test_each_option_changes_the_count(
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    option: str,
    changed: str,
    expected: int | None,
) -> None:
    """Each option of the command reaches the query with its own value."""
    assert option in FILTERS
    options = FILTERS.replace(option, changed).split()
    assert main(["query", "--workspace", str(workspace), *options]) == 0
    output = capsys.readouterr().out
    if expected is None:
        assert "Answer: hidden, because fewer than 10 patients match.\n" in output
    else:
        assert f"Answer: {expected} patients\n" in output
    # Each case changes the official question, so its checks do not cover the answer.
    assert "type 2 diabetes" not in output
    assert "The check covers only the official question." in output


def test_small_count_is_the_same_everywhere(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No output shows a difference between nobody and nine patients."""
    ingest(write_cohort(tmp_path / "source", 9), tmp_path / "work")
    command = ["query", "--workspace", str(tmp_path / "work")]
    with running_api(tmp_path / "work") as port:
        nine = call(port, PRESET)
        nobody = call(port, QUERY, '{"diagnosis_code": "1"}')
    assert nine == nobody == hidden(tmp_path / "work", "NO_REVIEW_FLAGS")
    assert main([*command, "--preset", "metformin-hba1c"]) == 0
    official_text = capsys.readouterr().out
    assert "Answer: hidden, because fewer than 10 patients match.\n" in official_text
    assert (
        "No rejected record was found that could change this answer." in official_text
    )
    assert main([*command, "--diagnosis", "44054006"]) == 0
    nine_text = capsys.readouterr()
    assert main([*command, "--diagnosis", "1"]) == 0
    assert capsys.readouterr() == nine_text
    assert "Answer: hidden, because fewer than 10 patients match.\n" in nine_text.out
    # The dataset ID is random, so it can hold a 9 that says nothing about patients.
    snapshot_id = dataset(tmp_path / "work", "")["snapshot_id"]
    shown = official_text + nine_text.out + nine_text.err
    assert "9" not in shown.replace(snapshot_id, "")


@pytest.mark.parametrize("form", ["%s", '"%s"'], ids=["number", "string"])
def test_decimal_is_exact(port: int, workspace: Path, form: str) -> None:
    """No value is rounded between the request and the database.

    Of the 22 patients, 18 have the value 6.1 and 4 have the value 5.5.
    """
    body = '{"lab": {"code": "4548-4", "operator": "%s", "value": %s, "unit": "%%"}}'
    for operator, value, expected in (
        ("gt", "6.1", None),
        ("gt", "6.09999999999999999999", 18),
        ("gte", "6.1", 18),
        ("gte", "6.10000000000000000001", None),
        ("lt", "6.1", None),
        ("lt", "6.10000000000000000001", 22),
        ("eq", "6.10000000000000000000", 18),
        # Zeros at the end do not change a number. DuckDB rounds more than 38 digits.
        ("gt", "6.09999999999999999999" + "0" * 20, 18),
        ("gte", "6.10000000000000000001" + "0" * 20, None),
    ):
        answer = call(port, QUERY, body % (operator, form % value))
        assert answer == (
            hidden(workspace) if expected is None else released(workspace, expected)
        )
    too_long = body % ("gt", form % "6.099999999999999999999")
    status, error = call(port, QUERY, too_long)
    assert (status, error["error"]["code"]) == (422, "UNSUPPORTED_PRECISION")


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ("{}", 422, "NO_FILTER"),
        ("null", 422, "INVALID_QUERY"),
        ("", 422, "INVALID_QUERY"),
        ('{"diagnosis_code": ' + MARKER, 422, "INVALID_QUERY"),
        (b'{"diagnosis_code": "\xff"}', 400, "INVALID_REQUEST"),
        ('{"diagnosis_code": "\\ud800"}', 422, "INVALID_QUERY"),
        ('{"medication": "\\ud800"}', 422, "UNKNOWN_MEDICATION"),
        (f'{{"{MARKER}": 1}}', 422, "INVALID_QUERY"),
        (f'{{"diagnosis_code": "{MARKER}\' OR 1=1 --"}}', 422, "INVALID_QUERY"),
        (
            f'{{"medication": "{MARKER}\'); DROP TABLE patients; --"}}',
            422,
            "UNKNOWN_MEDICATION",
        ),
        ('{"sql": "SELECT * FROM patients"}', 422, "INVALID_QUERY"),
        (OFFICIAL.replace('"gt"', '"> 0 OR 1=1 --"'), 422, "INVALID_QUERY"),
        (OFFICIAL.replace("5.7", "NaN"), 422, "INVALID_NUMBER"),
        (OFFICIAL.replace("5.7", "1e999999999"), 422, "UNSUPPORTED_PRECISION"),
        (OFFICIAL.replace("5.7", '"0e999999999"'), 422, "INVALID_NUMBER"),
        (OFFICIAL.replace("5.7", "9" * 3500), 422, "UNSUPPORTED_PRECISION"),
        (OFFICIAL.replace("5.7", '"5.7 OR 1=1"'), 422, "INVALID_NUMBER"),
        ("[" * 4000, 400, "INVALID_REQUEST"),
        # A second value could replace the first one without a sign.
        ('{"diagnosis_code": "1", "diagnosis_code": "2"}', 422, "INVALID_QUERY"),
        ('{"diagnosis_code": "1", "diagnosis_code": "1"}', 422, "INVALID_QUERY"),
        ('{"diagnosis_code": "1", "diagnosis\\u005fcode": "2"}', 422, "INVALID_QUERY"),
        (OFFICIAL.replace("5.7", '5.7, "value": 1'), 422, "INVALID_QUERY"),
        (f'{{"{MARKER}": 1, "{MARKER}": 2}}', 422, "INVALID_QUERY"),
    ],
)
def test_bad_body_gets_a_safe_error(
    port: int, body: str | bytes, status: int, code: str
) -> None:
    """The error has a fixed text and never repeats what was sent."""
    answer = call(port, QUERY, body)
    assert (answer[0], answer[1]["error"]["code"]) == (status, code)
    assert set(answer[1]["error"]) == {"code", "message"}
    assert MARKER not in str(answer)


def test_body_must_be_json(port: int) -> None:
    """Another web page can send plain text without permission, so refuse it."""
    status, _ = call(port, QUERY, OFFICIAL, **{"Content-Type": "text/plain"})
    assert status == 422


def test_large_body_is_refused(port: int) -> None:
    """The limit of 4096 bytes keeps a request from filling the memory."""
    assert call(port, QUERY, OFFICIAL + " " * 5000) == (413, "Content Too Large")


def test_large_body_without_a_length_is_refused(port: int) -> None:
    """A body in parts does not say how large it is, so the parts are counted."""
    parts = iter([OFFICIAL.encode(), b" " * 5000])
    status, answer = call(port, QUERY, parts)
    assert (status, answer["error"]["code"]) == (413, "BODY_TOO_LARGE")


def test_other_host_name_is_refused(port: int) -> None:
    """A website cannot point its own name at this computer to read the answers."""
    status, answer = call(port, PRESET, Host="evil.example")
    assert status == 400
    assert "count" not in answer


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/patients",
        "/api/v1/sql",
        "/api/v1/datasets/status/..%2f..%2fsecrets/key.bin",
        "/snapshots",
        f"/{MARKER}",
        "/docs",
        "/redoc",
    ],
)
def test_there_is_no_way_to_records(port: int, path: str) -> None:
    """No path gives patients, files or free SQL."""
    status, answer = call(port, path)
    assert (status, answer["error"]["code"]) == (404, "NOT_FOUND")
    assert MARKER not in str(answer)


def test_routes_are_only_the_reviewed_ones(port: int) -> None:
    """A new endpoint needs a review, so this list must be changed by hand."""
    _, schema = call(port, "/openapi.json")
    assert {path: set(methods) for path, methods in schema["paths"].items()} == {
        "/health": {"get"},
        "/api/v1/catalog": {"get"},
        "/api/v1/datasets/status": {"get"},
        PRESET: {"get"},
        QUERY: {"post"},
    }
    status, answer = call(port, QUERY)
    assert (status, answer["error"]["code"]) == (405, "METHOD_NOT_ALLOWED")


def test_catalog_command_lists_each_allowed_term(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A person can find a medication or a lab code without the API or a dataset."""
    exit_code = main(["catalog"])

    output = capsys.readouterr().out
    lines = [" ".join(line.split()) for line in output.splitlines()]
    assert exit_code == 0
    assert "44054006 type 2 diabetes" in lines
    assert "metformin" in lines
    assert "4548-4 % Hemoglobin A1c/Hemoglobin.total in Blood" in lines
    assert "gt, gte, eq, lt, lte" in output


def test_catalog_and_status_show_no_counts(port: int, workspace: Path) -> None:
    """The catalog has only reviewed terms. The status has no row totals."""
    assert call(port, "/health") == (200, {"status": "ready"})
    status, catalog = call(port, "/api/v1/catalog")
    assert status == 200
    assert {"code": "4548-4", "unit": "%"} in catalog["labs"]
    assert "metformin" in catalog["medications"]
    assert catalog["operators"] == ["gt", "gte", "eq", "lt", "lte"]
    assert not any(isinstance(value, int) for value in catalog.values())

    status, description = call(port, "/api/v1/datasets/status")
    assert status == 200
    assert set(description) == {
        "snapshot_id",
        "rule_version",
        "dates_shifted",
        "created_at",
        "data_quality",
    }
    assert description.items() >= dataset(workspace, "REVIEW_REQUIRED").items()
    assert description["dates_shifted"] is False


def test_no_dataset(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Each data endpoint and the command say that there is no dataset."""
    with running_api(tmp_path) as port:
        for path in ("/health", "/api/v1/datasets/status", PRESET):
            status, answer = call(port, path)
            assert (status, answer["error"]["code"]) == (503, "NO_DATASET")
    command = ["query", "--preset", "metformin-hba1c", "--workspace", str(tmp_path)]
    assert main(command) == 1
    assert "Error NO_DATASET" in capsys.readouterr().err


@pytest.mark.parametrize("problem", ["missing-database", "unreadable-file"])
def test_failure_stays_private(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    """The original error can hold a path or a value, so nobody sees it.

    Pytest takes the log records away from the output, so the test reads both.
    """
    folder = tmp_path / MARKER
    (folder / "snapshots").mkdir(parents=True)
    active = folder / "active.json"
    active.write_text('{"snapshot_id": "run-00000000"}', encoding="utf-8")
    if problem == "unreadable-file":
        # Windows does this while another program holds the file.
        def refuse(path: Path) -> str:
            raise PermissionError(13, "Permission denied", str(path))

        monkeypatch.setattr("medsurance.storage.workspace.read_active", refuse)
    with running_api(folder) as port:
        status, answer = call(port, PRESET)
    assert (status, answer["error"]["code"]) == (500, "INTERNAL_ERROR")
    output = capfd.readouterr()
    assert "Failed: " in caplog.text
    assert MARKER not in f"{answer}{output.out}{output.err}{caplog.text}"


def test_queries_during_a_publication(tmp_path: Path) -> None:
    """Each answer fits its own question and the dataset that it names.

    Four clients ask at the same time, so their answers have no common order. One
    client waits for each answer, so it never sees the old dataset after the new one.
    """
    work = tmp_path / "work"
    ingest(write_cohort(tmp_path / "old", 10), work)
    old = dataset(work, "NO_REVIEW_FLAGS")
    people: dict[str, dict[str, list[dict[str, str]]]] = {
        **{f"p{number}": {} for number in range(11)},
        "flagged": {"observations": [{"UNITS": "mmol/mol"}]},
    }
    new_source = write_people(tmp_path / "new", people)
    # The questions have different answers: 10 and 10, then 11 and 12.
    diagnosis = '{"diagnosis_code": "44054006"}'
    questions = {"official": (PRESET, None), "diagnosis": (QUERY, diagnosis)}
    published = threading.Event()

    def ask(port: int) -> list[tuple[str, Any]]:
        answers = []
        last_round = False
        while not last_round:
            # The round after the publication must see the new dataset.
            last_round = published.is_set()
            for name, (path, body) in questions.items():
                answers.append((name, call(port, path, body)))
        return answers

    with running_api(work) as port, ThreadPoolExecutor() as pool:
        clients = [pool.submit(ask, port) for _ in range(4)]
        try:
            ingest(new_source, work)
        finally:
            published.set()
        results = [client.result() for client in clients]

    new = dataset(work, "REVIEW_REQUIRED")
    assert old["snapshot_id"] != new["snapshot_id"]
    counts = {
        old["snapshot_id"]: ({"official": 10, "diagnosis": 10}, old),
        new["snapshot_id"]: ({"official": 11, "diagnosis": 12}, new),
    }
    for answers in results:
        for name, (status, answer) in answers:
            count, description = counts[answer["snapshot_id"]]
            assert status == 200
            assert answer == {"status": "released", "count": count[name], **description}
        order = [answer["snapshot_id"] for _, (_, answer) in answers]
        changes = [now for before, now in pairwise(order) if before != now]
        assert order[-1] == new["snapshot_id"]
        assert changes in ([], [new["snapshot_id"]])


@pytest.mark.parametrize(
    ("arguments", "code", "exit_code"),
    [
        ([], "NO_FILTER", 1),
        (["--medication", MARKER], "UNKNOWN_MEDICATION", 1),
        (["--lab-code", "4548-4"], "INVALID_QUERY", 1),
        (["--preset", "metformin-hba1c", "--diagnosis", "1"], "PRESET_IS_FIXED", 1),
        (["--preset", MARKER], "INVALID_COMMAND", 2),
        (["--minimum-age", MARKER], "INVALID_COMMAND", 2),
        # Python reads each of these as 18.
        (["--minimum-age", "1_8"], "INVALID_COMMAND", 2),
        (["--minimum-age", "+18"], "INVALID_COMMAND", 2),
        (["--minimum-age", " 18"], "INVALID_COMMAND", 2),
        (["--minimum-age", "\u0661\u0668"], "INVALID_COMMAND", 2),
        (["--sql", MARKER], "INVALID_COMMAND", 2),
    ],
)
def test_bad_query_command(
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    code: str,
    exit_code: int,
) -> None:
    """A bad command stops with a safe message and no count."""
    command = ["query", "--workspace", str(workspace), *arguments]
    if exit_code == 2:
        with pytest.raises(SystemExit) as stopped:
            main(command)
        assert stopped.value.code == 2
    else:
        assert main(command) == exit_code
    output = capsys.readouterr()
    assert output.out == ""
    assert f"Error {code}" in output.err
    assert MARKER not in output.err


@pytest.mark.parametrize("port", ["0", "-1", "65536", MARKER])
def test_bad_port(capsys: pytest.CaptureFixture[str], port: str) -> None:
    """A port that cannot exist gives a safe message, not a trace with local paths."""
    with pytest.raises(SystemExit) as stopped:
        main(["serve", "--workspace", "w", "--port", port])
    assert stopped.value.code == 2
    assert "Error INVALID_COMMAND" in capsys.readouterr().err


def test_server_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real command listens on this computer only, with a limit and no log."""
    calls: list[tuple[Any, dict[str, Any]]] = []

    def record(app: object, **settings: object) -> None:
        calls.append((app, settings))

    monkeypatch.setattr(uvicorn, "run", record)
    assert main(["serve", "--workspace", "w", "--port", "8123"]) == 0
    [(app, settings)] = calls
    assert isinstance(app, FastAPI)
    assert settings == {
        "host": "127.0.0.1",
        "port": 8123,
        "access_log": False,
        "limit_concurrency": 16,
    }
