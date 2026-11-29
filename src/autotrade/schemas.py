from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


def _check_aware_range(start: datetime, end: datetime | None) -> None:
    if start.tzinfo is None or start.utcoffset() is None:
        raise ValueError("Timestamps must include a timezone.")
    if end is not None:
        if end.tzinfo is None or end.utcoffset() is None:
            raise ValueError("Timestamps must include a timezone.")
        if end <= start:
            raise ValueError("The range end must be later than its start.")


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ManufacturerCreate(APIModel):
    legal_name: str = Field(min_length=1, max_length=180)
    country_of_origin: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    website_url: HttpUrl | None = None


class BrandCreate(APIModel):
    brand_name: str = Field(min_length=1, max_length=120)
    manufacturer_id: UUID | None = None
    relationship_type: Literal["owned_by", "manufactured_by", "licensed_to", "distributed_by"] = (
        "manufactured_by"
    )


class VehicleConceptCreate(APIModel):
    brand_id: UUID
    concept_name: str = Field(min_length=1, max_length=160)
    vehicle_category: str = Field(min_length=1, max_length=80)


class GenerationCreate(APIModel):
    generation_code: str = Field(min_length=1, max_length=80)
    generation_name: str | None = Field(default=None, max_length=160)
    first_model_year: int | None = Field(default=None, ge=1886, le=2200)
    last_model_year: int | None = Field(default=None, ge=1886, le=2200)

    @model_validator(mode="after")
    def validate_years(self) -> "GenerationCreate":
        if (
            self.first_model_year is not None
            and self.last_model_year is not None
            and self.first_model_year > self.last_model_year
        ):
            raise ValueError("first_model_year cannot exceed last_model_year.")
        return self


class SpecificationCreate(APIModel):
    jurisdiction_id: UUID
    model_year: int = Field(ge=1886, le=2200)
    variant_code: str = Field(default="standard", min_length=1, max_length=80)
    display_name: str = Field(min_length=1, max_length=180)


class VehicleIntake(APIModel):
    input_channel: Literal["manual", "dealer_feed", "registry", "marketplace", "inspection", "import", "other"] = "manual"
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    specification_id: UUID | None = None


class IdentifierCreate(APIModel):
    identifier_type: Literal["vin", "chassis_number", "registration_plate", "engine_number", "provider_id", "other"]
    issuing_authority: str = Field(min_length=1, max_length=160)
    jurisdiction_id: UUID | None = None
    value: str = Field(min_length=1, max_length=160)
    valid_from: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    valid_until: datetime | None = None

    @model_validator(mode="after")
    def validate_period(self) -> "IdentifierCreate":
        _check_aware_range(self.valid_from, self.valid_until)
        return self


class ClaimCreate(APIModel):
    predicate_code: str = Field(min_length=1, max_length=120)
    value: Any
    unit_code: str | None = Field(default=None, max_length=24)
    source_display_name: str = Field(default="Participant statement", min_length=1, max_length=180)
    valid_from: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    valid_until: datetime | None = None

    @model_validator(mode="after")
    def validate_claim(self) -> "ClaimCreate":
        _check_aware_range(self.valid_from, self.valid_until)
        if self.value is None:
            raise ValueError("A claim must contain a non-null value.")
        return self


class AssertionVerification(APIModel):
    outcome: Literal["confirmed", "not_confirmed", "inconclusive"]
    notes: str = Field(min_length=12, max_length=2000)


class SellingAuthorizationCreate(APIModel):
    principal_party_id: UUID
    permissions: list[Literal["advertise", "negotiate", "accept_offer", "sign_agreement", "manage_handover"]]
    exclusive: bool = False
    valid_from: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    valid_until: datetime | None = None

    @model_validator(mode="after")
    def validate_authorization(self) -> "SellingAuthorizationCreate":
        _check_aware_range(self.valid_from, self.valid_until)
        if not self.permissions:
            raise ValueError("At least one permission is required.")
        if len(set(self.permissions)) != len(self.permissions):
            raise ValueError("Permissions must not contain duplicates.")
        return self


class SellingAuthorizationActivate(APIModel):
    evidence_assertion_id: UUID
    review_note: str = Field(min_length=12, max_length=2000)


class InventoryPositionCreate(APIModel):
    vehicle_id: UUID
    authorization_id: UUID
    position_type: Literal["dealer_stock", "consignment", "brokerage", "private_sale", "wholesale"]
    available_from: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def validate_available_from(self) -> "InventoryPositionCreate":
        if self.available_from.tzinfo is None or self.available_from.utcoffset() is None:
            raise ValueError("available_from must include a timezone.")
        return self


class InventoryPositionTransition(APIModel):
    target_status: Literal["open", "suspended", "closed", "disputed"]
    reason: str = Field(min_length=12, max_length=2000)


class InventoryAvailabilityTransition(APIModel):
    availability_status: Literal["available", "temporarily_unavailable", "withdrawn"]
    reason: str = Field(min_length=12, max_length=2000)

class InventoryCostCreate(APIModel):
    cost_category: Literal[
        "acquisition",
        "transport",
        "inspection",
        "repair",
        "preparation",
        "storage",
        "financing",
        "insurance",
        "marketing",
        "commission",
        "other",
    ]
    amount_minor: int = Field(ge=0, le=9_223_372_036_854_775_807)
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    incurred_at: datetime
    paid_by: UUID | None = None
    payment_status: Literal["unknown", "unpaid", "partially_paid", "paid", "disputed"] = "unknown"
    evidence_assertion_id: UUID | None = None

    @model_validator(mode="after")
    def validate_incurred_at(self) -> "InventoryCostCreate":
        if self.incurred_at.tzinfo is None or self.incurred_at.utcoffset() is None:
            raise ValueError("incurred_at must include a timezone.")
        return self


class InventoryCostCorrection(InventoryCostCreate):
    reason: str = Field(min_length=12, max_length=2000)



OrganizationRole = Literal[
    "organization:manage_members",
    "inventory:manage",
    "offers:manage",
    "communication:manage",
    "transactions:manage",
]


class OrganizationCreate(APIModel):
    display_name: str = Field(min_length=2, max_length=180)


class MembershipInvitationCreate(APIModel):
    person_id: UUID
    role_codes: list[OrganizationRole] = Field(min_length=1, max_length=5)
    valid_from: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    valid_until: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc) + timedelta(days=7)
    )

    @model_validator(mode="after")
    def validate_invitation(self) -> "MembershipInvitationCreate":
        _check_aware_range(self.valid_from, self.valid_until)
        if len(set(self.role_codes)) != len(self.role_codes):
            raise ValueError("Role codes must not contain duplicates.")
        return self


class MembershipRevoke(APIModel):
    reason: str = Field(min_length=12, max_length=2000)


class SellingAuthorizationResponse(APIModel):
    decision: Literal["accepted", "rejected"]
    note: str = Field(min_length=12, max_length=2000)


class SellingAuthorizationRevoke(APIModel):
    reason: str = Field(min_length=12, max_length=2000)


class ResourceAccessRevoke(APIModel):
    reason: str = Field(min_length=12, max_length=2000)


VehicleIdentifierKind = Literal[
    "vin",
    "chassis_number",
    "registration_plate",
    "engine_number",
    "provider_id",
    "other",
]


class VehicleIntakeIdentifier(APIModel):
    identifier_type: VehicleIdentifierKind
    issuing_authority: str = Field(min_length=1, max_length=160)
    jurisdiction_id: UUID | None = None
    value: str = Field(min_length=1, max_length=160)


class VehicleResolutionIntake(APIModel):
    input_channel: Literal[
        "manual", "dealer_feed", "registry", "marketplace", "inspection", "import", "other"
    ] = "manual"
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    specification_id: UUID | None = None
    identifiers: list[VehicleIntakeIdentifier] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_intake(self) -> "VehicleResolutionIntake":
        keys = [
            (
                item.identifier_type,
                item.issuing_authority.strip().casefold(),
                item.jurisdiction_id,
                item.value.strip().casefold(),
            )
            for item in self.identifiers
        ]
        if len(set(keys)) != len(keys):
            raise ValueError("Vehicle intake cannot contain duplicate identifiers.")
        return self


class IdentityResolutionDecisionCreate(APIModel):
    outcome: Literal["matched_existing", "created_new", "unresolved", "conflict", "rejected"]
    selected_vehicle_id: UUID | None = None
    rationale: str = Field(min_length=12, max_length=2000)

    @model_validator(mode="after")
    def validate_decision(self) -> "IdentityResolutionDecisionCreate":
        if self.outcome == "matched_existing" and self.selected_vehicle_id is None:
            raise ValueError("matched_existing requires selected_vehicle_id.")
        if self.outcome != "matched_existing" and self.selected_vehicle_id is not None:
            raise ValueError("selected_vehicle_id is only valid for matched_existing.")
        return self


class VehicleIdentityMergeCreate(APIModel):
    redirected_vehicle_id: UUID
    canonical_vehicle_id: UUID
    rationale: str = Field(min_length=12, max_length=2000)

    @model_validator(mode="after")
    def validate_merge(self) -> "VehicleIdentityMergeCreate":
        if self.redirected_vehicle_id == self.canonical_vehicle_id:
            raise ValueError("A vehicle cannot be redirected to itself.")
        return self


class IdentifierVerification(APIModel):
    evidence_assertion_id: UUID
    notes: str = Field(min_length=12, max_length=2000)


class CatalogProviderCreate(APIModel):
    provider_code: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{1,63}$")
    display_name: str = Field(min_length=2, max_length=180)
    source_url: HttpUrl | None = None
    adapter_name: str = Field(min_length=2, max_length=120)
    adapter_version: str = Field(min_length=1, max_length=80)
    provider_schema_version: str | None = Field(default=None, max_length=80)
    mapping_version: str = Field(min_length=1, max_length=80)
    credential_reference: str | None = Field(default=None, max_length=300)


class CatalogProviderPolicyDecision(APIModel):
    decision: Literal["approve", "restrict", "revoke"]
    license_reference: str | None = Field(default=None, max_length=500)
    permitted_uses: list[
        Literal["collect", "store", "normalize", "display", "redistribute", "attribute"]
    ] = Field(default_factory=list, max_length=6)
    attribution_required: bool = False
    attribution_text: str | None = Field(default=None, max_length=1000)
    license_valid_until: datetime | None = None
    reason: str = Field(min_length=12, max_length=2000)

    @model_validator(mode="after")
    def validate_policy(self) -> "CatalogProviderPolicyDecision":
        if len(set(self.permitted_uses)) != len(self.permitted_uses):
            raise ValueError("permitted_uses cannot contain duplicates.")
        if self.decision == "approve":
            if not self.license_reference or not self.license_reference.strip():
                raise ValueError("Approval requires a license or usage-policy reference.")
            if not {"collect", "store"}.issubset(set(self.permitted_uses)):
                raise ValueError("Approval requires collect and store permissions.")
        if self.attribution_required and not (
            self.attribution_text and self.attribution_text.strip()
        ):
            raise ValueError("Required attribution needs non-empty attribution_text.")
        if self.license_valid_until is not None:
            if self.license_valid_until.tzinfo is None or self.license_valid_until.utcoffset() is None:
                raise ValueError("license_valid_until must include a timezone.")
            if self.license_valid_until <= datetime.now(timezone.utc):
                raise ValueError("license_valid_until must be in the future.")
        return self


class CatalogImportJobCreate(APIModel):
    idempotency_key: str = Field(min_length=8, max_length=128)
    requested_scope: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_idempotency_key(self) -> "CatalogImportJobCreate":
        if not self.idempotency_key.strip():
            raise ValueError("idempotency_key cannot be blank.")
        return self


class CatalogImportRecordCreate(APIModel):
    external_record_id: str = Field(min_length=1, max_length=300)
    provider_record_version: str | None = Field(default=None, max_length=160)
    retrieved_at: datetime
    raw_payload: dict[str, Any]

    @model_validator(mode="after")
    def validate_record(self) -> "CatalogImportRecordCreate":
        if not self.external_record_id.strip():
            raise ValueError("external_record_id cannot be blank.")
        if self.retrieved_at.tzinfo is None or self.retrieved_at.utcoffset() is None:
            raise ValueError("retrieved_at must include a timezone.")
        return self


class CatalogImportJobComplete(APIModel):
    outcome: Literal["completed", "partial", "failed"]
    reason: str = Field(min_length=12, max_length=2000)
