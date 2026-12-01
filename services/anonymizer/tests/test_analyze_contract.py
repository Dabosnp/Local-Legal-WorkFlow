import uuid

from fakes import FakeBackend, make_app
from fastapi.testclient import TestClient

from llw_anonymizer.entities import EntityType
from llw_anonymizer.main import create_app
from llw_anonymizer.models import AnalyzeRequest, KnownEntity


def test_valid_request_with_a_backend_gets_200_with_the_full_contract() -> None:
    # Was: "valid request gets 501 stub" (plan 005). Now 200 only with model + rules.
    marker = f"MARKER-{uuid.uuid4()}"
    body = {"text": f"Ieri {marker} ha firmato", "conversation_id": "c1"}
    with TestClient(make_app(FakeBackend({marker: EntityType.PERSONA}))) as client:
        response = client.post("/analyze", json=body)
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"entities", "pseudonymized_text", "proposed_mapping"}
    assert data["pseudonymized_text"] == "Ieri [PERSONA_1] ha firmato"
    assert marker not in data["pseudonymized_text"]
    assert set(data["entities"][0]) == {"type", "start", "end", "score", "source"}


def test_text_full_of_entities_without_a_model_is_503() -> None:
    # Was: "text full of detectable entities still gets 501". Rules alone never give a 200.
    text = "C.F. RSSMRA85T10A562S, IBAN IT60X0542811101000000123456, P.IVA 12345678903"
    with TestClient(make_app(None)) as client:
        response = client.post("/analyze", json={"text": text, "conversation_id": "c"})
    assert response.status_code == 503
    assert response.json() == {"error": "model_unavailable"}
    assert "RSSMRA85T10A562S" not in response.text


def test_invalid_body_gets_422_without_echo() -> None:
    marker = f"MARKER-{uuid.uuid4()}"
    body = {"text": marker, "conversation_id": 5, "known_entities": [{"value": marker}]}
    response = TestClient(create_app()).post("/analyze", json=body)
    assert response.status_code == 422
    assert marker not in response.text


def test_invalid_known_entity_type_gets_422_without_echo() -> None:
    marker = f"MARKER-{uuid.uuid4()}"
    known = [{"type": "PERSON", "value": marker, "pseudonym": "[PERSONA_1]"}]
    body = {"text": marker, "conversation_id": "c", "known_entities": known}
    with TestClient(make_app(FakeBackend())) as client:
        response = client.post("/analyze", json=body)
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
    responses = schema["paths"]["/analyze"]["post"]["responses"]
    ref = responses["200"]["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("/AnalyzeResponse")
    assert {"413", "500", "503", "504"} <= set(responses)
