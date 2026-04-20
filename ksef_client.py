"""KSeF 2.0 REST API client.

Implements the full token-based authentication flow, invoice metadata
querying and XML download, with retries, timeout handling, and logging.
"""
from __future__ import annotations

import base64
import logging
import random
import ssl
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.asymmetric.padding import MGF1, OAEP
from requests import Response

from config import base_url_for
from models import InvoiceMetadata, role_to_subject_types

log = logging.getLogger(__name__)


DEFAULT_TIMEOUT = 60
MAX_RETRIES = 4
BACKOFF_BASE = 1.5
POLL_INTERVAL = 2.0
POLL_TIMEOUT = 120.0
DEFAULT_PAGE_SIZE = 50


class KSeFError(Exception):
    """Generic KSeF API error."""

    def __init__(self, message: str, status: Optional[int] = None, payload: Any = None):
        super().__init__(message)
        self.status = status
        self.payload = payload


class KSeFAuthError(KSeFError):
    """Raised when authentication fails."""


class KSeFRateLimitError(KSeFError):
    """Raised when rate limited and retries exhausted."""


@dataclass
class AuthState:
    access_token: str = ""
    refresh_token: str = ""
    reference_number: str = ""
    access_token_exp: int = 0
    authorization_token: str = ""

    def is_authenticated(self) -> bool:
        return bool(self.access_token)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _load_rsa_public_key(cert_or_key_bytes: bytes) -> rsa.RSAPublicKey:
    """Accept either a PEM/DER certificate or a PEM/DER public key.

    Returns the extracted RSA public key.
    """
    b = cert_or_key_bytes.strip()
    errors: List[str] = []
    # Try PEM cert
    try:
        cert = x509.load_pem_x509_certificate(b)
        return cert.public_key()  # type: ignore[return-value]
    except Exception as exc:
        errors.append(f"pem_cert:{exc}")
    # Try DER cert
    try:
        cert = x509.load_der_x509_certificate(b)
        return cert.public_key()  # type: ignore[return-value]
    except Exception as exc:
        errors.append(f"der_cert:{exc}")
    # Try PEM public key
    try:
        return serialization.load_pem_public_key(b)  # type: ignore[return-value]
    except Exception as exc:
        errors.append(f"pem_pub:{exc}")
    # Try DER public key
    try:
        return serialization.load_der_public_key(b)  # type: ignore[return-value]
    except Exception as exc:
        errors.append(f"der_pub:{exc}")
    raise KSeFAuthError("Could not load public key/certificate: " + "; ".join(errors))


def _maybe_b64(data: str) -> bytes:
    """Accept either raw PEM text or base64-encoded DER/PEM data."""
    if isinstance(data, bytes):
        return data
    text = data.strip()
    if text.startswith("-----BEGIN"):
        return text.encode("utf-8")
    try:
        return base64.b64decode(text)
    except Exception:
        return text.encode("utf-8")


class KSeFClient:
    """HTTP client for KSeF 2.0.

    Usage:
        c = KSeFClient(environment='Test')
        c.authenticate_with_token(nip, ksef_token, status_cb=print)
        rows = c.fetch_invoice_metadata(nip, 'All', '2025-01-01', '2025-01-31')
        xml = c.download_invoice_xml(ksef_number)
    """

    def __init__(
        self,
        environment: str = "Test",
        base_url: Optional[str] = None,
        timeout: int = DEFAULT_TIMEOUT,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.environment = environment
        self.base_url = (base_url or base_url_for(environment)).rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.auth = AuthState()

    # -------------- HTTP plumbing --------------

    def _url(self, path: str) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            return path
        return f"{self.base_url}{path if path.startswith('/') else '/' + path}"

    def _headers(self, authed: bool = False, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "Accept": "application/json",
            "User-Agent": "KSeFDownloader/1.0",
        }
        if authed and self.auth.access_token:
            headers["Authorization"] = f"Bearer {self.auth.access_token}"
        if extra:
            headers.update(extra)
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        authed: bool = False,
        json_body: Any = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        expect_json: bool = True,
        stream: bool = False,
    ) -> Response:
        url = self._url(path)
        last_exc: Optional[Exception] = None
        for attempt in range(MAX_RETRIES):
            try:
                resp = self.session.request(
                    method,
                    url,
                    json=json_body,
                    params=params,
                    headers=self._headers(authed=authed, extra=headers),
                    timeout=self.timeout,
                    stream=stream,
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_exc = exc
                log.warning("%s %s network error (%s), retry %d", method, url, exc, attempt + 1)
                self._sleep_backoff(attempt)
                continue

            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else BACKOFF_BASE ** (attempt + 1)
                except ValueError:
                    wait = BACKOFF_BASE ** (attempt + 1)
                wait += random.uniform(0, 0.5)
                log.warning("Rate limited by %s, sleeping %.1fs", url, wait)
                time.sleep(wait)
                continue

            if 500 <= resp.status_code < 600 and attempt < MAX_RETRIES - 1:
                log.warning("%s %s HTTP %s, retrying", method, url, resp.status_code)
                self._sleep_backoff(attempt)
                continue

            if 400 <= resp.status_code < 600:
                payload = self._safe_json(resp)
                log.error("%s %s failed: HTTP %s: %s", method, url, resp.status_code, payload)
                if resp.status_code in (401, 403):
                    raise KSeFAuthError(
                        f"Authentication failed: HTTP {resp.status_code}",
                        status=resp.status_code,
                        payload=payload,
                    )
                raise KSeFError(
                    f"HTTP {resp.status_code} from {url}: {payload}",
                    status=resp.status_code,
                    payload=payload,
                )
            return resp

        if last_exc:
            raise KSeFError(f"Network failure calling {url}: {last_exc}") from last_exc
        raise KSeFRateLimitError(f"Rate limit/retries exhausted for {url}")

    def _sleep_backoff(self, attempt: int) -> None:
        wait = (BACKOFF_BASE ** attempt) + random.uniform(0, 0.4)
        time.sleep(min(wait, 10))

    @staticmethod
    def _safe_json(resp: Response) -> Any:
        try:
            return resp.json()
        except Exception:
            return resp.text[:2000]

    # -------------- Auth flow --------------

    def fetch_auth_challenge(self) -> Tuple[str, int]:
        """GET /auth/challenge -> (challenge, timestampMs)."""
        log.info("Fetching auth challenge")
        # KSeF 2.0 challenge endpoint is POST for initiating auth, but we also
        # support GET for test harnesses; try GET first then fall back to POST.
        try:
            resp = self._request("POST", "/auth/challenge", expect_json=True)
        except KSeFError as e:
            if e.status == 405:
                resp = self._request("GET", "/auth/challenge", expect_json=True)
            else:
                raise
        data = resp.json()
        challenge = data.get("challenge") or data.get("Challenge") or ""
        ts_raw = data.get("timestamp") or data.get("Timestamp") or data.get("challengeTimestamp")
        ts_ms = self._parse_timestamp_ms(ts_raw)
        if not challenge or not ts_ms:
            raise KSeFAuthError(f"Invalid challenge response: {data}", payload=data)
        log.debug("Challenge=%s timestamp=%s", challenge[:8] + "…", ts_ms)
        return challenge, ts_ms

    @staticmethod
    def _parse_timestamp_ms(raw: Any) -> int:
        if raw is None or raw == "":
            return 0
        if isinstance(raw, (int, float)):
            val = float(raw)
            # If less than 10^12, assume seconds
            return int(val if val > 1e12 else val * 1000)
        if isinstance(raw, str):
            s = raw.strip()
            if s.isdigit():
                v = int(s)
                return v if v > 1_000_000_000_000 else v * 1000
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return int(dt.timestamp() * 1000)
            except Exception:
                return 0
        return 0

    def fetch_public_key(self) -> rsa.RSAPublicKey:
        """GET /security/public-key-certificates and return an RSA public key.

        Response can be a list of certificates with {usage, certificate} entries,
        or a single cert/key. We pick an RSA key suitable for token encryption.
        """
        log.info("Fetching KSeF public key certificates")
        resp = self._request("GET", "/security/public-key-certificates")
        data = self._safe_json(resp)

        candidates: List[bytes] = []

        def add_candidate(blob: Any) -> None:
            if not blob:
                return
            if isinstance(blob, dict):
                for k in ("certificate", "publicKey", "pem", "data", "value"):
                    if k in blob:
                        add_candidate(blob[k])
                        return
                add_candidate(list(blob.values()))
                return
            if isinstance(blob, list):
                for item in blob:
                    add_candidate(item)
                return
            if isinstance(blob, str):
                candidates.append(_maybe_b64(blob))
            elif isinstance(blob, (bytes, bytearray)):
                candidates.append(bytes(blob))

        # Prefer entries with usage containing "TokenEncryption" or "Encryption"
        preferred: List[bytes] = []
        if isinstance(data, list):
            for item in data:
                usage = ""
                if isinstance(item, dict):
                    usage = str(item.get("usage") or item.get("Usage") or "").lower()
                if "token" in usage or "encrypt" in usage or not usage:
                    add_candidate(item)
                    if candidates:
                        preferred.append(candidates[-1])
                else:
                    add_candidate(item)
        else:
            add_candidate(data)

        for blob in preferred + candidates:
            try:
                key = _load_rsa_public_key(blob)
                if isinstance(key, rsa.RSAPublicKey):
                    log.debug("Loaded RSA public key, key size %s", key.key_size)
                    return key
            except Exception as exc:
                log.debug("Skipping candidate key: %s", exc)
        raise KSeFAuthError("No usable RSA public key returned by /security/public-key-certificates",
                            payload=data)

    @staticmethod
    def encrypt_token(ksef_token: str, timestamp_ms: int, public_key: rsa.RSAPublicKey) -> str:
        """RSA-OAEP(SHA-256) encrypt `token|timestampMs`, base64-encoded."""
        plaintext = f"{ksef_token}|{timestamp_ms}".encode("utf-8")
        ciphertext = public_key.encrypt(
            plaintext,
            OAEP(mgf=MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
        )
        return base64.b64encode(ciphertext).decode("ascii")

    def submit_ksef_token(
        self,
        nip: str,
        challenge: str,
        encrypted_token_b64: str,
    ) -> Dict[str, Any]:
        """POST /auth/ksef-token."""
        body = {
            "challenge": challenge,
            "contextIdentifier": {"type": "nip", "value": nip},
            "encryptedToken": encrypted_token_b64,
            "subjectIdentifierType": "certificateSubject",
            "authTokenRequest": {"encryptedToken": encrypted_token_b64},
        }
        log.info("Submitting KSeF token auth for NIP=%s", nip)
        resp = self._request("POST", "/auth/ksef-token", json_body=body)
        return resp.json()

    def poll_auth_status(self, reference_number: str, status_cb: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
        """Poll GET /auth/{referenceNumber} until successful or timeout."""
        log.info("Polling auth status referenceNumber=%s", reference_number)
        deadline = time.time() + POLL_TIMEOUT
        last: Dict[str, Any] = {}
        while time.time() < deadline:
            resp = self._request("GET", f"/auth/{reference_number}")
            last = resp.json()
            status = str(last.get("processingCode", last.get("status", ""))).lower()
            desc = last.get("processingDescription", last.get("description", ""))
            if status_cb:
                status_cb(f"Auth status: {status} {desc}")
            if status in ("success", "200", "ok") or last.get("processingCode") == 200:
                return last
            if status in ("failed", "error") or "error" in status:
                raise KSeFAuthError(f"Auth failed: {last}", payload=last)
            time.sleep(POLL_INTERVAL)
        raise KSeFAuthError(f"Auth polling timeout: {last}", payload=last)

    def redeem_token(self) -> Dict[str, Any]:
        """POST /auth/token/redeem using the authorization token as Bearer."""
        if not self.auth.authorization_token:
            raise KSeFAuthError("No authorization token to redeem")
        log.info("Redeeming access token")
        headers = {"Authorization": f"Bearer {self.auth.authorization_token}"}
        resp = self._request("POST", "/auth/token/redeem", headers=headers)
        data = resp.json()
        self.auth.access_token = data.get("accessToken", {}).get("token") if isinstance(data.get("accessToken"), dict) else data.get("accessToken", "")
        self.auth.refresh_token = data.get("refreshToken", {}).get("token") if isinstance(data.get("refreshToken"), dict) else data.get("refreshToken", "")
        if not self.auth.access_token:
            # Some payloads put tokens at top-level
            self.auth.access_token = data.get("access_token", "") or self.auth.access_token
            self.auth.refresh_token = data.get("refresh_token", "") or self.auth.refresh_token
        exp = data.get("accessTokenExpirationTime") or data.get("expiresAt")
        self.auth.access_token_exp = self._parse_timestamp_ms(exp) // 1000 if exp else 0
        if not self.auth.access_token:
            raise KSeFAuthError(f"Redeem did not return access token: {data}", payload=data)
        return data

    def refresh_access_token(self) -> Dict[str, Any]:
        """POST /auth/token/refresh using the refresh token as Bearer."""
        if not self.auth.refresh_token:
            raise KSeFAuthError("No refresh token available")
        log.info("Refreshing access token")
        headers = {"Authorization": f"Bearer {self.auth.refresh_token}"}
        resp = self._request("POST", "/auth/token/refresh", headers=headers)
        data = resp.json()
        access = data.get("accessToken")
        if isinstance(access, dict):
            access = access.get("token", "")
        self.auth.access_token = access or data.get("access_token", "")
        refresh = data.get("refreshToken")
        if isinstance(refresh, dict):
            refresh = refresh.get("token", "")
        if refresh or data.get("refresh_token"):
            self.auth.refresh_token = refresh or data.get("refresh_token", "")
        return data

    def authenticate_with_token(
        self,
        nip: str,
        ksef_token: str,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> AuthState:
        """Run the full KSeF 2.0 token auth flow."""
        if not nip or not ksef_token:
            raise KSeFAuthError("NIP and KSeF token are required")

        def emit(msg: str) -> None:
            log.info("%s", msg)
            if status_cb:
                status_cb(msg)

        emit("1/6 Requesting auth challenge")
        challenge, ts_ms = self.fetch_auth_challenge()

        emit("2/6 Fetching public key certificates")
        public_key = self.fetch_public_key()

        emit("3/6 Encrypting token")
        encrypted = self.encrypt_token(ksef_token, ts_ms, public_key)

        emit("4/6 Submitting encrypted token")
        submit = self.submit_ksef_token(nip, challenge, encrypted)
        reference = (
            submit.get("referenceNumber")
            or submit.get("ReferenceNumber")
            or submit.get("reference_number")
            or ""
        )
        authorization_token = (
            submit.get("authenticationToken")
            or submit.get("authorizationToken")
            or submit.get("authToken")
            or submit.get("token")
            or ""
        )
        if isinstance(authorization_token, dict):
            authorization_token = authorization_token.get("token", "")
        self.auth.authorization_token = authorization_token or ""
        self.auth.reference_number = reference
        if not reference:
            raise KSeFAuthError(f"Invalid submit response: {submit}", payload=submit)

        emit(f"5/6 Waiting for approval (ref {reference})")
        self.poll_auth_status(reference, status_cb=status_cb)

        emit("6/6 Redeeming access/refresh tokens")
        self.redeem_token()
        emit("Authenticated.")
        return self.auth

    def set_tokens(self, access: str, refresh: str, exp: int = 0) -> None:
        self.auth.access_token = access
        self.auth.refresh_token = refresh
        self.auth.access_token_exp = exp

    # -------------- Invoices --------------

    def _metadata_body(
        self,
        subject_type: str,
        date_from: str,
        date_to: str,
        date_type: str = "Invoicing",
    ) -> Dict[str, Any]:
        return {
            "subjectType": subject_type,
            "dateRange": {
                "dateType": date_type,
                "from": self._to_iso_date(date_from),
                "to": self._to_iso_date(date_to, end_of_day=True),
            },
        }

    @staticmethod
    def _to_iso_date(value: str, end_of_day: bool = False) -> str:
        if not value:
            return ""
        if "T" in value:
            return value
        try:
            dt = datetime.fromisoformat(value)
        except Exception:
            return value
        dt = dt.replace(hour=23 if end_of_day else 0,
                        minute=59 if end_of_day else 0,
                        second=59 if end_of_day else 0,
                        tzinfo=timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")

    def fetch_invoice_metadata(
        self,
        company_nip: str,
        role: str,
        date_from: str,
        date_to: str,
        page_size: int = DEFAULT_PAGE_SIZE,
        max_pages: int = 100,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> List[InvoiceMetadata]:
        """Aggregate metadata across subject types implied by `role`."""
        if not self.auth.is_authenticated():
            raise KSeFAuthError("Not authenticated")
        subject_types = role_to_subject_types(role)
        all_rows: List[InvoiceMetadata] = []
        seen_ksef: set[str] = set()
        for subj in subject_types:
            rows = self._fetch_metadata_for_subject(
                subj, date_from, date_to, page_size, max_pages, status_cb
            )
            for r in rows:
                key = r.ksef_number or f"{r.invoice_number}:{r.seller_nip}:{r.buyer_nip}"
                if key in seen_ksef:
                    continue
                seen_ksef.add(key)
                self._assign_direction(r, company_nip)
                all_rows.append(r)
        log.info("Fetched %d invoice metadata rows", len(all_rows))
        return all_rows

    def _fetch_metadata_for_subject(
        self,
        subject_type: str,
        date_from: str,
        date_to: str,
        page_size: int,
        max_pages: int,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> List[InvoiceMetadata]:
        body = self._metadata_body(subject_type, date_from, date_to)
        results: List[InvoiceMetadata] = []
        for page in range(max_pages):
            params = {"pageSize": page_size, "pageOffset": page}
            if status_cb:
                status_cb(f"Fetching {subject_type} page {page + 1}")
            resp = self._request(
                "POST",
                "/invoices/query/metadata",
                authed=True,
                json_body=body,
                params=params,
            )
            data = resp.json()
            items = self._extract_items(data)
            for item in items:
                row = self._metadata_from_payload(item, subject_type)
                results.append(row)
            if len(items) < page_size:
                break
            total = data.get("totalCount") or data.get("totalEntries")
            if total and len(results) >= int(total):
                break
        return results

    @staticmethod
    def _extract_items(data: Any) -> List[Dict[str, Any]]:
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            for key in ("invoiceHeaderList", "invoices", "items", "data", "content", "results"):
                value = data.get(key)
                if isinstance(value, list):
                    return [x for x in value if isinstance(x, dict)]
        return []

    @staticmethod
    def _as_str(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, (dict, list)):
            return ""
        return str(value)

    @classmethod
    def _metadata_from_payload(cls, item: Dict[str, Any], subject_type: str) -> InvoiceMetadata:
        seller = item.get("seller") or item.get("subject1") or item.get("issuer") or {}
        buyer = item.get("buyer") or item.get("subject2") or item.get("recipient") or {}
        if not isinstance(seller, dict):
            seller = {}
        if not isinstance(buyer, dict):
            buyer = {}
        gross = (
            item.get("grossAmount")
            or item.get("invoiceGrossAmount")
            or item.get("gross")
            or item.get("totalGross")
        )
        net = item.get("netAmount") or item.get("invoiceNetAmount") or item.get("net")
        vat = item.get("vatAmount") or item.get("invoiceVatAmount") or item.get("vat")
        status = item.get("status") or item.get("processingStatus") or "OK"
        return InvoiceMetadata(
            ksef_number=cls._as_str(item.get("ksefReferenceNumber") or item.get("ksefNumber")),
            invoice_number=cls._as_str(item.get("invoiceNumber") or item.get("number")),
            issue_date=cls._as_str(item.get("issueDate") or item.get("invoiceIssueDate")),
            acquisition_date=cls._as_str(item.get("acquisitionDate") or item.get("processingDate")),
            invoicing_date=cls._as_str(item.get("invoicingDate") or item.get("invoiceDate")),
            seller_name=cls._as_str(seller.get("name") or seller.get("fullName")),
            seller_nip=cls._as_str(seller.get("nip") or seller.get("identifier")),
            buyer_name=cls._as_str(buyer.get("name") or buyer.get("fullName")),
            buyer_nip=cls._as_str(buyer.get("nip") or buyer.get("identifier")),
            gross_amount=cls._as_str(gross),
            net_amount=cls._as_str(net),
            vat_amount=cls._as_str(vat),
            currency=cls._as_str(item.get("currency") or item.get("currencyCode") or "PLN"),
            subject_type=subject_type,
            invoice_type=cls._as_str(item.get("invoiceType")),
            status=cls._as_str(status),
            raw=item,
        )

    @staticmethod
    def _assign_direction(row: InvoiceMetadata, company_nip: str) -> None:
        from models import DIRECTION_BUY, DIRECTION_SELL, DIRECTION_UNKNOWN

        nip = (company_nip or "").strip()
        seller_nip = (row.seller_nip or "").strip()
        buyer_nip = (row.buyer_nip or "").strip()
        if nip and seller_nip and nip == seller_nip:
            row.direction = DIRECTION_SELL
        elif nip and buyer_nip and nip == buyer_nip:
            row.direction = DIRECTION_BUY
        elif row.subject_type == "Subject1":
            row.direction = DIRECTION_BUY
        elif row.subject_type == "Subject2":
            row.direction = DIRECTION_SELL
        else:
            row.direction = DIRECTION_UNKNOWN

    # -------------- Invoice download --------------

    def download_invoice_xml(self, ksef_number: str) -> bytes:
        if not self.auth.is_authenticated():
            raise KSeFAuthError("Not authenticated")
        if not ksef_number:
            raise KSeFError("Missing ksef number")
        headers = {"Accept": "application/xml"}
        resp = self._request(
            "GET",
            f"/invoices/ksef/{ksef_number}",
            authed=True,
            headers=headers,
            expect_json=False,
        )
        return resp.content
