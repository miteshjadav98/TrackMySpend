"""Keep configured browser origins able to preflight domain write methods."""

import httpx


async def test_allowed_origin_can_preflight_put_but_foreign_origin_is_rejected(
    client: httpx.AsyncClient,
) -> None:
    headers = {
        "Origin": "http://localhost:3000",
        "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "Content-Type, Idempotency-Key",
    }
    response = await client.options("/api/v1/debt-plans/example", headers=headers)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == headers["Origin"]
    assert "PUT" in response.headers["access-control-allow-methods"]
    foreign = await client.options(
        "/api/v1/debt-plans/example", headers={**headers, "Origin": "https://foreign.example"}
    )
    assert foreign.status_code == 400
    assert "access-control-allow-origin" not in foreign.headers
