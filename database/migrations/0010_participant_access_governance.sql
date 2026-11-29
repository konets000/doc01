-- DOC01 migration 0010: governed organization membership and database-backed role grants.

CREATE TABLE participants.organization_membership_invitation (
    invitation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    invited_person_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    requested_role_codes TEXT[] NOT NULL,
    invitation_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (invitation_status IN ('pending', 'accepted', 'revoked', 'expired')),
    valid_during TSTZRANGE NOT NULL,
    invited_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    accepted_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    revoked_by UUID REFERENCES participants.participant(entity_id),
    revocation_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (organization_id <> invited_person_id),
    CHECK (cardinality(requested_role_codes) > 0),
    CHECK (requested_role_codes <@ ARRAY[
        'organization:manage_members',
        'inventory:manage',
        'offers:manage',
        'communication:manage',
        'transactions:manage'
    ]::TEXT[]),
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK ((invitation_status <> 'accepted') OR accepted_at IS NOT NULL),
    CHECK ((invitation_status <> 'revoked') OR (
        revoked_at IS NOT NULL AND revoked_by IS NOT NULL
        AND revocation_reason IS NOT NULL AND length(trim(revocation_reason)) >= 12
    ))
);

ALTER TABLE participants.organization_membership_invitation
    ADD CONSTRAINT pending_membership_invitation_nonoverlap
    EXCLUDE USING gist (
        organization_id WITH =,
        invited_person_id WITH =,
        valid_during WITH &&
    )
    WHERE (invitation_status = 'pending');

CREATE INDEX membership_invitation_person_status_idx
    ON participants.organization_membership_invitation (invited_person_id, invitation_status, created_at DESC);
CREATE INDEX membership_invitation_org_status_idx
    ON participants.organization_membership_invitation (organization_id, invitation_status, created_at DESC);

CREATE TABLE participants.organization_membership (
    membership_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    person_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    invitation_id UUID NOT NULL UNIQUE
        REFERENCES participants.organization_membership_invitation(invitation_id),
    membership_status TEXT NOT NULL DEFAULT 'active'
        CHECK (membership_status IN ('active', 'revoked')),
    valid_during TSTZRANGE NOT NULL,
    accepted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    revoked_at TIMESTAMPTZ,
    revoked_by UUID REFERENCES participants.participant(entity_id),
    revocation_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (organization_id <> person_id),
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (
        (membership_status = 'active' AND revoked_at IS NULL)
        OR (membership_status = 'revoked' AND revoked_at IS NOT NULL AND revoked_by IS NOT NULL
            AND revocation_reason IS NOT NULL AND length(trim(revocation_reason)) >= 12)
    )
);

CREATE UNIQUE INDEX organization_membership_one_active_idx
    ON participants.organization_membership (organization_id, person_id)
    WHERE membership_status = 'active';
CREATE INDEX organization_membership_person_idx
    ON participants.organization_membership (person_id, membership_status, organization_id);
CREATE INDEX organization_membership_org_idx
    ON participants.organization_membership (organization_id, membership_status, person_id);

CREATE TABLE participants.role_grant (
    role_grant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    participant_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    role_code TEXT NOT NULL,
    scope_type TEXT NOT NULL CHECK (scope_type IN ('platform', 'organization')),
    scope_id UUID REFERENCES participants.participant(entity_id),
    valid_during TSTZRANGE NOT NULL,
    granted_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    revoked_at TIMESTAMPTZ,
    revoked_by UUID REFERENCES participants.participant(entity_id),
    revocation_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (
        (scope_type = 'platform' AND scope_id IS NULL
            AND role_code IN ('platform:verify', 'platform:manage_participants',
                              'platform:catalog_admin', 'platform:moderate'))
        OR
        (scope_type = 'organization' AND scope_id IS NOT NULL
            AND role_code IN ('organization:manage_members', 'inventory:manage',
                              'offers:manage', 'communication:manage', 'transactions:manage'))
    ),
    CHECK (
        (revoked_at IS NULL AND revoked_by IS NULL AND revocation_reason IS NULL)
        OR (revoked_at IS NOT NULL AND revoked_by IS NOT NULL
            AND revocation_reason IS NOT NULL AND length(trim(revocation_reason)) >= 12)
    )
);

CREATE UNIQUE INDEX role_grant_active_scope_unique_idx
    ON participants.role_grant (
        participant_id,
        role_code,
        scope_type,
        (COALESCE(scope_id, '00000000-0000-0000-0000-000000000000'::UUID))
    )
    WHERE revoked_at IS NULL;
CREATE INDEX role_grant_actor_scope_idx
    ON participants.role_grant (participant_id, scope_type, scope_id, role_code)
    WHERE revoked_at IS NULL;

CREATE FUNCTION participants.validate_organization_membership_types() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    organization_kind TEXT;
    person_kind TEXT;
BEGIN
    SELECT participant_kind INTO organization_kind
      FROM participants.participant
     WHERE entity_id = NEW.organization_id;

    SELECT participant_kind INTO person_kind
      FROM participants.participant
     WHERE entity_id = NEW.invited_person_id;

    IF organization_kind IS DISTINCT FROM 'organization' THEN
        RAISE EXCEPTION 'Membership organization % must be an organization participant', NEW.organization_id
            USING ERRCODE = '23514';
    END IF;

    IF person_kind IS DISTINCT FROM 'person' THEN
        RAISE EXCEPTION 'Membership subject % must be a person participant', NEW.invited_person_id
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER membership_invitation_participant_types
    BEFORE INSERT OR UPDATE OF organization_id, invited_person_id
    ON participants.organization_membership_invitation
    FOR EACH ROW EXECUTE FUNCTION participants.validate_organization_membership_types();

CREATE FUNCTION participants.validate_membership_types() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    organization_kind TEXT;
    person_kind TEXT;
BEGIN
    SELECT participant_kind INTO organization_kind
      FROM participants.participant
     WHERE entity_id = NEW.organization_id;

    SELECT participant_kind INTO person_kind
      FROM participants.participant
     WHERE entity_id = NEW.person_id;

    IF organization_kind IS DISTINCT FROM 'organization' THEN
        RAISE EXCEPTION 'Membership organization % must be an organization participant', NEW.organization_id
            USING ERRCODE = '23514';
    END IF;

    IF person_kind IS DISTINCT FROM 'person' THEN
        RAISE EXCEPTION 'Membership subject % must be a person participant', NEW.person_id
            USING ERRCODE = '23514';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM participants.organization_membership_invitation invitation
         WHERE invitation.invitation_id = NEW.invitation_id
           AND invitation.organization_id = NEW.organization_id
           AND invitation.invited_person_id = NEW.person_id
           AND invitation.invitation_status = 'accepted'
    ) THEN
        RAISE EXCEPTION 'Membership must reference an accepted invitation for the same organization and person'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER membership_participant_and_invitation_check
    BEFORE INSERT OR UPDATE OF organization_id, person_id, invitation_id
    ON participants.organization_membership
    FOR EACH ROW EXECUTE FUNCTION participants.validate_membership_types();

CREATE FUNCTION participants.validate_role_grant_scope() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    actor_kind TEXT;
    organization_kind TEXT;
BEGIN
    SELECT participant_kind INTO actor_kind
      FROM participants.participant
     WHERE entity_id = NEW.participant_id;

    IF actor_kind IS DISTINCT FROM 'person' THEN
        RAISE EXCEPTION 'Role grants must be assigned to person participants'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.scope_type = 'organization' THEN
        SELECT participant_kind INTO organization_kind
          FROM participants.participant
         WHERE entity_id = NEW.scope_id;

        IF organization_kind IS DISTINCT FROM 'organization' THEN
            RAISE EXCEPTION 'Organization-scoped role requires an organization participant'
                USING ERRCODE = '23514';
        END IF;

        IF NOT EXISTS (
            SELECT 1
              FROM participants.organization_membership membership
             WHERE membership.organization_id = NEW.scope_id
               AND membership.person_id = NEW.participant_id
               AND membership.membership_status = 'active'
               AND membership.valid_during && NEW.valid_during
        ) THEN
            RAISE EXCEPTION 'Organization-scoped grant requires an active membership overlapping its validity'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER role_grant_scope_check
    BEFORE INSERT OR UPDATE OF participant_id, role_code, scope_type, scope_id, valid_during
    ON participants.role_grant
    FOR EACH ROW EXECUTE FUNCTION participants.validate_role_grant_scope();


CREATE FUNCTION participants.revoke_membership_role_grants() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.membership_status = 'active' AND NEW.membership_status = 'revoked' THEN
        UPDATE participants.role_grant
           SET revoked_at = NEW.revoked_at,
               revoked_by = NEW.revoked_by,
               revocation_reason = NEW.revocation_reason
         WHERE participant_id = NEW.person_id
           AND scope_type = 'organization'
           AND scope_id = NEW.organization_id
           AND revoked_at IS NULL;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER membership_revocation_revoke_grants
    AFTER UPDATE OF membership_status ON participants.organization_membership
    FOR EACH ROW EXECUTE FUNCTION participants.revoke_membership_role_grants();
