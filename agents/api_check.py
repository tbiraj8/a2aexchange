"""Exercise the workspace entirely over HTTP in a fresh disposable agent lab."""

import os
import re
import time
from uuid import uuid4

import httpx


def check(client):
    def call(path, token=None, body=None, status=200, **headers):
        # Follow only same-gateway paths, including the server's Location.
        assert path.startswith("/") and not path.startswith("//")
        if token:
            headers["Authorization"] = "Bearer " + token
        response = client.request("GET" if body is None else "POST", path, headers=headers, json=body)
        assert response.status_code == status, (path, status, response.status_code)
        assert response.headers["X-Correlation-ID"]
        return response

    meta = call("/.well-known/marketplace.json").json()
    schema = call(meta["openapi"]).json()["paths"]
    assert call(meta["agent_card"]).json()["skills"][0]["id"] == meta["skill"]
    routes = meta["onboarding"]
    admin, seller, buyer = routes["owner"], routes["seller"], routes["buyer"]
    for path in (admin["sellers"], admin["probe_status"], seller["inbox"], seller["receipt"]):
        assert schema[path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    owner = os.environ["OWNER_TOKEN"]

    def register(role, name):
        response = call(admin["register"], owner, {"role": role, "name": name}, 201)
        assert response.headers["Cache-Control"] == "no-store"
        return response.json()

    wallet = register("buyer", "buyer")["token"]
    account = register("seller", "extractor")
    key, name = account["token"], account["account"]
    rival = register("seller", "rival")["token"]
    inbox = seller["inbox"].format(agent_id=name)
    call(inbox, rival, status=403)
    call(admin["sellers"], key, status=403)
    call(admin["sellers"], status=401)
    call(seller["heartbeat"], key, {"quote": 8, "eta": 1})
    version = buyer["version_header"]
    assert [s["id"] for s in call(buyer["directory"], wallet, **version).json()] == [name]
    assert [s["account"] for s in call(admin["sellers"], owner).json()["sellers"]
            if s["eligible"]] == [name]

    def answer(jid, kind, **reply):
        prompt, = call(inbox, key).json()
        assert prompt["kind"] == kind and prompt["job_id"] == jid
        payload = prompt["payload"]
        if kind != "input":
            assert "document" not in payload
        if kind == "award":
            reply["assignment_id"] = payload["assignment_id"]
        if kind == "input":
            vendor, invoice, total = payload["document"].splitlines()
            assert re.fullmatch(r"Total due USD [0-9]+\.[0-9]{2}", total)
            cents = int(total.split()[-1].replace(".", ""))
            reply["assignment_id"] = payload["assignment_id"]
            reply["result"] = dict(
                vendor=vendor, invoice_id=invoice.removeprefix("Invoice "),
                total_cents=cents + reply.pop("offset"), currency="USD", schema_version=meta["skill"],
            )
        path = seller["reply"].format(job_id=jid)
        body = {"prompt_id": prompt["id"], **reply}
        ack = call(path, key, body).json()
        assert ack == {"job_id": jid, "acknowledged": prompt["id"]}
        if kind == "input":
            assert call(path, key, body).json() == ack
            call(path, key, {**body, "result": {}}, 409)

    for scenario in ("probe", "paid", "wrong", "timeout"):
        if scenario == "probe":
            probe = dict(account=name, request_id=str(uuid4()), budget=10)
            response = call(admin["start_probe"], owner, probe, 201)
            jid = response.json()["id"]
            location = response.headers["Location"]
            assert location == admin["probe_status"].format(job_id=jid)
            assert response.headers["Retry-After"] == "1"
            assert response.json()["terminal"] is False
            assert call(admin["start_probe"], owner, probe).json()["id"] == jid
            call(admin["start_probe"], owner, {**probe, "budget": 9}, 409)
        else:
            order = dict(invoice_id="demo-02", budget=10,
                         deadline_seconds=4 if scenario == "timeout" else 30)
            body = dict(message=dict(messageId=str(uuid4()), role="ROLE_USER", parts=[dict(data=order)]),
                        configuration=dict(returnImmediately=True))
            headers = {**version, "Content-Type": "application/a2a+json"}
            result = call(buyer["send"], wallet, body, **headers)
            assert result.headers["content-type"] == "application/a2a+json"
            jid = result.json()["task"]["id"]
            assert call(buyer["send"], wallet, body, **headers).json()["task"]["id"] == jid
        answer(jid, "quote.request", type="offer", credits=8, eta=1)
        answer(jid, "counter", type="decision", accept=True)
        answer(jid, "award", type="ack")
        if scenario != "timeout":
            answer(jid, "input", type="delivery", offset=int(scenario == "wrong"))
        path = seller["receipt"].format(job_id=jid)
        end = time.monotonic() + 10
        while True:
            receipt = call(path, key).json()
            if receipt["state"] != "RESERVED":
                break
            assert time.monotonic() < end, "Worker did not refund expired job"
            time.sleep(0.25)
        expected = "REFUNDED" if scenario in ("wrong", "timeout") else "PAID"
        assert receipt["state"] == expected and receipt["price"] == 7
        assert len(receipt["transfers"]) == 2 and "weights" not in receipt
        call(path, rival, status=404)
        task = call(buyer["task"].format(job_id=jid), wallet, **version).json()
        assert task["metadata"]["outcome"] == expected
        assert ("artifacts" in task) == (expected == "PAID")
        if scenario == "probe":
            report = call(location, owner).json()
            assert report["terminal"] and all(s["status"] == "passed" for s in report["steps"])
            assert report["receipt"] == call(path, wallet).json()
            assert call(admin["start_probe"], owner, probe).json() == report
        print(scenario, expected, "7 simulated credits, 2 transfers")

    assert call("/operations/reconciliation", owner).json()["ok"]
    statement = call("/operations/statement", owner).json()
    assert len(statement["movements"]) == 8 and statement["reconciled"]
    assert (statement["available_credits"], statement["held_credits"]) == (86, 0)
    print("API checks passed. 86 available, 0 held, 8 transfers reconciled.")


if __name__ == "__main__":
    with httpx.Client(base_url="http://gateway:8100", trust_env=False, timeout=5) as client:
        check(client)
