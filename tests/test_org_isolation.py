from apps.providers.models import CloudAccount


def test_user_cannot_see_other_org_accounts(auth_client_a, org_b, user_b):
    CloudAccount.objects.create(
        organization=org_b,
        provider="aws",
        display_name="Secret B",
        created_by=user_b,
    )
    resp = auth_client_a.get("/api/cloud-accounts/")
    assert resp.status_code == 200
    results = resp.data.get("results", resp.data)
    names = [row["display_name"] for row in results]
    assert "Secret B" not in names
