"""Price scraper, URL SSRF validator, multi-format price parser, and mock:// handler."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import random
import re
import socket
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import settings

logger = logging.getLogger(__name__)

ALLOWED_SCHEMES = frozenset({"http", "https", "mock"})

BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "0.0.0.0",
        "::1",
        "metadata",
        "metadata.google.internal",
        "169.254.169.254",
    }
)

BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".lan",
    ".home.arpa",
)

COMMON_PRICE_SELECTORS = (
    "[data-price]",
    "[data-product-price]",
    ".product-price",
    ".price-current",
    ".current-price",
    ".sale-price",
    ".special-price",
    ".a-price .a-offscreen",
    "#priceblock_ourprice",
    "#priceblock_dealprice",
    "#price",
    ".price",
)

_NUMBER_RE = re.compile(r"\d{1,3}(?: \d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)*")
_NEGATIVE_RE = re.compile(r"(?<!\S)-\s*\d")
_NUMERIC_LABEL_RE = re.compile(r"^(?:0x[0-9a-f]+|0[0-7]+|\d+)$", re.IGNORECASE)
_QUANT = Decimal("0.01")


class ScraperError(Exception):
    """Base error raised when fetching or parsing a product price fails."""


class InvalidURLError(ValueError):
    """Raised when a product URL fails scheme or SSRF safety validation."""


class PriceParseError(ScraperError, ValueError):
    """Raised when a price string or page cannot be parsed into a valid Decimal."""


@dataclass(frozen=True)
class ScrapedPrice:
    """Structured result returned by price scraping."""

    price: Decimal
    currency: str = "PLN"
    in_stock: bool = True


def _is_disallowed_ip(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> bool:
    """Return True if an IP address is private, loopback, link-local, or non-global."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_disallowed_ip(ip.ipv4_mapped)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def validate_product_url(url: str) -> str:
    """Validate product URL scheme and protect against SSRF to local/private hosts.

    Allows:
      - `http://` and `https://` URLs targeting public hostnames/IPs
      - `mock://` URLs for safe local/offline simulation and testing

    Rejects:
      - Any other scheme (`file://`, `ftp://`, `javascript:`, `gopher://`, etc.)
      - `localhost`, `*.local`, `*.internal`, single-label internal hostnames (e.g. `db`)
      - Private, loopback, link-local, multicast, reserved, or obfuscated IP addresses
    """
    if not isinstance(url, str):
        raise InvalidURLError("URL must be a string")

    cleaned = url.strip()
    if not cleaned:
        raise InvalidURLError("URL cannot be empty")
    if len(cleaned) > 2048:
        raise InvalidURLError("URL exceeds maximum length of 2048 characters")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise InvalidURLError(
            f"Unsupported URL scheme '{scheme or 'none'}'. "
            "Allowed schemes: http, https, mock."
        )

    if scheme == "mock":
        if not (parsed.netloc or parsed.path.strip("/")):
            raise InvalidURLError("Mock URL must include a resource path")
        return cleaned

    if parsed.username or parsed.password:
        raise InvalidURLError("URLs with embedded credentials are not allowed")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise InvalidURLError("URL must include a valid hostname")

    if hostname in BLOCKED_HOSTNAMES or any(
        hostname.endswith(suffix) for suffix in BLOCKED_SUFFIXES
    ):
        raise InvalidURLError(
            f"Blocked hostname '{hostname}': local/internal targets are not allowed"
        )

    # Check explicit IPv4 / IPv6 literals
    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        ip = None

    if ip is not None:
        if _is_disallowed_ip(ip):
            raise InvalidURLError(
                f"Blocked IP address '{hostname}': private/loopback targets are not allowed"
            )
        return cleaned

    # Reject single-label hostnames (e.g. "db", "redis", "2130706433", "0x7f000001")
    if "." not in hostname:
        raise InvalidURLError(
            f"Blocked hostname '{hostname}': must be a public domain name"
        )

    # Reject obfuscated numeric/octal/hex dotted IP forms like 0177.0.0.1 or 127.1
    labels = hostname.split(".")
    if all(_NUMERIC_LABEL_RE.match(label) for label in labels):
        raise InvalidURLError(
            f"Blocked obfuscated IP hostname '{hostname}'"
        )

    return cleaned


def _verify_dns_not_private(hostname: str, port: int | None) -> None:
    """Verify resolved DNS addresses are public; skip if offline (gaierror)."""
    try:
        addr_info = socket.getaddrinfo(hostname, port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return

    for info in addr_info:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if _is_disallowed_ip(ip):
            raise InvalidURLError(
                f"Hostname '{hostname}' resolved to disallowed IP '{ip_str}'"
            )


def _detect_currency(text: str, default: str = "PLN") -> str:
    """Detect currency ISO code from a price string or currency attribute."""
    if not text:
        return default
    upper = text.upper()
    if "PLN" in upper or "ZŁ" in upper or "ZL" in upper:
        return "PLN"
    if "EUR" in upper or "€" in text:
        return "EUR"
    if "USD" in upper or "$" in text:
        return "USD"
    if "GBP" in upper or "£" in text:
        return "GBP"
    if "CHF" in upper:
        return "CHF"
    if "CZK" in upper or "KČ" in upper:
        return "CZK"
    return default


def parse_price(raw: str) -> Decimal:
    """Parse Polish and international price strings into a quantized Decimal.

    Examples:
      - '1 299,99 zł' -> Decimal('1299.99')
      - '2499.00 PLN' -> Decimal('2499.00')
      - '€ 89,50'     -> Decimal('89.50')
      - '1.299,00 zł' -> Decimal('1299.00')
      - '$1,299.99'   -> Decimal('1299.99')
      - '1 299,- zł'  -> Decimal('1299.00')
    """
    if not isinstance(raw, str):
        raise PriceParseError("Price input must be a string")

    normalized = (
        raw.replace("\u00a0", " ")
        .replace("\u202f", " ")
        .replace("\u2009", " ")
        .replace("\t", " ")
        .strip()
    )
    if not normalized:
        raise PriceParseError("Price string is empty")

    # Convert European trailing ",-" / ".–" notation (e.g. "1 299,-") to ",00"
    normalized = re.sub(r"([.,])\s*[-–—](?=\s|$|[^\d])", r"\g<1>00", normalized)

    if _NEGATIVE_RE.search(normalized):
        raise PriceParseError(f"Negative price is not allowed: {raw!r}")

    match = _NUMBER_RE.search(normalized)
    if not match:
        raise PriceParseError(f"No numeric price found in: {raw!r}")

    token = re.sub(r"\s+", "", match.group(0))

    has_dot = "." in token
    has_comma = "," in token

    if has_dot and has_comma:
        # Whichever separator appears last is the decimal separator
        if token.rfind(",") > token.rfind("."):
            cleaned_num = token.replace(".", "").replace(",", ".")
        else:
            cleaned_num = token.replace(",", "")
    elif has_comma:
        if token.count(",") > 1:
            cleaned_num = token.replace(",", "")
        else:
            int_part, frac_part = token.split(",", 1)
            if len(frac_part) == 3 and int_part != "0" and 1 <= len(int_part) <= 3:
                cleaned_num = int_part + frac_part
            else:
                cleaned_num = f"{int_part}.{frac_part}"
    elif has_dot:
        if token.count(".") > 1:
            cleaned_num = token.replace(".", "")
        else:
            int_part, frac_part = token.split(".", 1)
            if len(frac_part) == 3 and int_part != "0" and 1 <= len(int_part) <= 3:
                cleaned_num = int_part + frac_part
            else:
                cleaned_num = f"{int_part}.{frac_part}"
    else:
        cleaned_num = token

    try:
        value = Decimal(cleaned_num).quantize(_QUANT, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise PriceParseError(f"Could not convert {raw!r} to Decimal") from exc

    if value <= 0:
        raise PriceParseError(f"Price must be positive, got {value}")

    return value


def _parse_availability(value: str | None) -> bool:
    """Interpret schema.org availability URL or text."""
    if not value:
        return True
    lower = value.lower()
    if any(
        marker in lower
        for marker in ("outofstock", "soldout", "discontinued", "out of stock")
    ):
        return False
    return True


def _extract_from_json_ld_node(node: Any) -> ScrapedPrice | None:
    """Recursively search JSON-LD objects for Product/Offer pricing."""
    if isinstance(node, list):
        for item in node:
            found = _extract_from_json_ld_node(item)
            if found is not None:
                return found
        return None

    if not isinstance(node, dict):
        return None

    if "@graph" in node:
        found = _extract_from_json_ld_node(node["@graph"])
        if found is not None:
            return found

    raw_type = node.get("@type", "")
    types = (
        [t.lower() for t in raw_type if isinstance(t, str)]
        if isinstance(raw_type, list)
        else [raw_type.lower()] if isinstance(raw_type, str) else []
    )

    is_offer = any(t in ("offer", "aggregateoffer") for t in types)
    is_product = "product" in types

    if is_offer or ("price" in node or "lowPrice" in node):
        raw_price = node.get("price")
        if raw_price is None:
            raw_price = node.get("lowPrice")
        if raw_price is None and isinstance(node.get("priceSpecification"), dict):
            raw_price = node["priceSpecification"].get("price")

        if raw_price is not None:
            try:
                price = parse_price(str(raw_price))
                currency = _detect_currency(str(node.get("priceCurrency", "")))
                in_stock = _parse_availability(str(node.get("availability", "")))
                return ScrapedPrice(price=price, currency=currency, in_stock=in_stock)
            except PriceParseError:
                pass

    if is_product and "offers" in node:
        found = _extract_from_json_ld_node(node["offers"])
        if found is not None:
            return found

    return None


def _extract_from_json_ld(soup: BeautifulSoup) -> ScrapedPrice | None:
    """Extract price from <script type="application/ld+json"> tags."""
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        content = script.string or script.get_text()
        if not content or not content.strip():
            continue
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            continue
        result = _extract_from_json_ld_node(payload)
        if result is not None:
            return result
    return None


def _extract_from_meta_and_microdata(soup: BeautifulSoup) -> ScrapedPrice | None:
    """Extract price from OpenGraph/product meta tags or itemprop='price'."""
    currency_meta = (
        soup.select_one('meta[property="product:price:currency"]')
        or soup.select_one('meta[property="og:price:currency"]')
        or soup.select_one('[itemprop="priceCurrency"]')
    )
    meta_currency = ""
    if currency_meta is not None:
        meta_currency = str(
            currency_meta.get("content") or currency_meta.get_text(" ", strip=True)
        )

    avail_el = soup.select_one('[itemprop="availability"]')
    in_stock = True
    if avail_el is not None:
        avail_val = str(
            avail_el.get("href")
            or avail_el.get("content")
            or avail_el.get_text(" ", strip=True)
        )
        in_stock = _parse_availability(avail_val)

    candidates = (
        'meta[property="product:price:amount"]',
        'meta[property="og:price:amount"]',
        'meta[itemprop="price"]',
        '[itemprop="price"]',
    )
    for selector in candidates:
        el = soup.select_one(selector)
        if el is None:
            continue
        raw_val = str(el.get("content") or el.get_text(" ", strip=True))
        if not raw_val:
            continue
        try:
            price = parse_price(raw_val)
            currency = _detect_currency(meta_currency or raw_val)
            return ScrapedPrice(price=price, currency=currency, in_stock=in_stock)
        except PriceParseError:
            continue

    return None


def _extract_from_common_selectors(soup: BeautifulSoup) -> ScrapedPrice | None:
    """Fallback extraction using common e-commerce CSS selectors."""
    for selector in COMMON_PRICE_SELECTORS:
        for el in soup.select(selector):
            raw_val = (
                el.get("data-price")
                or el.get("data-product-price")
                or el.get("content")
                or el.get_text(" ", strip=True)
            )
            if not raw_val:
                continue
            raw_str = str(raw_val).strip()
            if len(raw_str) > 80:
                continue
            try:
                price = parse_price(raw_str)
                currency = _detect_currency(raw_str)
                return ScrapedPrice(price=price, currency=currency, in_stock=True)
            except PriceParseError:
                continue
    return None


def extract_price_from_html(
    html: str, css_selector: str | None = None
) -> ScrapedPrice:
    """Extract a ScrapedPrice from raw HTML using layered strategies.

    Order:
      1. Custom CSS selector (if provided)
      2. JSON-LD schema.org Product/Offer
      3. Meta tags (`product:price:amount`) and microdata (`itemprop="price"`)
      4. Common e-commerce CSS selectors
    """
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        soup = BeautifulSoup(html, "html.parser")

    # 1. Custom CSS selector
    if css_selector:
        el = soup.select_one(css_selector)
        if el is not None:
            raw_val = str(
                el.get("content")
                or el.get("data-price")
                or el.get_text(" ", strip=True)
            )
            price = parse_price(raw_val)
            currency = _detect_currency(raw_val)
            return ScrapedPrice(price=price, currency=currency, in_stock=True)

    # 2. JSON-LD
    json_ld_result = _extract_from_json_ld(soup)
    if json_ld_result is not None:
        return json_ld_result

    # 3. Meta tags & microdata
    meta_result = _extract_from_meta_and_microdata(soup)
    if meta_result is not None:
        return meta_result

    # 4. Common e-commerce selectors
    common_result = _extract_from_common_selectors(soup)
    if common_result is not None:
        return common_result

    raise PriceParseError("Could not extract a valid price from the HTML document")


def _fetch_mock_price(url: str) -> ScrapedPrice:
    """Simulate a realistic price response for `mock://` URLs without network I/O.

    Supported formats:
      - `mock://product/1499.00` -> deterministic `Decimal('1499.00')`
      - `mock://x-kom/sony-wh-1000xm5/1249.00?vary=true` -> ±4% simulated variation
      - `mock://product/1499.00?jitter=0.05&currency=EUR` -> custom ±5% variation
      - `mock://product/random-slug` -> hash-seeded base price with ±4% variation
    """
    parsed = urlparse(url)
    params = parse_qs(parsed.query)

    currency = _detect_currency(
        (params.get("currency", [""])[0]).upper(), default="PLN"
    )
    in_stock_param = params.get("in_stock", ["true"])[0].lower()
    in_stock = in_stock_param not in ("false", "0", "no") and "out-of-stock" not in (
        f"{parsed.netloc}/{parsed.path}".lower()
    )

    base_price: Decimal | None = None
    if "price" in params and params["price"]:
        base_price = parse_price(params["price"][0])
    else:
        segments = [seg for seg in parsed.path.split("/") if seg]
        if parsed.netloc:
            segments.insert(0, parsed.netloc)
        for seg in reversed(segments):
            try:
                base_price = parse_price(seg)
                break
            except PriceParseError:
                continue

    vary_flag = (
        params.get("vary", ["false"])[0].lower() in ("true", "1", "yes")
        or parsed.netloc.lower() == "dynamic"
    )
    jitter_raw = params.get("jitter", [None])[0]
    jitter = float(jitter_raw) if jitter_raw is not None else (0.04 if vary_flag else 0.0)
    jitter = max(0.0, min(jitter, 0.5))

    if base_price is None:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        seeded_val = 99 + (int(digest[:8], 16) % 2900)
        base_price = Decimal(f"{seeded_val}.00")
        if jitter == 0.0:
            jitter = 0.04

    if jitter > 0.0:
        factor = Decimal(str(1.0 + random.uniform(-jitter, jitter)))
        final_price = max(
            Decimal("1.00"),
            (base_price * factor).quantize(_QUANT, rounding=ROUND_HALF_UP),
        )
    else:
        final_price = base_price.quantize(_QUANT, rounding=ROUND_HALF_UP)

    return ScrapedPrice(price=final_price, currency=currency, in_stock=in_stock)


def _validate_redirect_request(request: httpx.Request) -> None:
    """httpx request hook to prevent SSRF via HTTP redirects."""
    validate_product_url(str(request.url))


def fetch_price(url: str, css_selector: str | None = None) -> ScrapedPrice:
    """Fetch and extract the current price for a validated product URL."""
    validated_url = validate_product_url(url)
    parsed = urlparse(validated_url)

    if parsed.scheme.lower() == "mock":
        return _fetch_mock_price(validated_url)

    if parsed.hostname:
        _verify_dns_not_private(parsed.hostname, parsed.port)

    headers = {
        "User-Agent": settings.USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    try:
        with httpx.Client(
            timeout=settings.REQUEST_TIMEOUT,
            follow_redirects=True,
            headers=headers,
            event_hooks={"request": [_validate_redirect_request]},
        ) as client:
            response = client.get(validated_url)
            response.raise_for_status()
    except InvalidURLError:
        raise
    except httpx.HTTPError as exc:
        raise ScraperError(f"HTTP error while fetching {validated_url}: {exc}") from exc

    return extract_price_from_html(response.text, css_selector=css_selector)
