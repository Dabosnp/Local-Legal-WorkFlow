import uuid

from fastapi.testclient import TestClient

from llw_anonymizer.entities import EntityType
from llw_anonymizer.main import create_app
from llw_anonymizer.models import AnalyzeRequest, KnownEntity


def test_valid_request_gets_501_stub() -> None:
    marker = f"MARKER-{uuid.uuid4()}"
    body = {"text": marker, "conversation_id": "c1"}
    response = TestClient(create_app()).post("/analyze", json=body)
    assert response.status_code == 501
    assert response.json() == {"error": "not_implemented", "stub": True}
    assert marker not in response.text


def test_text_full_of_detectable_entities_still_gets_501() -> None:
    text = "C.F. RSSMRA85T10A562S, IBAN IT60X0542811101000000123456, P.IVA 12345678903"
    response = TestClient(create_app()).post(
        "/analyze", json={"text": text, "conversation_id": "c"}
    )
    assert response.status_code == 501
    assert response.json() == {"error": "not_implemented", "stub": True}


def test_invalid_body_gets_422_without_echo() -> None:
    marker = f"MARKER-{uuid.uuid4()}"
    body = {"text": marker, "conversation_id": 5, "known_entities": [{"value": marker}]}
    response = TestClient(create_app()).post("/analyze", json=body)
    assert response.status_code == 422
    assert marker not in response.text


def test_empty_text_gets_422() -> None:
    response = TestClient(create_app()).post("/analyze", json={"text": "", "conversation_id": "c"})
    assert response.status_code == 422


def test_repr_does_not_contain_text() -> None:
    marker = f"MARKER-{uuid.uuid4()}"
    req = AnalyzeRequest(
        text=marker,
        conversation_id="c",
        known_entities=[
            KnownEntity(type=EntityType.PERSONA, value=marker, pseudonym="[PERSONA_1]")
        ],
    )
    if marker in repr(req):
        raise AssertionError("text leaked in repr")


def test_openapi_declares_analyze_response_model() -> None:
    schema = create_app().openapi()
    ok = schema["paths"]["/analyze"]["post"]["responses"]["200"]
    ref = ok["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("/AnalyzeResponse")
