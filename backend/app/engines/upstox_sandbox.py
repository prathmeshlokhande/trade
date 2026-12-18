"""Official Upstox Sandbox API Execution Client (v2/v3 endpoints).

Official Docs: https://upstox.com/developer/api-documentation/sandbox/
Official Sandbox Base URL: https://sandbox.upstox.com
Cost: Free (₹0), 24/7 simulated order lifecycle (24h persistence), no real money.

SECURITY INVARIANT:
This client REFUSES any base URL other than `https://sandbox.upstox.com` so demo
orders can NEVER accidentally reach production `https://api.upstox.com`.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse
import httpx

from backend.app.core.config import get_settings

OFFICIAL_SANDBOX_HOST = "sandbox.upstox.com"
PRODUCTION_HOSTS = {"api.upstox.com", "api-hft.upstox.com"}


class SandboxSecurityError(RuntimeError):
    """Raised if sandbox client is ever pointed at a non-sandbox or production URL."""


@dataclass
class SandboxOrderResponse:
    ok: bool
    status: str  # SUBMITTED / MODIFIED / CANCELLED / REJECTED / UNKNOWN / NOT_CONFIGURED
    execution_mode: str  # SANDBOX_EXECUTION
    broker_order_id: str | None = None
    http_status: int | None = None
    raw_response: dict[str, Any] | None = None
    error: str = ""
    can_retry: bool = False


class UpstoxSandboxClient:
    def __init__(
        self,
        base_url: str | None = None,
        access_token: str | None = None,
        http_client: Any = None,
        timeout_seconds: float = 8.0,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.upstox_sandbox_base_url).rstrip("/")
        self._validate_sandbox_url(self.base_url)
        self.access_token = settings.upstox_sandbox_access_token if access_token is None else access_token
        self._http_client = http_client
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _validate_sandbox_url(url: str) -> None:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if host in PRODUCTION_HOSTS or host != OFFICIAL_SANDBOX_HOST or parsed.scheme != "https":
            raise SandboxSecurityError(
                f"Blocked unsafe sandbox URL '{url}'. Only https://{OFFICIAL_SANDBOX_HOST} is permitted."
            )

    def is_configured(self) -> bool:
        return bool(self.access_token)

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.access_token}",
        }

    def connection_status(self) -> dict[str, Any]:
        return {
            "provider": "UPSTOX_SANDBOX",
            "base_url": self.base_url,
            "production_url_blocked": True,
            "credentials_configured": self.is_configured(),
            "status": "SANDBOX_READY" if self.is_configured() else "SANDBOX_CREDENTIALS_REQUIRED",
            "pricing": "Free (₹0 subscription)",
            "availability": "24/7 (24-hour order lifecycle persistence)",
            "supports": ["place_order", "modify_order", "cancel_order", "order_status"],
            "limitations": [
                "Sandbox does not stream real-time exchange market quotes; pair with authorized market data feed or clearly labeled SIMULATED_MARKET_DATA.",
                "Sandbox fills are simulated and must NEVER be reported as verified real-market trading performance.",
            ],
        }

    def _request(self, method: str, path: str, *, json_body: dict | None = None, params: dict | None = None) -> SandboxOrderResponse:
        if not self.is_configured():
            return SandboxOrderResponse(
                ok=False,
                status="NOT_CONFIGURED",
                execution_mode="SANDBOX_EXECUTION",
                error="UPSTOX_SANDBOX_ACCESS_TOKEN not configured in local .env.",
                can_retry=False,
            )

        url = f"{self.base_url}{path}"
        self._validate_sandbox_url(url)

        client = self._http_client or httpx.Client(timeout=self.timeout_seconds)
        try:
            resp = client.request(method, url, headers=self._headers(), json=json_body, params=params)
            try:
                body = resp.json()
            except Exception:
                body = {}
            if 200 <= resp.status_code < 300:
                order_id = None
                if isinstance(body, dict):
                    data = body.get("data") or {}
                    order_id = data.get("order_id") if isinstance(data, dict) else None
                return SandboxOrderResponse(
                    ok=True,
                    status="SUBMITTED",
                    execution_mode="SANDBOX_EXECUTION",
                    broker_order_id=str(order_id) if order_id else None,
                    http_status=resp.status_code,
                    raw_response=body,
                    can_retry=False,
                )
            return SandboxOrderResponse(
                ok=False,
                status="REJECTED",
                execution_mode="SANDBOX_EXECUTION",
                http_status=resp.status_code,
                raw_response=body,
                error=str(body.get("message") or f"HTTP {resp.status_code}"),
                can_retry=False,
            )
        except (httpx.TimeoutException, TimeoutError) as exc:
            # CRITICAL SAFETY: unknown status on timeout -> NEVER blindly retry!
            return SandboxOrderResponse(
                ok=False,
                status="UNKNOWN",
                execution_mode="SANDBOX_EXECUTION",
                error=f"Timeout contacting Upstox Sandbox (reconcile before retry): {exc}",
                can_retry=False,
            )
        except Exception as exc:
            return SandboxOrderResponse(
                ok=False,
                status="UNKNOWN",
                execution_mode="SANDBOX_EXECUTION",
                error=f"Network/API error contacting Upstox Sandbox: {type(exc).__name__}: {exc}",
                can_retry=False,
            )
        finally:
            if self._http_client is None:
                client.close()

    def place_order(
        self,
        *,
        instrument_token: str,
        quantity: int,
        transaction_type: str,  # BUY / SELL
        order_type: str = "LIMIT",
        price: float = 0.0,
        trigger_price: float = 0.0,
        product: str = "I",  # Intraday
        validity: str = "DAY",
        tag: str = "ai_algo_demo",
    ) -> SandboxOrderResponse:
        if quantity <= 0:
            return SandboxOrderResponse(ok=False, status="REJECTED", execution_mode="SANDBOX_EXECUTION", error="Invalid quantity <= 0.")
        payload = {
            "quantity": int(quantity),
            "product": product,
            "validity": validity,
            "price": round(float(price), 2),
            "tag": tag,
            "instrument_token": instrument_token,
            "order_type": order_type.upper(),
            "transaction_type": transaction_type.upper(),
            "disclosed_quantity": 0,
            "trigger_price": round(float(trigger_price), 2),
            "is_amo": False,
        }
        return self._request("POST", "/v2/order/place", json_body=payload)

    def modify_order(
        self,
        *,
        order_id: str,
        quantity: int,
        order_type: str = "LIMIT",
        price: float = 0.0,
        trigger_price: float = 0.0,
        validity: str = "DAY",
    ) -> SandboxOrderResponse:
        payload = {
            "order_id": order_id,
            "quantity": int(quantity),
            "validity": validity,
            "price": round(float(price), 2),
            "order_type": order_type.upper(),
            "trigger_price": round(float(trigger_price), 2),
            "disclosed_quantity": 0,
        }
        res = self._request("PUT", "/v2/order/modify", json_body=payload)
        if res.ok:
            res.status = "MODIFIED"
            res.broker_order_id = order_id
        return res

    def cancel_order(self, order_id: str) -> SandboxOrderResponse:
        res = self._request("DELETE", "/v2/order/cancel", params={"order_id": order_id})
        if res.ok:
            res.status = "CANCELLED"
            res.broker_order_id = order_id
        return res

    def get_order_details(self, order_id: str) -> SandboxOrderResponse:
        res = self._request("GET", "/v2/order/details", params={"order_id": order_id})
        if res.ok and isinstance(res.raw_response, dict):
            data = res.raw_response.get("data") or {}
            if isinstance(data, dict) and data.get("status"):
                res.status = str(data["status"]).upper()
            res.broker_order_id = order_id
        return res


DEMO_SANDBOX_EVALUATION = [
    {
        "broker": "Upstox Sandbox API",
        "official_sandbox": True,
        "selected": True,
        "pricing": "Free (₹0)",
        "base_url": "https://sandbox.upstox.com",
        "supports": "24/7 place, modify, cancel, order status (24h lifecycle)",
        "limitations": "No real-time market feed in sandbox; requires separate data provider or SIMULATED_MARKET_DATA.",
    },
    {
        "broker": "DhanHQ Sandbox",
        "official_sandbox": True,
        "selected": False,
        "pricing": "Free (no KYC required)",
        "base_url": "DhanHQ DevPortal",
        "supports": "Mock order routing & API syntax validation",
        "limitations": "No virtual money P&L or live market simulation.",
    },
    {
        "broker": "Angel One SmartAPI",
        "official_sandbox": False,
        "selected": False,
        "pricing": "Free API (no sandbox)",
        "base_url": "Production only",
        "supports": "Live API + free historical data",
        "limitations": "No official API sandbox or virtual paper-trading environment.",
    },
    {
        "broker": "Groww API",
        "official_sandbox": False,
        "selected": False,
        "pricing": "₹499 + tax/mo (no sandbox)",
        "base_url": "Production only",
        "supports": "Live API + native OC/Greeks",
        "limitations": "No official API sandbox; paid subscription required.",
    },
]
