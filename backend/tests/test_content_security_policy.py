import pytest


@pytest.mark.parametrize(
    "path, expected_status",
    [
        ("/", 200),
        ("/login", 200),
        ("/signup", 200),
        ("/invitation", 200),
        ("/tester-access", 401),
    ],
)
def test_staging_html_csp(staging_app, path, expected_status):
    response = staging_app.client.get(path)

    assert response.status_code == expected_status
    assert "text/html" in response.headers["content-type"]

    policy = response.headers.get(
        "Content-Security-Policy", ""
    )

    directives = {
        directive.strip()
        for directive in policy.split(";")
        if directive.strip()
    }

    assert "object-src 'none'" in directives
    assert "base-uri 'self'" in directives
    assert "frame-ancestors 'none'" in directives
    assert "form-action 'self'" in directives


@pytest.mark.parametrize(
    "path, expected_status",
    [
        ("/health", 200),
        ("/clients", 401),
        ("/invitation/app.js", 200),
        ("/workspace", 303),
    ],
)
def test_staging_non_html_csp(
    staging_app, path, expected_status
):
    response = staging_app.client.get(path)

    assert response.status_code == expected_status
    assert "Content-Security-Policy" not in response.headers