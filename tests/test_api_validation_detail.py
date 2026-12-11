"""The 422 error envelope keeps its pre-existing fields."""


def test_validation_error_detail_keeps_baseline_fields(client) -> None:
    response = client.post(
        "/api/v1/runs",
        json={"repo_full_name": "a b/c", "commit_sha": "a" * 40},
    )

    assert response.status_code == 422
    detail = response.json()["detail"][0]
    assert detail["input"] == "a b/c"
    assert detail["ctx"] == {"pattern": "^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$"}
    assert detail["url"].startswith("https://errors.pydantic.dev/")


def test_path_validation_error_is_json_serializable(client) -> None:
    response = client.post(
        "/api/v1/runs",
        json={
            "repo_full_name": "acme/demo",
            "commit_sha": "b" * 40,
            "paths": ["../secrets"],
        },
    )

    assert response.status_code == 422
    detail = response.json()["detail"][0]
    assert detail["type"] == "invalid_path"
