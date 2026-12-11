"""First-start bootstrap: the shared Core section (plus starter concepts in demo mode)."""
from __future__ import annotations

import os

from sqlalchemy.orm import Session


def _seed_ontology(db: Session) -> None:
    """Create the shared Core section on first start.

    Starter concepts (Party, Person, Organisation and a few value types) are
    only added in demo mode (``BOOTSTRAP_DEMO_DATA``, on by default in dev).
    """
    from .models import OntologySection
    from .services import ontology as onto

    if db.query(OntologySection).count() > 0:
        return
    core = onto.create_section(
        db,
        key="core",
        name="Core",
        description="Concepts shared across the whole organisation. Other sections build on these.",
        prefix="core",
        color="#7b5fc7",
        actor="seed",
    )
    if os.getenv("BOOTSTRAP_DEMO_DATA", "true").lower() in ("1", "true", "yes"):
        def concept(name, kind, definition, extends=(), synonyms=()):
            return onto.create_concept(
                db, section=core, name=name, kind=kind, definition=definition,
                extends=list(extends), synonyms=list(synonyms), status="APPROVED", actor="seed",
            )

        concept("PartyId", "VALUE", "Unique identifier the organisation assigns to a party.", ["String"])
        concept("EmailAddress", "VALUE", "An electronic mail address.", ["String"], ["Email"])
        concept("CountryCode", "VALUE", "ISO 3166-1 alpha-2 country code.", ["String"])
        party = concept(
            "Party", "ENTITY",
            "A person or organisation the business has a relationship with.",
            synonyms=["Stakeholder"],
        )
        person = concept("Person", "ENTITY", "An individual human being.", ["Party"], ["Individual"])
        org = concept(
            "Organisation", "ENTITY", "A company, institution or other legal entity.",
            ["Party"], ["Company", "Business", "Organization"],
        )
        onto.create_relation(
            db, subject=party, name="id", roles=[{"concept": "PartyId"}], multiplicity="OneToOne",
            verbalizations=["{Party} is identified by {PartyId}"], status="APPROVED", actor="seed",
        )
        onto.update_concept(db, party, {"identify_by": ["id"]}, "seed")
        onto.create_relation(
            db, subject=person, name="email", roles=[{"concept": "EmailAddress"}],
            multiplicity="ManyToOne", verbalizations=["{Person} has {EmailAddress}"],
            status="APPROVED", actor="seed",
        )
        onto.create_relation(
            db, subject=org, name="country", roles=[{"concept": "CountryCode"}],
            multiplicity="ManyToOne", verbalizations=["{Organisation} is registered in {CountryCode}"],
            status="APPROVED", actor="seed",
        )
    db.commit()


def seed_if_empty(db: Session) -> None:
    """Bootstrap on startup. Idempotent."""
    _seed_ontology(db)
