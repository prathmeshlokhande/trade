"""WebSocket stream tests — verifies ZERO synthetic prices streamed in production."""


def test_websocket_stream_reports_honest_data_status_without_fake_prices(client):
    with client.websocket_connect("/ws/stream") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "market_update"
        assert msg["mode"] == "PAPER"
        assert msg["data_source"] in ("DATA UNAVAILABLE", "DISCONNECTED")
        assert msg["is_live_data"] is False
        assert len(msg["payload"]) == 4
        for row in msg["payload"]:
            assert row["ltp"] is None
            assert row["status"] in ("DATA UNAVAILABLE", "DISCONNECTED")
