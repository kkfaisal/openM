"""Phase 1: sources → extraction → reconciliation → review."""

GLOSSARY = (
    "Term,Definition,Synonyms,Broader term,Type\n"
    "Customer,A party that buys or may buy our products.,Client; Buyer,Party,entity\n"
    "Sales Order,A confirmed request from a customer to buy products.,Order,,entity\n"
    "Order Status,The lifecycle stage of a sales order.,,String,value\n"
    "Party,Somebody we deal with.,Counterparty,,entity\n"
)

TEXT = (
    "Our warehouse team handles fulfilment.\n"
    "A Shipment is a package of goods sent to a customer.\n"
    "Each Shipment belongs to one Sales Order.\n"
    "Invoice, also called a bill, is issued after shipping.\n"
)


def _upload(client, name, content, section="core"):
    r = client.post(
        "/api/sources/upload",
        files={"file": (name, content.encode(), "text/plain")},
        data={"section": section},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _pending(client, **params):
    return client.get("/api/proposals", params=params).json()


def test_glossary_becomes_proposals(client):
    src = _upload(client, "glossary.csv", GLOSSARY)
    detail = client.get(f"/api/sources/{src['id']}").json()
    assert detail["kind"] == "glossary" and detail["status"] == "PROCESSED", detail
    props = _pending(client, source=src["id"])
    titles = {p["title"] for p in props}
    assert "New concept Customer" in titles
    assert "New value type OrderStatus" in titles
    # Party already exists: its synonym becomes a proposal, its definition is kept.
    assert "Add synonym “Counterparty” to Party" in titles
    customer = next(p for p in props if p["title"] == "New concept Customer")
    assert customer["payload"]["extends"] == ["Party"]
    assert set(customer["payload"]["synonyms"]) == {"Client", "Buyer"}
    assert customer["evidence"] and customer["section"] == "core"


def test_approve_applies_and_keeps_evidence(client):
    src = _upload(client, "glossary.csv", GLOSSARY)
    p = next(p for p in _pending(client, source=src["id"]) if p["title"] == "New concept Customer")
    r = client.post(f"/api/proposals/{p['id']}/approve", json={"edits": {"definition": "Someone who buys from us."}})
    assert r.status_code == 200, r.text
    c = client.get("/api/ontology/concepts/Customer").json()
    assert c["definition"] == "Someone who buys from us."
    assert [x["name"] for x in c["parents"]] == ["Party"]
    assert c["status"] == "APPROVED" and c["evidence"]
    # Re-processing the same source doesn't propose Customer again.
    client.post(f"/api/sources/{src['id']}/process")
    assert not any(x["title"] == "New concept Customer" for x in _pending(client))


def test_text_relations_depend_on_concepts(client):
    _upload(client, "glossary.csv", GLOSSARY)
    src = _upload(client, "notes.txt", TEXT)
    props = _pending(client, source=src["id"])
    rel = next(p for p in props if p["kind"] == "NEW_RELATION")
    assert rel["payload"]["subject"] == "Shipment"
    assert rel["payload"]["roles"] == [{"concept": "SalesOrder"}]
    assert {d["title"] for d in rel["depends_on"]} == {"New concept Shipment", "New concept SalesOrder"}
    assert any(p["title"] == "New concept Invoice" and "bill" in p["payload"]["synonyms"] for p in props)
    # Approving the relation approves what it needs first.
    r = client.post(f"/api/proposals/{rel['id']}/approve", json={})
    assert r.status_code == 200, r.text
    assert len(r.json()["decided"]) == 3
    shipment = client.get("/api/ontology/concepts/Shipment").json()
    assert shipment["relations"][0]["verbalizations"] == ["{Shipment} belongs to {SalesOrder}"]


def test_reject_cascades_and_is_remembered(client):
    _upload(client, "glossary.csv", GLOSSARY)
    src = _upload(client, "notes.txt", TEXT)
    shipment = next(p for p in _pending(client, source=src["id"]) if p["title"] == "New concept Shipment")
    r = client.post(f"/api/proposals/{shipment['id']}/reject", json={"note": "Out of scope"})
    assert r.status_code == 200
    assert len(r.json()["decided"]) == 2  # the relation that needed it goes too
    client.post(f"/api/sources/{src['id']}/process")
    assert not any(p["title"] == "New concept Shipment" for p in _pending(client))


def test_ask_uses_the_ontology(client):
    r = client.post("/api/knowledge/ask", json={"question": "What is a Party?"})
    assert r.status_code == 200
    assert any(p.get("concept") == "Party" for p in r.json()["passages"])


def test_relation_before_its_concepts_are_defined(client):
    # Notes arrive first: SalesOrder is only mentioned, so it's suggested as a placeholder.
    notes = _upload(client, "notes.txt", TEXT)
    props = _pending(client, source=notes["id"])
    rel = next(p for p in props if p["kind"] == "NEW_RELATION")
    order = next(p for p in props if p["title"] == "New concept SalesOrder")
    assert order["payload"]["definition"] is None and order["confidence"] <= 0.45
    assert order["id"] in {d["id"] for d in rel["depends_on"]}
    # The glossary then defines it: same suggestion, now with a definition and synonym.
    _upload(client, "glossary.csv", GLOSSARY)
    order = next(p for p in _pending(client) if p["title"] == "New concept SalesOrder")
    assert order["payload"]["definition"].startswith("A confirmed request")
    assert "Order" in order["payload"]["synonyms"] and len(order["evidence"]) == 2
