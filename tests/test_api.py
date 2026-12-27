"""Tests d'intégration FastAPI (API REST, QR code, frontend statique et WebSocket)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import app


def test_api_and_websocket() -> None:
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1234)) as client:
        # 1. Frontend servi
        r = client.get("/")
        assert r.status_code == 200
        assert "CHRONIQUES" in r.text

        # 2. Assets statiques
        assert client.get("/static/styles.css").status_code == 200
        assert client.get("/static/app.js").status_code == 200

        # 3. Info système
        info = client.get("/api/system/info").json()
        assert "lan_ip" in info
        assert "player_join_url" in info
        assert len(info["voice_speakers"]) >= 9

        # 4. QR code PNG
        qr = client.get("/api/system/qrcode")
        assert qr.status_code == 200
        assert qr.headers["content-type"] == "image/png"
        assert qr.content[:8] == b"\x89PNG\r\n\x1a\n"

        # 5. Campagne par défaut chargée
        camps = client.get("/api/campaigns").json()["campaigns"]
        assert len(camps) >= 1
        default_camp = next((c for c in camps if c["id"] == "camp_val_dombre"), camps[0])
        cid = default_camp["id"]

        snap = client.get(f"/api/campaigns/{cid}").json()
        assert snap["campaign"]["id"] == cid
        assert snap["players"] == []  # une partie neuve n'impose aucun héros
        assert client.post(f"/api/campaigns/{cid}/players/ready", json={}).json()["player"]["name"]

        # 6. Jet de dé manuel + WebSocket temps réel
        with client.websocket_connect(f"ws://localhost/ws/{cid}?role=mobile&player_name=TestPhone") as ws:
            first_msg = ws.receive_json()
            assert first_msg["type"] in ("presence", "state_update")

            roll_resp = client.post(
                f"/api/campaigns/{cid}/roll",
                json={"player_name": "Thorin", "expression": "1d20+3", "label": "Test"},
            )
            assert roll_resp.status_code == 200
            assert "roll" in roll_resp.json()

    print("ALL FASTAPI & WEBSOCKET TESTS PASSED!")


if __name__ == "__main__":
    test_api_and_websocket()
