from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt

from autotrade.config import get_settings
from autotrade.dev_actor import create_dev_actor


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _actor(name: str) -> tuple[str, str]:
    return create_dev_actor(name)


def _invite(
    client,
    organization_id: str,
    owner_token: str,
    person_id: str,
    roles: list[str],
) -> dict:
    response = client.post(
        f"/api/v1/organizations/{organization_id}/membership-invitations",
        json={"person_id": person_id, "role_codes": roles},
        headers=_headers(owner_token),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_organization_membership_invitation_acceptance_and_revocation(api_client):
    client = api_client
    owner_id, owner_token = _actor(f"Owner {uuid4()}")
    administrator_id, administrator_token = _actor(f"Administrator {uuid4()}")
    member_id, member_token = _actor(f"Inventory operator {uuid4()}")
    worker_id, worker_token = _actor(f"Pending worker {uuid4()}")
    outsider_id, outsider_token = _actor(f"Unrelated user {uuid4()}")

    organization = client.post(
        "/api/v1/organizations",
        json={"display_name": f"Test Dealer {uuid4()}"},
        headers=_headers(owner_token),
    )
    assert organization.status_code == 201, organization.text
    organization_id = organization.json()["organization_id"]
    assert organization.json()["membership_status"] == "active"
    assert "organization:manage_members" in organization.json()["role_codes"]

    own_organizations = client.get(
        "/api/v1/organizations",
        headers=_headers(owner_token),
    )
    assert own_organizations.status_code == 200
    assert any(row["organization_id"] == organization_id for row in own_organizations.json())

    admin_invitation = _invite(
        client,
        organization_id,
        owner_token,
        administrator_id,
        ["organization:manage_members", "inventory:manage"],
    )

    wrong_acceptance = client.post(
        f"/api/v1/membership-invitations/{admin_invitation['invitation_id']}/accept",
        headers=_headers(outsider_token),
    )
    assert wrong_acceptance.status_code == 403

    admin_acceptance = client.post(
        f"/api/v1/membership-invitations/{admin_invitation['invitation_id']}/accept",
        headers=_headers(administrator_token),
    )
    assert admin_acceptance.status_code == 200, admin_acceptance.text
    assert admin_acceptance.json()["membership_status"] == "active"

    member_invitation = _invite(
        client,
        organization_id,
        administrator_token,
        member_id,
        ["inventory:manage"],
    )
    member_acceptance = client.post(
        f"/api/v1/membership-invitations/{member_invitation['invitation_id']}/accept",
        headers=_headers(member_token),
    )
    assert member_acceptance.status_code == 200, member_acceptance.text

    member_organizations = client.get(
        "/api/v1/organizations",
        headers=_headers(member_token),
    )
    member_org = next(row for row in member_organizations.json() if row["organization_id"] == organization_id)
    assert member_org["role_codes"] == ["inventory:manage"]

    forbidden_member_list = client.get(
        f"/api/v1/organizations/{organization_id}/memberships",
        headers=_headers(member_token),
    )
    assert forbidden_member_list.status_code == 403

    members = client.get(
        f"/api/v1/organizations/{organization_id}/memberships",
        headers=_headers(administrator_token),
    )
    assert members.status_code == 200, members.text
    assert any(row["person_id"] == member_id for row in members.json())

    revoke_member = next(row for row in members.json() if row["person_id"] == member_id)
    revoked = client.post(
        f"/api/v1/organizations/{organization_id}/memberships/{revoke_member['membership_id']}/revoke",
        json={"reason": "Employment relationship ended."},
        headers=_headers(administrator_token),
    )
    assert revoked.status_code == 200, revoked.text
    assert client.get("/api/v1/organizations", headers=_headers(member_token)).json() == []
    assert client.get(
        f"/api/v1/organizations/{organization_id}/memberships",
        headers=_headers(member_token),
    ).status_code == 403

    # An administrator's pending invitations are revoked when their membership is removed.
    pending_worker_invitation = _invite(
        client,
        organization_id,
        administrator_token,
        worker_id,
        ["inventory:manage"],
    )
    admin_memberships = client.get(
        f"/api/v1/organizations/{organization_id}/memberships",
        headers=_headers(owner_token),
    )
    admin_membership = next(
        row for row in admin_memberships.json() if row["person_id"] == administrator_id
    )
    revoke_admin = client.post(
        f"/api/v1/organizations/{organization_id}/memberships/{admin_membership['membership_id']}/revoke",
        json={"reason": "Administrative access withdrawn."},
        headers=_headers(owner_token),
    )
    assert revoke_admin.status_code == 200, revoke_admin.text
    assert pending_worker_invitation["invitation_status"] == "pending"
    assert client.get("/api/v1/organizations", headers=_headers(administrator_token)).json() == []

    revoked_invite_acceptance = client.post(
        f"/api/v1/membership-invitations/{pending_worker_invitation['invitation_id']}/accept",
        headers=_headers(worker_token),
    )
    assert revoked_invite_acceptance.status_code == 409

    # The founder is the last remaining organization administrator and cannot revoke themselves.
    owner_memberships = client.get(
        f"/api/v1/organizations/{organization_id}/memberships",
        headers=_headers(owner_token),
    )
    owner_membership = next(row for row in owner_memberships.json() if row["person_id"] == owner_id)
    last_admin_revoke = client.post(
        f"/api/v1/organizations/{organization_id}/memberships/{owner_membership['membership_id']}/revoke",
        json={"reason": "Attempt to remove the last administrator."},
        headers=_headers(owner_token),
    )
    assert last_admin_revoke.status_code == 409


def test_membership_invitation_expiry_is_persisted(api_client):
    client = api_client
    owner_id, owner_token = _actor(f"Owner {uuid4()}")
    invitee_id, invitee_token = _actor(f"Invitee {uuid4()}")

    organization = client.post(
        "/api/v1/organizations",
        json={"display_name": f"Expiry Dealer {uuid4()}"},
        headers=_headers(owner_token),
    )
    assert organization.status_code == 201, organization.text
    organization_id = organization.json()["organization_id"]

    now = datetime.now(timezone.utc)
    invitation = client.post(
        f"/api/v1/organizations/{organization_id}/membership-invitations",
        json={
            "person_id": invitee_id,
            "role_codes": ["inventory:manage"],
            "valid_from": (now - timedelta(days=3)).isoformat(),
            "valid_until": (now - timedelta(days=2)).isoformat(),
        },
        headers=_headers(owner_token),
    )
    assert invitation.status_code == 201, invitation.text

    accepted = client.post(
        f"/api/v1/membership-invitations/{invitation.json()['invitation_id']}/accept",
        headers=_headers(invitee_token),
    )
    assert accepted.status_code == 410

    from autotrade.config import get_settings
    import psycopg

    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        row = connection.execute(
            """
            SELECT invitation_status
              FROM participants.organization_membership_invitation
             WHERE invitation_id = %s
            """,
            (invitation.json()["invitation_id"],),
        ).fetchone()
    assert row[0] == "expired"


def test_platform_roles_are_database_grants_not_jwt_role_claims(api_client):
    participant_id, token = _actor(f"Unprivileged {uuid4()}")
    settings = get_settings()
    forged_token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "sub": participant_id,
            "aud": settings.jwt_audience,
            "iat": datetime.now(timezone.utc),
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
            "roles": ["platform:verify"],
        },
        settings.dev_jwt_secret,
        algorithm="HS256",
    )

    attempt = api_client.post(
        f"/api/v1/assertions/{uuid4()}/verify",
        json={"outcome": "confirmed", "notes": "Attempted unauthorized verification."},
        headers=_headers(forged_token),
    )
    assert attempt.status_code == 403
