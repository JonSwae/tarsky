from tarsky.agents.contracts import WorkerRequest, WorkerResponse


def test_worker_protocol_round_trips_json():
    request = WorkerRequest(
        id="cycle:BTCUSDT:milk",
        method="evaluate",
        params={"request": {"symbol": "BTCUSDT"}},
    )
    response = WorkerResponse(
        id=request.id,
        ok=True,
        result={"side": "long", "confidence": 0.7},
    )

    decoded_request = WorkerRequest.model_validate_json(request.model_dump_json())
    decoded_response = WorkerResponse.model_validate_json(response.model_dump_json())

    assert decoded_request.id == request.id
    assert decoded_response.result["side"] == "long"


def test_worker_error_requires_stable_code():
    response = WorkerResponse(
        id="cycle:BTCUSDT:krieg",
        ok=False,
        error={"code": "engine_unavailable", "message": "model unavailable"},
    )

    assert response.error.code == "engine_unavailable"
