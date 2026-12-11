"""Phase 0: sections, concepts, relations, Ossie export/validate/import."""
import yaml

from app.ossie import adapter


def _concept(client, **body):
    r = client.post("/api/ontology/concepts", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_core_seed_exports_valid_ossie(client):
    v = client.get("/api/ontology/sections/core/validate").json()
    assert v["schema_valid"], v["schema_errors"]
    doc = yaml.safe_load(client.get("/api/ontology/sections/core/export").text)
    assert doc["version"] == "0.3.0.dev0"
    party = next(c for c in doc["ontology"] if c["concept"] == "Party")
    assert party["identify_by"] == ["id"]
    assert party["relationships"][0]["verbalizes"] == ["{Party} is identified by {PartyId}"]


def test_cross_section_concepts_export_as_stubs(client):
    r = client.post("/api/ontology/sections", json={"key": "sales", "name": "Sales"})
    assert r.status_code == 201, r.text
    _concept(client, section="sales", name="Customer", extends=["Party"], definition="A buyer.")
    _concept(client, section="sales", name="SalesOrder", synonyms=["Order"])
    r = client.post(
        "/api/ontology/concepts/SalesOrder/relations",
        json={"name": "placedBy", "roles": [{"concept": "Customer"}], "multiplicity": "ManyToOne"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["verbalizations"] == ["{SalesOrder} placed by {Customer}"]

    sec = client.get("/api/ontology/sections/sales").json()
    assert sec["depends_on"] == ["core"]
    doc = yaml.safe_load(client.get("/api/ontology/sections/sales/export").text)
    assert adapter.validate(doc, "ontology") == []
    stub = next(c for c in doc["ontology"] if c["concept"] == "Party")
    assert stub["annotations"]["metalens"]["imported_from"] == "core"
    order = next(c for c in doc["ontology"] if c["concept"] == "SalesOrder")
    assert order["annotations"]["metalens"]["synonyms"] == ["Order"]


def test_rules(client):
    # names unique org-wide, case-insensitive
    r = client.post("/api/ontology/concepts", json={"section": "core", "name": "party"})
    assert r.status_code == 409
    # value types must trace to a built-in
    r = client.post("/api/ontology/concepts", json={"section": "core", "name": "Code", "kind": "VALUE"})
    assert r.status_code == 400
    # entity can't extend a value type
    r = client.post("/api/ontology/concepts", json={"section": "core", "name": "X", "extends": ["EmailAddress"]})
    assert r.status_code == 400
    # cycles
    r = client.put("/api/ontology/concepts/Party", json={"extends": ["Person"]})
    assert r.status_code == 400 and "cycle" in r.text
    # verbalization must use participants
    r = client.post(
        "/api/ontology/concepts/Person/relations",
        json={"name": "bornIn", "roles": [{"concept": "CountryCode"}], "verbalizations": ["{Person} born in {Planet}"]},
    )
    assert r.status_code == 400
    # deleting a concept others depend on needs force
    r = client.delete("/api/ontology/concepts/Party")
    assert r.status_code == 409
    assert any("Person extends Party" in d for d in r.json()["detail"]["details"])


def test_rename_updates_sentences_and_history(client):
    r = client.put("/api/ontology/concepts/Organisation", json={"name": "Organization"})
    assert r.status_code == 200, r.text
    rel = r.json()["relations"][0]
    assert rel["verbalizations"] == ["{Organization} is registered in {CountryCode}"]
    hist = client.get("/api/ontology/concepts/Organization/changes").json()
    assert hist[0]["action"] == "rename"


def test_roundtrip_import(client):
    doc = yaml.safe_load(client.get("/api/ontology/sections/core/export").text)
    client.post("/api/ontology/sections", json={"key": "copy", "name": "Copy"})
    # Rename concepts so they don't collide with Core's.
    text = yaml.safe_dump(doc).replace("Party", "Agent").replace("Person", "Human")
    text = text.replace("Organisation", "Firm").replace("EmailAddress", "Mailbox")
    text = text.replace("PartyId", "AgentId").replace("CountryCode", "Nation")
    r = client.post("/api/ontology/sections/copy/import", json={"content": text})
    assert r.status_code == 200, r.text
    res = r.json()
    assert len(res["concepts_created"]) == 6 and res["relations_created"] == 3
    again = yaml.safe_load(client.get("/api/ontology/sections/copy/export").text)
    assert adapter.validate(again, "ontology") == []
    agent = next(c for c in again["ontology"] if c["concept"] == "Agent")
    assert agent["identify_by"] == ["id"]


def test_import_rejects_invalid_document(client):
    r = client.post("/api/ontology/sections/core/import", json={"content": "version: 0.1\nname: x\nontology: []"})
    assert r.status_code == 400
    assert r.json()["detail"]["details"]


def test_graph_views(client):
    g = client.get("/api/ontology/graph").json()
    names = {n["name"] for n in g["nodes"]}
    assert {"Party", "Person", "Organisation", "PartyId"} <= names
    by_name = {n["name"]: n["id"] for n in g["nodes"]}
    kinds = {(e["type"], e["source"], e["target"]) for e in g["edges"]}
    assert ("extends", by_name["Person"], by_name["Party"]) in kinds
    assert ("relation", by_name["Party"], by_name["PartyId"]) in kinds
    # Hiding value types folds them into attributes.
    g = client.get("/api/ontology/graph", params={"values": False}).json()
    party = next(n for n in g["nodes"] if n["name"] == "Party")
    assert "PartyId" not in {n["name"] for n in g["nodes"]}
    assert any(a["type"] == "PartyId" for a in party["attributes"])
    # Neighbourhood of Person, one hop.
    g = client.get("/api/ontology/graph", params={"concept": "Person"}).json()
    assert {n["name"] for n in g["nodes"]} == {"Person", "Party", "EmailAddress"}
    assert next(n for n in g["nodes"] if n["name"] == "Person")["focus"]
    assert client.get("/api/ontology/graph", params={"concept": "Nope"}).status_code == 404
