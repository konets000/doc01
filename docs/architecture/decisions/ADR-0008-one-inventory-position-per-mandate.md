# ADR-0008: One non-closed inventory position per selling authorization

- **Status:** Accepted; database and API enforcement implemented in migration 0022
- **Date:** 2026-11-29
- **Scope:** Inventory-position cardinality under one selling authorization

## Context

An InventoryPosition is the seller's operational control record for one physical vehicle under one SellingAuthorization. It is not an offer, price version or publication channel. DOC01's commercial-supply model treats offers and listing publications as separate entities so one operational inventory position can support multiple propositions and channels without creating duplicate stock records.

The inventory schema previously allowed the same authorization_id to own multiple non-closed positions. That creates ambiguous operational state: one mandate can appear as several separately available stocks, and a later suspension, dispute, closure or reservation may be applied to only one representation.

## Decision

A selling authorization may control **at most one non-closed inventory position**.

- open, suspended and disputed positions occupy the authorization's position slot.
- closed is terminal and releases the slot. A new position may then be created under the same authorization, subject to the ordinary current-authority checks.
- The rule applies whether the authorization is exclusive or non-exclusive. Multiple different non-exclusive mandates may coexist under ADR-0007; each mandate may independently control one non-closed position.
- A suspended or disputed position cannot be bypassed by creating a second position under the same mandate.
- Multiple offers, immutable offer versions and listing-channel publications must be modeled in the commercial-supply domain and linked to the same inventory position. They must not be represented by duplicate inventory positions.

The invariant is keyed by authorization_id, not by a global vehicle key. This preserves the distinct non-exclusive mandate model while preventing duplication within a single mandate.

## Enforcement

Migration 0022 first takes a SHARE lock on inventory.inventory_position. This prevents concurrent position writes between the legacy-data preflight and unique-index creation. It then checks for existing duplicate non-closed positions and fails with an explicit error if any exist. Finally, it creates a PostgreSQL partial unique index over authorization_id for open, suspended and disputed rows.

The inventory-create API translates violations of this named index into HTTP 409. The database index is the concurrency boundary: simultaneous requests and direct SQL cannot create a second non-closed position even if they bypass an application-level pre-check.

## Consequences

- Closing a position is the only way to release its slot; suspension and dispute retain it.
- A seller changing the operational classification represented by position_type must close the old position and create a new one.
- A new active authorization may create its own position even if a previous authorization's position remains suspended after revocation. The previous position remains in history and is not made advertising-eligible.
- WP-08 offer/listing work must attach channel publications and offer versions to the inventory position rather than manufacturing inventory records for each channel.
