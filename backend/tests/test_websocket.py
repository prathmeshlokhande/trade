"""WebSocket stream tests."""


def test_websocket_stream_tags_simulated_data(client):
    with client.websocket_connect("/ws/stream") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "market_update"
        assert msg["mode"] == "PAPER"
        assert msg["data_source"] == "SIMULATED"
        assert msg["is_live_data"] is False
        assert len(msg["payload"]) == 3
