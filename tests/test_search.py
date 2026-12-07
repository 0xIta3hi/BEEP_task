import json
import threading
import urllib.error
import urllib.request

from jobfeed.feed import search
from jobfeed.server import create_server, handle_request


SAMPLE_JOBS = [
    {
        "id": "1",
        "title": "Data Analyst",
        "company": "Acme Labs",
        "city": "bangalore",
        "experience": "0-2 yrs",
        "posted_on": "2026-11-10",
        "url": "https://x/1",
    },
    {
        "id": "2",
        "title": "Senior Data Analyst (C++)",
        "company": "Acme Labs",
        "city": "Pune",
        "experience": "3-5 years",
        "posted_on": "2026-11-25",
        "url": "https://x/2",
    },
    {
        "id": "3",
        "title": "Junior Analyst [2026]",
        "company": "Beta Corp",
        "city": "PUNE",
        "experience": "Fresher",
        "posted_on": "2026-11-20",
        "url": "https://x/3",
    },
    {
        "id": "4",
        "title": "Backend Intern",
        "company": "Gamma Inc",
        "city": "Gurgaon",
        "experience": "Internship",
        "posted_on": "2026-11-22",
        "url": "https://x/4",
    },
    {
        "id": "5",
        "title": "Support Associate",
        "company": "Delta Ltd",
        "city": "Delhi",
        "experience": "1-2 years",
        "posted_on": "2026-11-28",
        "url": "https://x/5",
    },
]


def test_search_city_aliases_and_whitespace():
    results = search(SAMPLE_JOBS, city="  Bangalore\x00 ")
    assert [j["id"] for j in results] == ["1"]

    results = search(SAMPLE_JOBS, city="  pune ")
    assert [j["id"] for j in results] == ["3"]


def test_search_role_contains_literal_and_case_insensitive():
    results = search(SAMPLE_JOBS, role_contains="C++", fresher_only=False)
    assert [j["id"] for j in results] == ["2"]

    results = search(SAMPLE_JOBS, role_contains="[2026]", fresher_only=True)
    assert [j["id"] for j in results] == ["3"]

    # Regex metacharacters must be treated literally, not as regex
    assert search(SAMPLE_JOBS, role_contains=".*", fresher_only=False) == []


def test_search_fresher_only_checks_min_years_equals_zero():
    # id=5 has min_years=1, so excluded when fresher_only=True
    fresher_ids = [j["id"] for j in search(SAMPLE_JOBS, fresher_only=True)]
    assert fresher_ids == ["4", "3", "1"]

    all_ids = [j["id"] for j in search(SAMPLE_JOBS, fresher_only=False)]
    assert all_ids == ["5", "2", "4", "3", "1"]


def test_search_whitespace_only_filters_treated_as_none():
    assert search(SAMPLE_JOBS, city="   \t\n ", role_contains=" \x00 ") == search(SAMPLE_JOBS)


def test_search_pure_and_defensive_on_bad_records():
    original = [
        {"id": "ok", "title": "Analyst", "city": "Pune", "experience": "0 years", "posted_on": "2026-11-01"},
        {"id": "missing_fields", "title": None, "city": None, "experience": None},
        {"id": "empty_exp", "title": "Analyst", "city": "Pune", "experience": ""},
        "not-a-dict",
        None,
    ]
    snapshot = [dict(x) if isinstance(x, dict) else x for x in original]

    res = search(original, city="Pune", role_contains="analyst", fresher_only=True)
    assert [j["id"] for j in res] == ["ok"]
    assert original == snapshot

    res[0]["title"] = "Mutated"
    assert original[0]["title"] == "Analyst"

    assert search(None) == []
    assert search(original, city="Atlantis") == []


def test_http_endpoint_search_and_sorting():
    status, _, body = handle_request("GET", "/jobs?city=Pune&q=analyst")
    assert status == 200
    assert isinstance(body, list)
    assert len(body) > 0
    assert all("analyst" in j["title"].lower() for j in body)
    assert all(j["city"].strip().lower() == "pune" for j in body)
    dates = [j["posted_on"] for j in body]
    assert dates == sorted(dates, reverse=True)

    status_all, _, body_all = handle_request("GET", "/jobs?fresher_only=0")
    assert status_all == 200
    assert len(body_all) == 300

    status_false, _, body_false = handle_request("GET", "/jobs?fresher_only=false&q=Senior")
    assert status_false == 200
    assert len(body_false) > 0


def test_http_endpoint_validation_and_errors(tmp_path):
    # Invalid boolean
    status, _, body = handle_request("GET", "/jobs?fresher_only=maybe")
    assert status == 400
    assert "error" in body

    # Exceeds max length (100)
    status, _, body = handle_request("GET", f"/jobs?q={'a' * 101}")
    assert status == 400
    assert "error" in body

    status, _, body = handle_request("GET", f"/jobs?city={'b' * 101}")
    assert status == 400
    assert "error" in body

    # Wrong path & method
    assert handle_request("GET", "/unknown")[0] == 404
    assert handle_request("POST", "/jobs")[0] == 405

    # Missing, empty, and corrupted data files do not crash or leak paths
    missing_path = tmp_path / "does_not_exist.json"
    status, _, body = handle_request("GET", "/jobs", data_path=missing_path)
    assert status == 500
    assert "does_not_exist" not in json.dumps(body)
    assert str(tmp_path) not in json.dumps(body)

    empty_file = tmp_path / "empty.json"
    empty_file.write_text("", encoding="utf-8")
    status, _, body = handle_request("GET", "/jobs", data_path=empty_file)
    assert status == 500
    assert str(tmp_path) not in json.dumps(body)

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    status, _, body = handle_request("GET", "/jobs", data_path=bad_json)
    assert status == 500
    assert str(tmp_path) not in json.dumps(body)


def test_live_http_server():
    server = create_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/jobs?city=bangalore&q=developer") as resp:
            assert resp.status == 200
            assert "application/json" in resp.headers.get("Content-Type", "")
            payload = json.loads(resp.read().decode("utf-8"))
            assert isinstance(payload, list)
            assert len(payload) > 0
            assert all("developer" in j["title"].lower() for j in payload)

        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/jobs?fresher_only=invalid")
            assert False, "Expected HTTPError 400"
        except urllib.error.HTTPError as err:
            assert err.code == 400
            err_body = json.loads(err.read().decode("utf-8"))
            assert "error" in err_body
    finally:
        server.shutdown()
        server.server_close()


def test_search_sorts_newest_first_with_missing_or_invalid_dates():
    jobs = [
        {"id": "missing", "title": "Dev", "city": "Pune", "experience": "0 yrs"},
        {"id": "older", "title": "Dev", "city": "Pune", "experience": "0 yrs", "posted_on": "2026-11-05"},
        {"id": "blank", "title": "Dev", "city": "Pune", "experience": "0 yrs", "posted_on": "   "},
        {"id": "newest", "title": "Dev", "city": "Pune", "experience": "0 yrs", "posted_on": "2026-11-28"},
        {"id": "none_date", "title": "Dev", "city": "Pune", "experience": "0 yrs", "posted_on": None},
        {"id": "invalid", "title": "Dev", "city": "Pune", "experience": "0 yrs", "posted_on": "not-a-date"},
        {"id": "middle", "title": "Dev", "city": "Pune", "experience": "0 yrs", "posted_on": "2026-11-15"},
    ]
    ids = [j["id"] for j in search(jobs)]
    assert ids[:3] == ["newest", "middle", "older"]
    assert ids[3] == "invalid"
    assert set(ids[4:]) == {"missing", "blank", "none_date"}
