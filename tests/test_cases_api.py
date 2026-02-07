import time

from fastapi.testclient import TestClient

import app.dependencies as deps
from app.config import settings
from app.main import app

API_HEADERS = {"x-api-key": "dev-api-key"}
ADMIN_HEADERS = {"x-api-key": "dev-api-key", "x-admin-api-key": "dev-admin-key"}


def test_happy_path_case_flow() -> None:
    client = TestClient(app)

    created = client.post(
        "/v1/cases",
        json={
            "appliance_type": "refrigerator",
            "issue_description": "Cooling is inconsistent and making noise",
            "zip_code": "75001",
            "color": "silver",
        },
        headers=API_HEADERS,
    )
    assert created.status_code == 201
    case_id = created.json()["id"]
    assert created.json()["state"] == "TROUBLESHOOTING"

    with_vision = client.post(
        f"/v1/cases/{case_id}/vision-results",
        json={
            "tool": {
                "tool_name": "vision_analyze",
                "idempotency_key": "vision-req-001",
                "attempt": 1,
            },
            "model_guess": "LG-LFXS28566",
            "confidence": 0.82,
            "visible_symptoms": ["condenser area dust buildup"],
            "safety_flags": [],
            "requires_human_review": False,
        },
        headers=API_HEADERS,
    )
    assert with_vision.status_code == 200
    assert with_vision.json()["state"] == "READY_TO_BOOK"

    availability = client.post(
        f"/v1/cases/{case_id}/availability",
        json={
            "tool": {
                "tool_name": "availability_fetch",
                "idempotency_key": "avail-req-001",
                "attempt": 1,
            }
        },
        headers=API_HEADERS,
    )
    assert availability.status_code == 200
    assert len(availability.json()["options"]) > 0


def test_conflict_when_availability_called_too_early() -> None:
    client = TestClient(app)
    created = client.post(
        "/v1/cases",
        json={
            "appliance_type": "washer",
            "issue_description": "Not draining",
            "zip_code": "60611",
        },
        headers=API_HEADERS,
    )
    case_id = created.json()["id"]
    availability = client.post(
        f"/v1/cases/{case_id}/availability",
        json={
            "tool": {
                "tool_name": "availability_fetch",
                "idempotency_key": "avail-req-002",
                "attempt": 1,
            }
        },
        headers=API_HEADERS,
    )
    assert availability.status_code == 409


def test_idempotent_vision_and_availability_tool_calls() -> None:
    client = TestClient(app)
    created = client.post(
        "/v1/cases",
        json={
            "appliance_type": "dryer",
            "issue_description": "Stops after five minutes",
            "zip_code": "10001",
        },
        headers=API_HEADERS,
    )
    case_id = created.json()["id"]

    vision_payload = {
        "tool": {
            "tool_name": "vision_analyze",
            "idempotency_key": "vision-same-key-001",
            "attempt": 1,
        },
        "model_guess": "Whirlpool-WED5000DW",
        "confidence": 0.91,
        "visible_symptoms": ["lint accumulation"],
        "safety_flags": [],
        "requires_human_review": False,
    }
    first_vision = client.post(
        f"/v1/cases/{case_id}/vision-results",
        json=vision_payload,
        headers=API_HEADERS,
    )
    second_vision = client.post(
        f"/v1/cases/{case_id}/vision-results",
        json=vision_payload,
        headers=API_HEADERS,
    )
    assert first_vision.status_code == 200
    assert second_vision.status_code == 200
    assert first_vision.json() == second_vision.json()

    availability_payload = {
        "tool": {
            "tool_name": "availability_fetch",
            "idempotency_key": "availability-same-key-001",
            "attempt": 1,
        }
    }
    first_availability = client.post(
        f"/v1/cases/{case_id}/availability",
        json=availability_payload,
        headers=API_HEADERS,
    )
    second_availability = client.post(
        f"/v1/cases/{case_id}/availability",
        json=availability_payload,
        headers=API_HEADERS,
    )
    assert first_availability.status_code == 200
    assert second_availability.status_code == 200
    assert first_availability.json() == second_availability.json()

    timeline = client.get(f"/v1/cases/{case_id}/timeline", headers=API_HEADERS)
    assert timeline.status_code == 200
    event_types = [event["type"] for event in timeline.json()["events"]]
    assert event_types.count("TOOL_SUCCEEDED") == 1
    assert event_types.count("APPOINTMENT_OPTIONS_RETURNED") == 1


def test_health_is_public_but_api_requires_key() -> None:
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    ready = client.get("/ready")
    assert ready.status_code == 200

    unauthorized = client.post(
        "/v1/cases",
        json={
            "appliance_type": "microwave",
            "issue_description": "Door latch issue",
            "zip_code": "33101",
        },
    )
    assert unauthorized.status_code == 401


def test_request_size_limit_and_tool_rate_limit() -> None:
    client = TestClient(app)
    original_max_body = settings.max_body_bytes
    original_limit = settings.tool_rate_limit_max_requests
    original_window = settings.tool_rate_limit_window_seconds
    try:
        settings.max_body_bytes = 100
        oversized = client.post(
            "/v1/cases",
            json={
                "appliance_type": "washer",
                "issue_description": "x" * 300,
                "zip_code": "90210",
            },
            headers=API_HEADERS,
        )
        assert oversized.status_code == 413

        settings.max_body_bytes = original_max_body
        settings.tool_rate_limit_max_requests = 1
        settings.tool_rate_limit_window_seconds = 60

        created = client.post(
            "/v1/cases",
            json={
                "appliance_type": "washer",
                "issue_description": "Not spinning",
                "zip_code": "90210",
            },
            headers=API_HEADERS,
        )
        case_id = created.json()["id"]
        payload = {
            "tool": {
                "tool_name": "vision_analyze",
                "idempotency_key": "rate-limit-test-key",
                "attempt": 1,
            },
            "model_guess": "test-model",
            "confidence": 0.2,
            "visible_symptoms": [],
            "safety_flags": [],
            "requires_human_review": False,
        }
        first = client.post(
            f"/v1/cases/{case_id}/vision-results",
            json=payload,
            headers=API_HEADERS,
        )
        second = client.post(
            f"/v1/cases/{case_id}/vision-results",
            json=payload,
            headers=API_HEADERS,
        )
        assert first.status_code == 200
        assert second.status_code == 429
    finally:
        settings.max_body_bytes = original_max_body
        settings.tool_rate_limit_max_requests = original_limit
        settings.tool_rate_limit_window_seconds = original_window


def test_async_job_queue_flow() -> None:
    client = TestClient(app)
    created = client.post(
        "/v1/cases",
        json={
            "appliance_type": "dishwasher",
            "issue_description": "Leaking under door",
            "zip_code": "30301",
        },
        headers=API_HEADERS,
    )
    case_id = created.json()["id"]

    vision_job = client.post(
        f"/v1/cases/{case_id}/jobs/vision-analysis",
        json={"idempotency_key": "vision-async-job-001"},
        headers=API_HEADERS,
    )
    assert vision_job.status_code == 202
    assert vision_job.json()["status"] == "QUEUED"
    vision_job_id = vision_job.json()["id"]

    processed = client.post("/v1/jobs/process-next", headers=ADMIN_HEADERS)
    assert processed.status_code == 200
    assert processed.json()["id"] == vision_job_id
    assert processed.json()["status"] == "SUCCEEDED"

    loaded = client.get(f"/v1/jobs/{vision_job_id}", headers=API_HEADERS)
    assert loaded.status_code == 200
    assert loaded.json()["status"] == "SUCCEEDED"

    availability_job = client.post(
        f"/v1/cases/{case_id}/jobs/availability-refresh",
        json={"idempotency_key": "availability-async-job-001"},
        headers=API_HEADERS,
    )
    assert availability_job.status_code == 202
    processed_availability = client.post("/v1/jobs/process-next", headers=ADMIN_HEADERS)
    assert processed_availability.status_code == 200
    assert processed_availability.json()["status"] == "SUCCEEDED"


def test_background_worker_processes_jobs_when_enabled() -> None:
    original_enabled = settings.enable_background_worker
    original_poll = settings.worker_poll_interval_seconds
    settings.enable_background_worker = True
    settings.worker_poll_interval_seconds = 0.05
    deps.get_background_worker_runner.cache_clear()
    deps.get_job_queue.cache_clear()
    deps._get_worker.cache_clear()
    deps._get_orchestrator.cache_clear()
    try:
        with TestClient(app) as client:
            created = client.post(
                "/v1/cases",
                json={
                    "appliance_type": "range",
                    "issue_description": "Burner ignites slowly",
                    "zip_code": "60601",
                },
                headers=API_HEADERS,
            )
            case_id = created.json()["id"]
            job = client.post(
                f"/v1/cases/{case_id}/jobs/vision-analysis",
                json={"idempotency_key": "vision-background-job-001"},
                headers=API_HEADERS,
            )
            job_id = job.json()["id"]

            status = "QUEUED"
            for _ in range(20):
                loaded = client.get(f"/v1/jobs/{job_id}", headers=API_HEADERS)
                status = loaded.json()["status"]
                if status in {"SUCCEEDED", "FAILED"}:
                    break
                time.sleep(0.05)
            assert status == "SUCCEEDED"
    finally:
        settings.enable_background_worker = original_enabled
        settings.worker_poll_interval_seconds = original_poll
        deps.get_background_worker_runner.cache_clear()
        deps.get_job_queue.cache_clear()
        deps._get_worker.cache_clear()
        deps._get_orchestrator.cache_clear()


def test_job_retries_and_moves_to_dead_letter() -> None:
    original_base = settings.worker_retry_base_delay_seconds
    original_max = settings.worker_retry_max_delay_seconds
    settings.worker_retry_base_delay_seconds = 0.01
    settings.worker_retry_max_delay_seconds = 0.01
    deps._get_worker.cache_clear()
    try:
        client = TestClient(app)
        created = client.post(
            "/v1/cases",
            json={
                "appliance_type": "washer",
                "issue_description": "Won't drain",
                "zip_code": "10010",
            },
            headers=API_HEADERS,
        )
        case_id = created.json()["id"]
        queued = client.post(
            f"/v1/cases/{case_id}/jobs/availability-refresh",
            json={"idempotency_key": "avail-dead-letter-001", "max_attempts": 2},
            headers=API_HEADERS,
        )
        job_id = queued.json()["id"]

        first = client.post("/v1/jobs/process-next", headers=ADMIN_HEADERS)
        assert first.status_code == 200
        assert first.json()["status"] == "QUEUED"
        assert first.json()["attempt_count"] == 1

        time.sleep(0.02)
        second = client.post("/v1/jobs/process-next", headers=ADMIN_HEADERS)
        assert second.status_code == 200
        assert second.json()["status"] == "DEAD_LETTER"
        assert second.json()["attempt_count"] == 2

        loaded = client.get(f"/v1/jobs/{job_id}", headers=API_HEADERS)
        assert loaded.status_code == 200
        assert loaded.json()["status"] == "DEAD_LETTER"
    finally:
        settings.worker_retry_base_delay_seconds = original_base
        settings.worker_retry_max_delay_seconds = original_max
        deps._get_worker.cache_clear()


def test_dead_letter_admin_routes() -> None:
    original_base = settings.worker_retry_base_delay_seconds
    original_max = settings.worker_retry_max_delay_seconds
    settings.worker_retry_base_delay_seconds = 0.01
    settings.worker_retry_max_delay_seconds = 0.01
    deps._get_worker.cache_clear()
    try:
        client = TestClient(app)
        created = client.post(
            "/v1/cases",
            json={
                "appliance_type": "washer",
                "issue_description": "Won't drain",
                "zip_code": "10010",
            },
            headers=API_HEADERS,
        )
        case_id = created.json()["id"]
        queued = client.post(
            f"/v1/cases/{case_id}/jobs/availability-refresh",
            json={"idempotency_key": "avail-dead-letter-002", "max_attempts": 1},
            headers=API_HEADERS,
        )
        job_id = queued.json()["id"]

        # Admin route requires extra key.
        forbidden = client.get("/v1/jobs/dead-letter", headers=API_HEADERS)
        assert forbidden.status_code == 403

        processed = client.post("/v1/jobs/process-next", headers=ADMIN_HEADERS)
        assert processed.status_code == 200
        assert processed.json()["status"] == "DEAD_LETTER"

        listed = client.get("/v1/jobs/dead-letter", headers=ADMIN_HEADERS)
        assert listed.status_code == 200
        dead_letter_ids = {item["id"] for item in listed.json()}
        assert job_id in dead_letter_ids

        retry_forbidden = client.post(f"/v1/jobs/{job_id}/retry", headers=API_HEADERS)
        assert retry_forbidden.status_code == 403

        retried = client.post(f"/v1/jobs/{job_id}/retry", headers=ADMIN_HEADERS)
        assert retried.status_code == 200
        assert retried.json()["status"] == "QUEUED"
        assert retried.json()["attempt_count"] == 0
    finally:
        settings.worker_retry_base_delay_seconds = original_base
        settings.worker_retry_max_delay_seconds = original_max
        deps._get_worker.cache_clear()


def test_queue_metrics_admin_route_requires_admin_key() -> None:
    client = TestClient(app)
    forbidden = client.get("/v1/metrics/queue", headers=API_HEADERS)
    assert forbidden.status_code == 403

    allowed = client.get("/v1/metrics/queue", headers=ADMIN_HEADERS)
    assert allowed.status_code == 200
    payload = allowed.json()
    assert set(payload.keys()) == {
        "queued",
        "running",
        "succeeded",
        "failed",
        "dead_letter",
        "oldest_queued_age_seconds",
    }


def test_error_codes_are_returned_for_auth_and_domain_errors() -> None:
    client = TestClient(app)

    unauthorized = client.post(
        "/v1/cases",
        json={
            "appliance_type": "fridge",
            "issue_description": "warm inside",
            "zip_code": "75001",
        },
    )
    assert unauthorized.status_code == 401
    assert unauthorized.json()["error_code"] == "AUTH_INVALID_API_KEY"

    not_found = client.get(
        "/v1/jobs/00000000-0000-0000-0000-000000000000", headers=API_HEADERS
    )
    assert not_found.status_code == 404
    assert not_found.json()["detail"]["error_code"] == "JOB_NOT_FOUND"


def test_voice_session_flow() -> None:
    client = TestClient(app)
    inbound = client.post(
        "/v1/voice/inbound",
        json={"call_id": "call-001", "from_number": "+15551234567"},
        headers=API_HEADERS,
    )
    assert inbound.status_code == 200
    assert "shs service agent" in inbound.json()["text"].lower()

    first_utterance = client.post(
        "/v1/voice/call-001/utterance",
        json={"transcript": "My washer is not draining", "is_final": True},
        headers=API_HEADERS,
    )
    assert first_utterance.status_code == 200
    assert first_utterance.json()["case_id"] is None
    assert "safe check" in first_utterance.json()["text"].lower()

    second_utterance = client.post(
        "/v1/voice/call-001/utterance",
        json={"transcript": "It is still not working", "is_final": True},
        headers=API_HEADERS,
    )
    assert second_utterance.status_code == 200
    assert second_utterance.json()["case_id"] is not None
    assert second_utterance.json()["case_state"] == "READY_TO_BOOK"
    assert "created the case" in second_utterance.json()["text"].lower()

    session = client.get("/v1/voice/call-001", headers=API_HEADERS)
    assert session.status_code == 200
    assert session.json()["call_id"] == "call-001"
    assert session.json()["case_id"] is not None


def test_twilio_voice_webhooks_return_twiml() -> None:
    client = TestClient(app)
    inbound = client.post(
        "/v1/voice/twilio/inbound",
        data={"CallSid": "CA123", "From": "+15550000000", "To": "+15559999999"},
    )
    assert inbound.status_code == 200
    assert "<Response>" in inbound.text
    assert "<Play>" in inbound.text
    assert "<Record" in inbound.text

    utterance = client.post(
        "/v1/voice/twilio/utterance",
        data={"CallSid": "CA123", "SpeechResult": "My fridge is warm", "Confidence": "0.84"},
    )
    assert utterance.status_code == 200
    assert "<Response>" in utterance.text
    assert "<Play>" in utterance.text


def test_twilio_stream_inbound_and_websocket_lifecycle() -> None:
    client = TestClient(app)
    inbound = client.post(
        "/v1/voice/twilio/stream/inbound",
        data={"CallSid": "CA_STREAM_1", "From": "+15550000000", "To": "+15559999999"},
    )
    assert inbound.status_code == 200
    assert "<Connect>" in inbound.text
    assert "<Stream" in inbound.text

    with client.websocket_connect("/v1/voice/twilio/media-stream") as ws:
        ws.send_json({"event": "start", "start": {"streamSid": "MZ123", "callSid": "CA_STREAM_1"}})
        ws.send_json({"event": "stop"})
